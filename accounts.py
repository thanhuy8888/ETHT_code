import asyncio
import hashlib
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import asynccontextmanager, closing
from contextvars import ContextVar
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import backup
import turso_sync

current_db = ContextVar("current_db", default=None)
current_user = ContextVar("current_user", default=None)
TTL = 43200                   # 12 giờ; tích "Giữ đăng nhập" thì 30 ngày
TTL_NHO = 30 * 86400
# Trang và file ai cũng mở được, không cần đăng nhập và không đụng tới dữ liệu kho
CONG_KHAI = {
    "/huong-dan": ("huong-dan.html", "text/html"),
    "/sw.js": ("img/sw.js", "text/javascript"),
    "/kho-etht.apk": ("img/kho-etht.apk", "application/vnd.android.package-archive"),
    "/.well-known/assetlinks.json": ("img/assetlinks.json", "application/json"),   # chứng thực app Android là của trang này
}
# Nhập sai mật khẩu: 5 lần cho một tài khoản từ một máy, 30 lần cho một máy trên mọi tài khoản.
# ponytail: đếm theo IP nên không chặn được tấn công từ nhiều IP; cần thì thêm fail2ban / WAF ở proxy
SAI_TOI_DA, SAI_MOI_IP, SAI_CUA_SO = 5, 30, 900
# chu = người tạo kho; quan_ly thêm/bớt được người; thu_kho ghi phiếu; xem chỉ đọc
# Quản trị viên: thấy và làm được mọi việc ở mọi kho (như chủ kho). Không đăng ký được qua web,
# chỉ tạo bằng lệnh python tao_admin.py, để người lạ không chiếm được tên này.
ADMIN = {u.strip().lower() for u in os.getenv("KHO_ADMIN", "admin").split(",") if u.strip()}
VAI_TRO = {"chu": "Chủ kho", "quan_ly": "Quản lý", "thu_kho": "Thủ kho", "xem": "Chỉ xem"}
# POST chỉ để tính thử / tải file, người "Chỉ xem" vẫn được gọi
CHI_DOC = {"/explode", "/che-goi-y", "/che-doi/excel", "/ke-hoach/excel", "/che-hang/bang"}
XEM_TRUOC = {"/che-doi", "/excel", "/kiem-ke", "/che-hang/excel", "/che-hang"}       # đọc được khi ap_dung khác true


def chi_quan_ly(method, sub, ap_dung):
    """Thao tác sửa danh mục / định mức / chốt sổ / hoàn phiếu / hủy đơn: chỉ chủ kho và quản lý."""
    if method in ("GET", "HEAD") or (sub in XEM_TRUOC and not ap_dung):
        return False
    return (sub.startswith(("/items", "/bom", "/mua-ngoai")) or sub in ("/excel", "/kiem-ke")
            or bool(re.fullmatch(r"/(phieu|don)/\d+/huy", sub)))


class Credentials(BaseModel):
    username: str = Field(pattern=r'^[a-zA-Z0-9_.@-]{3,80}$')
    password: str = Field(min_length=8, max_length=128)
    nho: bool = False


class Member(BaseModel):
    username: str = Field(pattern=r'^[a-zA-Z0-9_.@-]{3,80}$')
    password: str | None = Field(None, min_length=8, max_length=128)
    role: Literal["quan_ly", "thu_kho", "xem"] = "thu_kho"


class Role(BaseModel):
    role: Literal["quan_ly", "thu_kho", "xem"]


class ResetPassword(BaseModel):
    new: str = Field(min_length=8, max_length=128)


class NewPassword(ResetPassword):
    old: str = Field(max_length=128)


# Ảnh có sẵn: avatar vẽ riêng (img/ava/*.svg), ảnh bìa (img/bia/*.svg và ảnh thật trong img/).
AVA_MAU = r"m[1-8]"
BIA_MAU = (r"bia/(mach|cot|solar|tu)\.svg|(cong-trinh|lap-dat-solar|tu-dien|bang-cap-3m|tu-msb|nang-luong|"
           r"tu-ats|tu-metalclad|tu-dieu-khien|dien-mat-troi|tu-trung-the)\.jpg")
