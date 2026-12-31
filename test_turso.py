"""Kiểm thử đồng bộ Turso (turso_sync.py) với một máy chủ giả lập giao thức Hrana HTTP của Turso.

Chạy: python test_turso.py
Phần 1: hai bộ đồng bộ (như hai máy chủ tạm của Vercel) dùng chung một "Turso".
Phần 2: hai bản app thật, đăng ký ở máy A rồi đăng nhập, xem kho, ghi phiếu ở máy B.
"""
import base64
import json
import os
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).parent


def gia_lap_turso(db_file):
    """Máy chủ /v2/pipeline tối giản: mỗi baton giữ một kết nối SQLite (để chạy BEGIN…COMMIT qua nhiều lượt)."""
    luong, khoa = {}, threading.Lock()

    def gia_tri(v):
        if v is None:
            return {"type": "null"}
        if isinstance(v, int):
            return {"type": "integer", "value": str(v)}
        if isinstance(v, bytes):
            return {"type": "blob", "base64": base64.b64encode(v).decode().rstrip("=")}   # Turso bỏ dấu = cuối
        return {"type": "text", "value": v}

    def doi(a):
        t = a["type"]
        return None if t == "null" else int(a["value"]) if t == "integer" else \
            base64.b64decode(a["base64"] + "=" * (-len(a["base64"]) % 4)) if t == "blob" else a["value"]

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            assert self.path == "/v2/pipeline" and self.headers["Authorization"] == "Bearer khoa-thu"
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with khoa:
                baton = body.get("baton")
                c = luong.pop(baton) if baton else sqlite3.connect(db_file, isolation_level=None, check_same_thread=False, timeout=10)
                kq, dong = [], False
                for r in body["requests"]:
                    if r["type"] == "close":
                        dong = True
                        kq.append({"type": "ok", "response": {"type": "close"}})
                        continue
                    try:
                        cur = c.execute(r["stmt"]["sql"], [doi(a) for a in r["stmt"].get("args", [])])
                        rows = [[gia_tri(v) for v in row] for row in cur.fetchall()]
                        kq.append({"type": "ok", "response": {"type": "execute", "result": {
                            "cols": [], "rows": rows, "affected_row_count": max(cur.rowcount, 0), "last_insert_rowid": None}}})
                    except sqlite3.Error as e:
                        kq.append({"type": "error", "error": {"message": str(e)}})
                moi = None
                if dong:
                    c.close()
                else:
                    moi = secrets.token_hex(8)
                    luong[moi] = c
            out = json.dumps({"baton": moi, "base_url": None, "results": kq}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{s.server_port}"


def phan1(url, tmp):
    import turso_sync as T
    a = T.DongBo(tmp / "a", url, "khoa-thu")
    b = T.DongBo(tmp / "b", url, "khoa-thu")

    with sqlite3.connect(tmp / "a" / "kho1.db") as c:
        c.execute("CREATE TABLE t(x)")
        c.execute("INSERT INTO t VALUES (1)")
    a.day()
    b.keo()
    assert sqlite3.connect(tmp / "b" / "kho1.db").execute("SELECT x FROM t").fetchall() == [(1,)], "B phải thấy dữ liệu A vừa ghi"

    # cả hai sửa cùng lúc: A lưu trước, B bị báo xung đột và lấy lại bản của A
    a.keo(); b.keo()
    with sqlite3.connect(tmp / "a" / "kho1.db") as c:
        c.execute("INSERT INTO t VALUES (2)")
    with sqlite3.connect(tmp / "b" / "kho1.db") as c:
        c.execute("INSERT INTO t VALUES (99)")
    a.day()
    try:
        b.day()
        raise AssertionError("B phải bị xung đột")
    except T.XungDot:
        b.huy()
    assert sqlite3.connect(tmp / "b" / "kho1.db").execute("SELECT x FROM t ORDER BY x").fetchall() == [(1,), (2,)]

    # file mới bị xung đột thì bỏ; xoá file ở A thì B cũng mất file
    (tmp / "b" / "le.db").write_bytes(b"")
    b.huy()
    assert not (tmp / "b" / "le.db").exists()
    a.keo()
    (tmp / "a" / "kho1.db").unlink()
    a.day()
    b.keo()
    assert not (tmp / "b" / "kho1.db").exists(), "xoá ở A thì B cũng phải mất"
    b.day()   # không còn gì để đẩy
    print("  phần 1: đồng bộ, xung đột, xoá file — đạt")


def cong_trong():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def phan2(url, tmp):
    may = {}
    for ten in "ab":
        port = cong_trong()
        env = {**os.environ, "TURSO_DATABASE_URL": url, "TURSO_AUTH_TOKEN": "khoa-thu",
               "KHO_DB": str(tmp / ("app-" + ten) / "kho.db")}
        env.pop("VERCEL", None)
        (tmp / ("app-" + ten)).mkdir()
        p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--port", str(port)], cwd=HERE, env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        may[ten] = (p, f"http://127.0.0.1:{port}")
    try:
        for p, base in may.values():
            for _ in range(100):
                try:
                    urllib.request.urlopen(base + "/login", timeout=1)
                    break
                except Exception:
                    if p.poll() is not None:
                        raise RuntimeError(p.stderr.read().decode())
                    time.sleep(.1)

        def goi(m, path, data=None, cookie="", method=None):
            req = urllib.request.Request(may[m][1] + path, json.dumps(data).encode() if data is not None else None,
                                         {"Content-Type": "application/json", "Cookie": cookie}, method=method)
            try:
                with urllib.request.urlopen(req) as r:
                    return r.status, json.loads(r.read() or b"null"), r.headers.get("set-cookie", "")
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read() or b"null"), ""

        s, _, ck = goi("a", "/signup", {"username": "anhhung", "password": "matkhau-dai-123"})
        assert s == 200, s
        s, _, ck_b = goi("b", "/login", {"username": "anhhung", "password": "matkhau-dai-123"})
        assert s == 200, "tài khoản tạo ở máy A phải đăng nhập được ở máy B"
        ck_a, ck_b = ck.split(";")[0], ck_b.split(";")[0]
        assert goi("b", "/login", {"username": "anhhung", "password": "sai-mat-khau"})[0] == 401

        s, kho, _ = goi("a", "/warehouses", {"name": "Kho Minh Khai", "demo": False}, ck_a)
        assert s == 200, (s, kho)
        wid = kho["id"]
        s, ds, _ = goi("b", "/warehouses", cookie=ck_b)
        assert any(k["name"] == "Kho Minh Khai" for k in ds["list"]), "kho tạo ở A phải hiện ở B"

        s, _, _ = goi("b", f"/w/{wid}/items", {"code": "CAP-01", "name": "Cáp đồng 2x1.5", "uom": "m", "kind": "vattu"}, ck_b)
        assert s == 200, s
        s, r, _ = goi("b", f"/w/{wid}/nhap", {"item": "CAP-01", "sl": 25, "nguoi": "Anh Hùng"}, ck_b)
        assert s == 200, (s, r)
        s, items, _ = goi("a", f"/w/{wid}/items", cookie=ck_a)
        assert [(i["code"], i["ton"]) for i in items] == [("CAP-01", 25)], items

        # máy A khởi động lại (như Vercel thu hồi máy chủ): dữ liệu vẫn còn nhờ Turso
        p, base = may["a"]
        p.terminate(); p.wait()
        shutil.rmtree(tmp / "app-a")
        (tmp / "app-a").mkdir()
        port = cong_trong()
        env = {**os.environ, "TURSO_DATABASE_URL": url, "TURSO_AUTH_TOKEN": "khoa-thu", "KHO_DB": str(tmp / "app-a" / "kho.db")}
        env.pop("VERCEL", None)
        p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--port", str(port)], cwd=HERE, env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        may["a"] = (p, f"http://127.0.0.1:{port}")
        for _ in range(100):
            try:
                urllib.request.urlopen(may["a"][1] + "/login", timeout=1)
                break
            except Exception:
                time.sleep(.1)
        s, _, ck = goi("a", "/login", {"username": "anhhung", "password": "matkhau-dai-123"})
        assert s == 200, "sau khi máy chủ khởi động lại vẫn phải đăng nhập được"
        s, items, _ = goi("a", f"/w/{wid}/items", cookie=ck.split(";")[0])
        assert [(i["code"], i["ton"]) for i in items] == [("CAP-01", 25)], items
        print("  phần 2: đăng ký ở A, đăng nhập/ghi phiếu ở B, khởi động lại vẫn còn dữ liệu — đạt")
    finally:
        for p, _ in may.values():
            p.terminate()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        phan1(gia_lap_turso(str(tmp / "turso1.db")), tmp / "p1")
        phan2(gia_lap_turso(str(tmp / "turso2.db")), tmp)
    print("OK — đồng bộ Turso đạt")
