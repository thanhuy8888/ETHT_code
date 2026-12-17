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


def portal(stock, db_path, init, db):
    app = FastAPI()
    root = Path(db_path).parent
    registry = db_path + ".accounts.db"

    def connect():
        return closing(sqlite3.connect(registry, isolation_level=None))

    with connect() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, salt BLOB, password BLOB);
        CREATE TABLE IF NOT EXISTS sessions(key TEXT PRIMARY KEY, owner TEXT, expires INTEGER);
        CREATE TABLE IF NOT EXISTS warehouses(
            id INTEGER PRIMARY KEY, owner TEXT, name TEXT, file TEXT UNIQUE, UNIQUE(owner,name));
        """)

    @app.middleware("http")
    async def access(request: Request, call_next):
        path = request.url.path
        if request.method != "GET" and request.headers.get("sec-fetch-site") == "cross-site":
            return Response(status_code=403)
        key = digest(request.cookies.get("session", ""))
        with connect() as c:
            user = c.execute("SELECT owner FROM sessions WHERE key=? AND expires>?",
                             (key, time.time())).fetchone()
            request.state.user = user and user[0]
            if not user and path not in ("/", "/login", "/signup"):
                if path.startswith("/w/") and request.headers.get("accept","").startswith("text/html"):
                    return RedirectResponse("/")
                return JSONResponse({"detail":"Phiên đã hết hạn"}, 401)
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
            token = secrets.token_urlsafe(32)
            c.execute("DELETE FROM sessions WHERE expires<=? OR key=?",
                      (time.time(), digest(request.cookies.get("session",""))))
            c.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), name, time.time()+TTL))
        response.set_cookie("session", token, httponly=True, samesite="lax", max_age=TTL,
                            secure=request.url.scheme == "https" or bool(os.getenv("VERCEL")))
        return {"username": name}

    @app.post("/logout")
    def logout(request: Request, response: Response):
        with connect() as c:
            c.execute("DELETE FROM sessions WHERE key=?", (digest(request.cookies["session"]),))
        response.delete_cookie("session")
        return {"ok": True}

    @app.get("/warehouses")
    def warehouses(request: Request):
        with connect() as c:
            rows = c.execute("SELECT id,name FROM warehouses WHERE owner=? ORDER BY name",
                             (request.state.user,)).fetchall()
        return {"username": request.state.user, "list": [dict(id=i,name=n) for i,n in rows],
                "temporary": bool(os.getenv("VERCEL"))}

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

    app.mount("/w/{wid:int}", stock)
    return app