ANH_TOI_DA = 400_000          # trình duyệt đã thu nhỏ trước khi gửi, thực tế 15–200 KB


class HoSo(BaseModel):
    """Trường nào không gửi thì giữ nguyên; chuỗi rỗng = về mặc định."""
    ten: str | None = Field(None, max_length=60)
    ava: str | None = Field(None, pattern=f"^({AVA_MAU})?$")
    bia: str | None = Field(None, pattern=f"^({BIA_MAU})?$")


class BiaKho(BaseModel):
    bia: str = Field(pattern=f"^({BIA_MAU})?$")


def kieu_anh(b):
    """Nhận dạng theo nội dung, không tin tên file hay Content-Type người dùng gửi. SVG bị loại (có thể chứa mã)."""
    if b[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "image/webp"
    return None


class Warehouse(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    demo: bool = False


def may_nguoi_dung(request):
    """Địa chỉ máy người dùng. Trên Vercel lấy x-real-ip: Vercel tự ghi đè header này nên không giả được."""
    if os.getenv("VERCEL"):
        return request.headers.get("x-real-ip", "")
    return request.client.host if request.client else ""


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def portal(stock, db_path, init, db, *, demo=False):
    @asynccontextmanager
    async def lifespan(_):
        dung = threading.Event()
        if not demo and not os.getenv("VERCEL"):    # ổ đĩa Vercel là tạm, sao lưu vào đó vô nghĩa
            threading.Thread(target=backup.chay_nen, args=(db_path, dung), daemon=True).start()
        yield
        dung.set()

    app = FastAPI(lifespan=lifespan)
    root = Path(db_path).parent
    # Tách hoàn toàn tài khoản dùng chung khỏi cơ sở dữ liệu của máy chủ riêng.
    registry = db_path + (".demo.accounts.db" if demo else ".accounts.db")
    public_login = {"username": "demo", "password": "ETHT-demo"} if demo else None
    # Vercel chạy nhiều máy chủ tạm, mỗi máy một /tmp riêng: phiên demo không thể nằm trong SQLite.
    # Mật khẩu demo đã công khai nên phiên demo dùng một khoá cố định, máy nào cũng nhận ra.
    demo_token = digest("ETHT-demo-session") if demo else None

    def connect():
        return closing(sqlite3.connect(registry, isolation_level=None))

    # Có Turso: kéo dữ liệu về trước khi mở danh bạ tài khoản (xem turso_sync.py)
    dong_bo = None
    if turso_sync.BAT and not demo:
        dong_bo = turso_sync.DongBo(root, bo_qua={Path(db_path).name})
        dong_bo.keo()

    with connect() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, salt BLOB, password BLOB);
        CREATE TABLE IF NOT EXISTS sessions(key TEXT PRIMARY KEY, owner TEXT, expires INTEGER);
        CREATE TABLE IF NOT EXISTS warehouses(
            id INTEGER PRIMARY KEY, owner TEXT, name TEXT, file TEXT UNIQUE, UNIQUE(owner,name));
        CREATE TABLE IF NOT EXISTS members(
            wid INTEGER NOT NULL, user TEXT NOT NULL, role TEXT NOT NULL,
            added TEXT DEFAULT (datetime('now','localtime')), PRIMARY KEY(wid, user));
        CREATE TABLE IF NOT EXISTS login_fails(name TEXT NOT NULL, ip TEXT NOT NULL, ts REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS trang_tri(khoa TEXT PRIMARY KEY, ten TEXT, ava TEXT, bia TEXT);  -- khoa: u-tên | w-id
        """)

        if demo and not c.execute("SELECT 1 FROM users WHERE name='demo'").fetchone():
            salt = secrets.token_bytes(16)
            hashed = hashlib.pbkdf2_hmac("sha256", public_login["password"].encode(), salt, 600000)
            c.execute("INSERT OR IGNORE INTO users VALUES('demo',?,?)", (salt, hashed))

    def giu_luot(c, name, request):
        """Ghi một lượt thử TRƯỚC khi kiểm mật khẩu (gửi song song không lách được); đúng thì gọi xoa_luot."""
        ip, now = may_nguoi_dung(request), time.time()
        c.execute("BEGIN IMMEDIATE")
        c.execute("DELETE FROM login_fails WHERE ts<=?", (now - SAI_CUA_SO,))
        cho = 0
        for dk, tham_so, toi_da in (("name=? AND ip=?", (name, ip), SAI_TOI_DA), ("ip=?", (ip,), SAI_MOI_IP)):
            ts = c.execute(f"SELECT ts FROM login_fails WHERE {dk} ORDER BY ts DESC LIMIT 1 OFFSET ?",
                           (*tham_so, toi_da - 1)).fetchone()
            if ts:
                cho = max(cho, int(ts[0] + SAI_CUA_SO - now) + 1)
        if not cho:
            c.execute("INSERT INTO login_fails VALUES(?,?,?)", (name, ip, now))
        c.execute("COMMIT")
        if cho:
            raise HTTPException(429, f"Nhập sai mật khẩu quá nhiều lần. Thử lại sau {-(-cho // 60)} phút.",
                                headers={"Retry-After": str(cho)})

    def xoa_luot(c, name, request):
        c.execute("DELETE FROM login_fails WHERE name=? AND ip=?",
                  (name, may_nguoi_dung(request)))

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
                phu = root / (secrets.token_hex(16) + ".db")
                init(str(phu))
                seed.nap_kho_phu(str(phu))
                c.execute("INSERT INTO warehouses(owner,name,file) VALUES('demo',?,?)",
                          ("Kho công trình Quang Minh", phu.name))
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
            if not user and path not in ("/", "/login", "/signup", *CONG_KHAI) and not path.startswith("/img/"):
                if path.startswith("/w/") and request.headers.get("accept","").startswith("text/html"):
                    # quét tem QR khi chưa đăng nhập: đăng nhập xong quay lại đúng kho (phần #ma=… trình duyệt tự giữ)
                    return RedirectResponse(f"/?ve={path}" if re.fullmatch(r"/w/\d+/", path) else "/")
                return JSONResponse({"detail":"Phiên đã hết hạn", "demo": public_login}, 401,
                                    headers={"Cache-Control": "no-store"})
        response = await call_next(request)
        # Ảnh giao diện dùng chung thì lưu đệm; ảnh tải lên có ?v= đổi theo mỗi lần thay nên giữ được lâu.
        dem = {"/img/": "public, max-age=604800, s-maxage=604800", "/anh/": "private, max-age=31536000, immutable"}.get(path[:5])
        response.headers["Cache-Control"] = dem if dem and response.status_code in (200, 304) else "no-store"
        return response

    def anh_db():
        """Ảnh tải lên nằm file riêng để mỗi lần đăng nhập không phải đẩy lại cả đống ảnh lên Turso."""
        c = sqlite3.connect(root / "anh.db", isolation_level=None)
        c.execute("CREATE TABLE IF NOT EXISTS anh(khoa TEXT PRIMARY KEY, kieu TEXT, data BLOB)")
        return closing(c)

    def trang_tri(c, khoa):
        t = c.execute("SELECT ten, ava, bia FROM trang_tri WHERE khoa=?", (khoa,)).fetchone() or ("", "", "")
        return dict(zip(("ten", "ava", "bia"), (x or "" for x in t)))

    def dat_trang_tri(c, khoa, **gia_tri):
        """Ghi trường được gửi; bỏ ảnh tự tải thì xoá luôn ảnh cũ cho nhẹ."""
        cu = trang_tri(c, khoa)
        moi = {**cu, **{k: v for k, v in gia_tri.items() if v is not None}}
        c.execute("INSERT INTO trang_tri VALUES(?,?,?,?) ON CONFLICT(khoa) DO UPDATE SET "
                  "ten=excluded.ten, ava=excluded.ava, bia=excluded.bia", (khoa, moi["ten"], moi["ava"], moi["bia"]))
        bo = [f"{loai}-{khoa}" for loai in ("ava", "bia") if cu[loai].startswith("up:") and not moi[loai].startswith("up:")]
        if bo:
            with anh_db() as a:
                a.executemany("DELETE FROM anh WHERE khoa=?", [(k,) for k in bo])
        return moi

    def so_lieu(file):
        """Vài con số cho thẻ kho ở trang danh sách."""
        try:
            with closing(sqlite3.connect(dam_bao(str(root / file)))) as c:
                ma, thieu = c.execute("""SELECT COUNT(*), COALESCE(SUM((i.min_ton > 0 AND COALESCE(t.ton,0) < i.min_ton)
                        OR (i.kind='vattu' AND COALESCE(t.ton,0) <= 0)), 0)
                        FROM items i LEFT JOIN ton t ON t.item=i.code WHERE i.active=1""").fetchone()
                return dict(so_ma=ma, thieu=thieu, cuoi=c.execute("SELECT MAX(ts) FROM docs").fetchone()[0])
        except sqlite3.Error:       # một kho hỏng không được làm mất cả danh sách
            return dict(so_ma=None, thieu=None, cuoi=None)

    def role_of(c, wid, user):
        """(file, vai trò) của user trong kho wid, None nếu không có quyền."""
        qt = int(user in ADMIN)
        return c.execute("""SELECT w.file, CASE WHEN w.owner=? OR ?=1 THEN 'chu' ELSE m.role END
                              FROM warehouses w LEFT JOIN members m ON m.wid=w.id AND m.user=?
                             WHERE w.id=? AND (w.owner=? OR m.user IS NOT NULL OR ?=1)""",
                         (user, qt, user, wid, user, qt)).fetchone()

    da_init = set()

    def dam_bao(file):
        """Kho tạo từ bản cũ chưa có bảng/cột mới: nâng cấp một lần khi mở."""
        if file not in da_init:
            init(file)
            da_init.add(file)
        return file

    def ds_kho(user):
        with connect() as c:
            qt = int(user in ADMIN)
            return c.execute("""SELECT w.id, w.name, w.file, CASE WHEN w.owner=? OR ?=1 THEN 'chu' ELSE m.role END, w.owner
                                  FROM warehouses w LEFT JOIN members m ON m.wid=w.id AND m.user=?
                                 WHERE w.owner=? OR m.user IS NOT NULL OR ?=1 ORDER BY w.name""",
                             (user, qt, user, user, qt)).fetchall()

    @stock.middleware("http")
    async def select_warehouse(request: Request, call_next):
        wid = request.path_params["wid"]
        with connect() as c:
            row = role_of(c, wid, request.state.user)
        if not row:
            return JSONResponse({"detail":"Không tìm thấy kho"}, 404)
        dam_bao(str(root / row[0]))
        request.state.role = row[1]
        user = request.state.user
        request.state.cac_kho = lambda: [dict(id=i, name=n, file=dam_bao(str(root / f)), role=r, hien_tai=i == wid)
                                         for i, n, f, r, _ in ds_kho(user)]
        sub = request.url.path[len(f"/w/{wid}"):] or "/"
        if row[1] == "xem" and request.method not in ("GET", "HEAD") and not (
                sub in CHI_DOC or (sub in XEM_TRUOC and request.query_params.get("ap_dung") != "true")):
            return JSONResponse({"detail": "Bạn chỉ có quyền xem kho này"}, 403)
        if row[1] == "thu_kho" and chi_quan_ly(request.method, sub, request.query_params.get("ap_dung") == "true"):
            return JSONResponse({"detail": "Thủ kho không được làm thao tác này: cần chủ kho hoặc quản lý"}, 403)
        token = current_db.set(str(root / row[0]))
        who = current_user.set(request.state.user)
        try:
            return await call_next(request)
        finally:
            current_db.reset(token)
            current_user.reset(who)

    @stock.get("/toi")
    def toi(request: Request):
        with connect() as c:
            hs = trang_tri(c, "u-" + request.state.user)
            bia = trang_tri(c, f"w-{request.path_params['wid']}")["bia"]
        return {"user": request.state.user, "role": request.state.role, "ten": hs["ten"], "ava": hs["ava"],
                "bia_kho": bia, "ten_vai_tro": VAI_TRO[request.state.role], "demo": demo,
                "quan_tri": request.state.user in ADMIN}

    @app.get("/")
    @app.get("/login")
    @app.get("/signup")
    def home():
        return FileResponse(Path(__file__).with_name("portal.html"))

    def cong_khai(request: Request):
        file, kieu = CONG_KHAI[request.url.path]
        if not (tep := Path(__file__).parent / file).exists():
            raise HTTPException(404, "Chưa có file này")
        return FileResponse(tep, media_type=kieu)

    for duong_dan in CONG_KHAI:
        app.get(duong_dan)(cong_khai)

    @app.post("/login")
    @app.post("/signup")
    def authenticate(data: Credentials, request: Request, response: Response):
        if demo and request.url.path == "/signup":
            raise HTTPException(403, "Bản demo chỉ dùng tài khoản có sẵn")
        name = data.username.lower()
        if name in ADMIN and request.url.path == "/signup":
            raise HTTPException(403, "Tên đăng nhập này dành riêng cho quản trị viên")
        with connect() as c:
            signup = request.url.path == "/signup"
            if not signup and not demo:             # mật khẩu demo vốn công khai
                giu_luot(c, name, request)
            row = c.execute("SELECT salt,password FROM users WHERE name=?", (name,)).fetchone()
            salt = secrets.token_bytes(16) if signup or not row else row[0]
            hashed = hashlib.pbkdf2_hmac("sha256", data.password.encode(), salt, 600000)
            if signup:
                try:
                    c.execute("INSERT INTO users VALUES(?,?,?)", (name, salt, hashed))
                except sqlite3.IntegrityError:
                    raise HTTPException(409, "Tên đăng nhập đã được sử dụng")
            elif not row or not secrets.compare_digest(hashed, row[1]):
                raise HTTPException(401, "Sai tên đăng nhập hoặc mật khẩu")
            else:
                xoa_luot(c, name, request)
            if demo:
                ensure_sample(c)
            token = demo_token or secrets.token_urlsafe(32)
            c.execute("DELETE FROM sessions WHERE expires<=? OR key=?",
                      (time.time(), digest(request.cookies.get("session",""))))
            han = TTL_NHO if data.nho else TTL
            if not demo:
                c.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), name, time.time()+han))
        response.set_cookie("session", token, httponly=True, samesite="lax", max_age=han,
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
        u = request.state.user
        rows = ds_kho(u)
        with connect() as c:
            return {"username": u, "temporary": bool(os.getenv("VERCEL")) and not dong_bo, "demo": demo,
                    "ho_so": trang_tri(c, "u-" + u),
                    "list": [dict(id=i, name=n, role=r, ten_vai_tro=VAI_TRO[r], owner=o,
                                  bia=trang_tri(c, f"w-{i}")["bia"], **so_lieu(f)) for i, n, f, r, o in rows]}

    @app.put("/ho-so")
    def ho_so(data: HoSo, request: Request):
        if demo:
            raise HTTPException(403, "Bản demo dùng chung một tài khoản, không đổi hồ sơ được")
        with connect() as c:
            return dat_trang_tri(c, "u-" + request.state.user, ten=data.ten and data.ten.strip(),
                                 ava=data.ava, bia=data.bia)

    def quyen_kho(c, wid, user):
        row = role_of(c, wid, user)
        if not row:
            raise HTTPException(404, "Không tìm thấy kho")
        if demo or row[1] not in ("chu", "quan_ly"):
            raise HTTPException(403, "Chỉ chủ kho hoặc quản lý được đổi ảnh bìa kho")

    @app.put("/warehouses/{wid}/bia")
    def bia_kho(wid: int, data: BiaKho, request: Request):
        with connect() as c:
            quyen_kho(c, wid, request.state.user)
            return dat_trang_tri(c, f"w-{wid}", bia=data.bia)

    @app.put("/anh/{loai}")
    async def tai_anh(loai: Literal["ava", "bia"], request: Request, wid: int | None = None):
        """Thân yêu cầu là file ảnh. Có wid: ảnh bìa của kho; không thì của chính người đang đăng nhập."""
        if demo:
            raise HTTPException(403, "Bản demo dùng chung, không tải ảnh lên được")
        if int(request.headers.get("content-length") or 0) > ANH_TOI_DA:
            raise HTTPException(413, "Ảnh quá lớn")
        data = await request.body()
        kieu = kieu_anh(data)
        if len(data) > ANH_TOI_DA or not kieu:
            raise HTTPException(400, "Chỉ nhận ảnh JPG, PNG hoặc WebP, tối đa 400 KB")
        with connect() as c:
            if wid is not None:
                if loai != "bia":
                    raise HTTPException(400, "Kho chỉ có ảnh bìa")
                quyen_kho(c, wid, request.state.user)
            khoa = f"w-{wid}" if wid is not None else "u-" + request.state.user
            with anh_db() as a:
                a.execute("INSERT OR REPLACE INTO anh VALUES(?,?,?)", (f"{loai}-{khoa}", kieu, data))
            return dat_trang_tri(c, khoa, **{loai: "up:" + hashlib.sha256(data).hexdigest()[:10]})

    @app.get("/anh/{loai}/{khoa}")
    def xem_anh(loai: Literal["ava", "bia"], khoa: str, request: Request):
        u = request.state.user
        with connect() as c:         # avatar: ai đăng nhập cũng xem được; ảnh bìa: của mình hoặc kho mình vào được
            if loai == "bia" and khoa != "u-" + u and not (
                    re.fullmatch(r"w-\d{1,15}", khoa) and role_of(c, int(khoa[2:]), u)):
                raise HTTPException(404, "Không có ảnh")
        with anh_db() as a:
            row = a.execute("SELECT kieu, data FROM anh WHERE khoa=?", (f"{loai}-{khoa}",)).fetchone()
        if not row:
            raise HTTPException(404, "Không có ảnh")
        return Response(row[1], media_type=row[0], headers={"X-Content-Type-Options": "nosniff"})

    def can_manage(c, wid, user):
        row = role_of(c, wid, user)
        if not row:
            raise HTTPException(404, "Không tìm thấy kho")
        if row[1] not in ("chu", "quan_ly"):
            raise HTTPException(403, "Chỉ chủ kho hoặc quản lý được quản lý người dùng")

    @app.get("/warehouses/{wid}/members")
    def members(wid: int, request: Request):
        with connect() as c:
            if not role_of(c, wid, request.state.user):
                raise HTTPException(404, "Không tìm thấy kho")
            owner = c.execute("SELECT owner FROM warehouses WHERE id=?", (wid,)).fetchone()[0]
            rows = c.execute("SELECT user, role, added FROM members WHERE wid=? ORDER BY user", (wid,)).fetchall()
            hs = {u: trang_tri(c, "u-" + u) for u in [owner] + [r[0] for r in rows]}
        return [dict(user=u, role=r, ten_vai_tro=VAI_TRO[r], added=a, ten=hs[u]["ten"], ava=hs[u]["ava"])
                for u, r, a in [(owner, "chu", None)] + rows]

    @app.post("/warehouses/{wid}/members")
    def add_member(wid: int, data: Member, request: Request):
        if demo:
            raise HTTPException(403, "Bản demo dùng chung một tài khoản, không thêm được người dùng")
        name = data.username.lower()
        if name in ADMIN:
            raise HTTPException(403, "Quản trị viên đã có quyền ở mọi kho, không cần thêm")
        with connect() as c:
            can_manage(c, wid, request.state.user)
            c.execute("BEGIN IMMEDIATE")
            try:
                if not c.execute("SELECT 1 FROM users WHERE name=?", (name,)).fetchone():
                    if not data.password:
                        raise HTTPException(400, f"Chưa có tài khoản '{name}': nhập mật khẩu để tạo mới")
                    salt = secrets.token_bytes(16)
                    c.execute("INSERT INTO users VALUES(?,?,?)", (name, salt,
                              hashlib.pbkdf2_hmac("sha256", data.password.encode(), salt, 600000)))
                if c.execute("SELECT 1 FROM warehouses WHERE id=? AND owner=?", (wid, name)).fetchone():
                    raise HTTPException(409, "Người này là chủ kho")
                c.execute("INSERT INTO members(wid,user,role) VALUES(?,?,?) "
                          "ON CONFLICT(wid,user) DO UPDATE SET role=excluded.role", (wid, name, data.role))
                c.execute("COMMIT")
            except BaseException:
                c.execute("ROLLBACK")
                raise
        return {"ok": True}

    @app.put("/warehouses/{wid}/members/{user}")
    def set_role(wid: int, user: str, data: Role, request: Request):
        with connect() as c:
            can_manage(c, wid, request.state.user)
            if not c.execute("UPDATE members SET role=? WHERE wid=? AND user=?",
                             (data.role, wid, user)).rowcount:
                raise HTTPException(404, "Không có người dùng này trong kho")
        return {"ok": True}

    @app.delete("/warehouses/{wid}/members/{user}")
    def remove_member(wid: int, user: str, request: Request):
        with connect() as c:
            if user != request.state.user:          # tự rời kho thì không cần quyền quản lý
                can_manage(c, wid, request.state.user)
            if not c.execute("DELETE FROM members WHERE wid=? AND user=?", (wid, user)).rowcount:
                raise HTTPException(404, "Không có người dùng này trong kho")
        return {"ok": True}

    @app.put("/warehouses/{wid}")
    def rename(wid: int, data: Warehouse, request: Request):
        name = data.name.strip()
        if not name:
            raise HTTPException(400, "Nhập tên kho")
        with connect() as c:
            row = role_of(c, wid, request.state.user)
            if not row:
                raise HTTPException(404, "Không tìm thấy kho")
            if row[1] not in ("chu", "quan_ly"):
                raise HTTPException(403, "Chỉ chủ kho hoặc quản lý được đổi tên kho")
            try:
                c.execute("UPDATE warehouses SET name=? WHERE id=?", (name, wid))
            except sqlite3.IntegrityError:
                raise HTTPException(409, "Chủ kho đã có kho trùng tên")
        return {"ok": True}

    @app.delete("/warehouses/{wid}")
    def delete(wid: int, request: Request):
        if demo:
            raise HTTPException(403, "Bản demo dùng chung, không xóa kho được")
        with connect() as c:
            row = role_of(c, wid, request.state.user)
            if not row:
                raise HTTPException(404, "Không tìm thấy kho")
            if row[1] != "chu":
                raise HTTPException(403, "Chỉ chủ kho được xóa kho")
            c.execute("BEGIN IMMEDIATE")
            c.execute("DELETE FROM members WHERE wid=?", (wid,))
            c.execute("DELETE FROM warehouses WHERE id=?", (wid,))
            dat_trang_tri(c, f"w-{wid}", bia="")          # id có thể được dùng lại: không để ảnh cũ dính sang kho mới
            c.execute("DELETE FROM trang_tri WHERE khoa=?", (f"w-{wid}",))
            c.execute("COMMIT")
        da_init.discard(str(root / row[0]))
        for duoi in ("", "-wal", "-shm", "-journal"):
            (root / (row[0] + duoi)).unlink(missing_ok=True)
        return {"ok": True}

    @app.post("/password")
    def change_password(data: NewPassword, request: Request):
        if demo:
            raise HTTPException(403, "Không đổi mật khẩu tài khoản demo")
        with connect() as c:
            giu_luot(c, request.state.user, request)
            salt, old = c.execute("SELECT salt,password FROM users WHERE name=?",
                                  (request.state.user,)).fetchone()
            if not secrets.compare_digest(hashlib.pbkdf2_hmac("sha256", data.old.encode(), salt, 600000), old):
                raise HTTPException(400, "Mật khẩu hiện tại không đúng")
            xoa_luot(c, request.state.user, request)
            salt = secrets.token_bytes(16)
            c.execute("UPDATE users SET salt=?, password=? WHERE name=?", (salt,
                      hashlib.pbkdf2_hmac("sha256", data.new.encode(), salt, 600000), request.state.user))
            c.execute("DELETE FROM sessions WHERE owner=? AND key<>?",
                      (request.state.user, digest(request.cookies.get("session", ""))))
        return {"ok": True}

    @app.put("/users/{name}/password")
    def dat_lai(name: str, data: ResetPassword, request: Request):
        """Nhân viên quên mật khẩu. Chỉ quản trị viên: chủ kho đặt lại được thì chiếm được cả kho khác của người đó."""
        if demo or request.state.user not in ADMIN:
            raise HTTPException(403, "Chỉ quản trị viên đặt lại được mật khẩu người khác")
        if name in ADMIN:
            raise HTTPException(403, "Tài khoản quản trị tự đổi mật khẩu bằng mật khẩu cũ")
        salt = secrets.token_bytes(16)
        with connect() as c:
            if not c.execute("UPDATE users SET salt=?, password=? WHERE name=?", (salt,
                             hashlib.pbkdf2_hmac("sha256", data.new.encode(), salt, 600000), name)).rowcount:
                raise HTTPException(404, "Không có tài khoản này")
            c.execute("DELETE FROM sessions WHERE owner=?", (name,))
            c.execute("DELETE FROM login_fails WHERE name=?", (name,))    # quên mật khẩu thường đã gõ sai tới mức bị khoá
        return {"ok": True}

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

    if dong_bo:
        khoa = asyncio.Lock()   # ponytail: mỗi máy chủ tạm xử lý tuần tự; đủ cho vài chục người dùng

        @app.middleware("http")
        async def turso(request: Request, call_next):
            if request.url.path.startswith("/img/") or request.url.path in CONG_KHAI:
                return await call_next(request)
            async with khoa:
                try:
                    await run_in_threadpool(dong_bo.keo)
                except Exception as e:
                    return JSONResponse({"detail": f"Không kết nối được cơ sở dữ liệu Turso: {e}"}, 503)
                response = await call_next(request)
                try:
                    await run_in_threadpool(dong_bo.day)
                except turso_sync.XungDot:
                    await run_in_threadpool(dong_bo.huy)
                    return JSONResponse({"detail": "Dữ liệu vừa được cập nhật ở máy khác, bạn thao tác lại giúp nhé"}, 409)
                except Exception as e:
                    return JSONResponse({"detail": f"Chưa lưu được lên Turso: {e}"}, 503)
                return response

    app.mount("/img", StaticFiles(directory=Path(__file__).with_name("img")), name="img")
    app.mount("/w/{wid:int}", stock)
    return app
