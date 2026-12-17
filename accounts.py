import hashlib
import os
import secrets
import sqlite3
import time
from contextlib import closing
from contextvars import ContextVar
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

current_db = ContextVar("current_db", default=None)
TTL = 43200


class Credentials(BaseModel):
    username: str = Field(pattern=r'^[a-zA-Z0-9_.@-]{3,80}$')
    password: str = Field(min_length=8, max_length=128)


class Warehouse(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    demo: bool = False


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def portal(stock, db_path, init, db, *, demo=False):
    app = FastAPI()
    root = Path(db_path).parent
    # Tách hoàn toàn tài khoản dùng chung khỏi cơ sở dữ liệu của máy chủ riêng.
    registry = db_path + (".demo.accounts.db" if demo else ".accounts.db")
    public_login = {"username": "demo", "password": "ETHT-demo"} if demo else None
    # Vercel chạy nhiều máy chủ tạm, mỗi máy một /tmp riêng: phiên demo không thể nằm trong SQLite.
    # Mật khẩu demo đã công khai nên phiên demo dùng một khoá cố định, máy nào cũng nhận ra.
    demo_token = digest("ETHT-demo-session") if demo else None

    def connect():
        return closing(sqlite3.connect(registry, isolation_level=None))

    with connect() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, salt BLOB, password BLOB);
        CREATE TABLE IF NOT EXISTS sessions(key TEXT PRIMARY KEY, owner TEXT, expires INTEGER);
        CREATE TABLE IF NOT EXISTS warehouses(
            id INTEGER PRIMARY KEY, owner TEXT, name TEXT, file TEXT UNIQUE, UNIQUE(owner,name));
        """)

        if demo and not c.execute("SELECT 1 FROM users WHERE name='demo'").fetchone():
            salt = secrets.token_bytes(16)
            hashed = hashlib.pbkdf2_hmac("sha256", public_login["password"].encode(), salt, 600000)
            c.execute("INSERT OR IGNORE INTO users VALUES('demo',?,?)", (salt, hashed))

    def ensure_sample(c):
        # Chỉ chạy sau khi xác thực. Không ghi đè kho đã được dùng thử.
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT 1 FROM warehouses WHERE owner='demo'").fetchone():
            c.execute("COMMIT")
            return
        if not c.execute("SELECT 1 FROM warehouses WHERE owner='demo'").fetchone():
            path = root / (secrets.token_hex(16) + ".db")
            token = current_db.set(str(path))
            try:
                import seed
                init(str(path))
                with closing(db()) as stock_db:
                    seed.nap_demo(stock_db)
                c.execute("INSERT INTO warehouses(owner,name,file) VALUES('demo',?,?)",
                          ("Kho mẫu ETHT", path.name))
            finally:
                current_db.reset(token)
        c.execute("COMMIT")

    @app.middleware("http")
    async def access(request: Request, call_next):
        path = request.url.path
        if request.method != "GET" and request.headers.get("sec-fetch-site") == "cross-site":
            return Response(status_code=403)
        cookie = request.cookies.get("session", "")
        with connect() as c:
            if demo and secrets.compare_digest(cookie, demo_token):
                ensure_sample(c)
                user = ("demo",)
            else:
                user = c.execute("SELECT owner FROM sessions WHERE key=? AND expires>?",
                                 (digest(cookie), time.time())).fetchone()
            request.state.user = user and user[0]
            if not user and path not in ("/", "/login", "/signup") and not path.startswith("/img/"):
                if path.startswith("/w/") and request.headers.get("accept","").startswith("text/html"):
                    return RedirectResponse("/")
                return JSONResponse({"detail":"Phiên đã hết hạn", "demo": public_login}, 401,
                                    headers={"Cache-Control": "no-store"})
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @stock.middleware("http")
    async def select_warehouse(request: Request, call_next):
        with connect() as c:
            row = c.execute("SELECT file FROM warehouses WHERE id=? AND owner=?",
                            (request.path_params["wid"], request.state.user)).fetchone()
        if not row:
            return JSONResponse({"detail":"Không tìm thấy kho"}, 404)
        token = current_db.set(str(root / row[0]))
        try:
            return await call_next(request)
        finally:
            current_db.reset(token)

    @app.get("/")
    @app.get("/login")
    @app.get("/signup")
    def home():
        return FileResponse(Path(__file__).with_name("portal.html"))

    @app.post("/login")
    @app.post("/signup")
    def authenticate(data: Credentials, request: Request, response: Response):
        if demo and request.url.path == "/signup":
            raise HTTPException(403, "Bản demo chỉ dùng tài khoản có sẵn")
        name = data.username.lower()
        with connect() as c:
            row = c.execute("SELECT salt,password FROM users WHERE name=?", (name,)).fetchone()
            signup = request.url.path == "/signup"
            salt = secrets.token_bytes(16) if signup or not row else row[0]
            hashed = hashlib.pbkdf2_hmac("sha256", data.password.encode(), salt, 600000)
            if signup:
                try:
                    c.execute("INSERT INTO users VALUES(?,?,?)", (name, salt, hashed))
                except sqlite3.IntegrityError:
                    raise HTTPException(409, "Tên đăng nhập đã được sử dụng")
            elif not row or not secrets.compare_digest(hashed, row[1]):
                raise HTTPException(401, "Sai tên đăng nhập hoặc mật khẩu")
            if demo:
                ensure_sample(c)
            token = demo_token or secrets.token_urlsafe(32)
            c.execute("DELETE FROM sessions WHERE expires<=? OR key=?",
                      (time.time(), digest(request.cookies.get("session",""))))
            if not demo:
                c.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), name, time.time()+TTL))
        response.set_cookie("session", token, httponly=True, samesite="lax", max_age=TTL,
                            secure=request.url.scheme == "https" or bool(os.getenv("VERCEL")))
        return {"username": name}

    @app.post("/logout")
    def logout(request: Request, response: Response):
        with connect() as c:
            c.execute("DELETE FROM sessions WHERE key=?", (digest(request.cookies.get("session", "")),))
        response.delete_cookie("session")
        return {"ok": True}

    @app.get("/warehouses")
    def warehouses(request: Request):
        with connect() as c:
            rows = c.execute("SELECT id,name FROM warehouses WHERE owner=? ORDER BY name",
                             (request.state.user,)).fetchall()
        return {"username": request.state.user, "list": [dict(id=i,name=n) for i,n in rows],
                "temporary": bool(os.getenv("VERCEL")), "demo": demo}

    @app.post("/warehouses")
    def create(data: Warehouse, request: Request):
        name = data.name.strip()
        if not name:
            raise HTTPException(400, "Nhập tên kho")
        path = root / (secrets.token_hex(16) + ".db")
        token = current_db.set(str(path))
        try:
            init(str(path))
            if data.demo:
                import seed
                with closing(db()) as c:
                    seed.nap_demo(c)
            with connect() as c:
                wid = c.execute("INSERT INTO warehouses(owner,name,file) VALUES(?,?,?)",
                                (request.state.user, name, path.name)).lastrowid
        except sqlite3.IntegrityError:
            path.unlink(missing_ok=True)
            raise HTTPException(409, "Tên kho đã tồn tại")
        finally:
            current_db.reset(token)
        return {"id": wid}

    app.mount("/img", StaticFiles(directory=Path(__file__).with_name("img")), name="img")
    app.mount("/w/{wid:int}", stock)
    return app
