"""Tạo hoặc đặt lại mật khẩu tài khoản quản trị: thấy và làm được mọi việc ở mọi kho.

Chạy:  python tao_admin.py [tên]          (mặc định "admin"; tên phải nằm trong KHO_ADMIN)
Mật khẩu nhập từ bàn phím, hoặc đặt trong biến MAT_KHAU.
Có TURSO_DATABASE_URL + TURSO_AUTH_TOKEN thì ghi thẳng lên Turso (web dùng ngay),
không thì ghi vào danh bạ tài khoản cạnh kho.db (chạy máy riêng).
"""
import getpass
import hashlib
import os
import secrets
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

import turso_sync
from accounts import ADMIN

ten = (sys.argv[1] if len(sys.argv) > 1 else "admin").lower()
if ten not in ADMIN:
    sys.exit(f"'{ten}' không nằm trong KHO_ADMIN ({', '.join(sorted(ADMIN))})")
mk = os.getenv("MAT_KHAU") or getpass.getpass(f"Mật khẩu cho {ten}: ")
if not 8 <= len(mk) <= 128:
    sys.exit("Mật khẩu cần 8–128 ký tự")

dong_bo = None
if turso_sync.BAT:
    dong_bo = turso_sync.DongBo(tempfile.mkdtemp())
    dong_bo.keo()
    danh_ba = dong_bo.root / "kho.db.accounts.db"          # tên file của bản chạy trên Vercel
else:
    danh_ba = Path((os.getenv("KHO_DB") or str(Path(__file__).with_name("kho.db"))) + ".accounts.db")

with closing(sqlite3.connect(danh_ba, isolation_level=None)) as c:
    c.execute("CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, salt BLOB, password BLOB)")
    c.execute("CREATE TABLE IF NOT EXISTS sessions(key TEXT PRIMARY KEY, owner TEXT, expires INTEGER)")
    salt = secrets.token_bytes(16)
    c.execute("INSERT INTO users VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET salt=excluded.salt, password=excluded.password",
              (ten, salt, hashlib.pbkdf2_hmac("sha256", mk.encode(), salt, 600000)))
    c.execute("DELETE FROM sessions WHERE owner=?", (ten,))     # đăng xuất các phiên cũ của tài khoản này
if dong_bo:
    dong_bo.day()
print(f"Đã đặt mật khẩu cho tài khoản quản trị '{ten}'" + (" trên Turso" if dong_bo else f" trong {danh_ba}"))
