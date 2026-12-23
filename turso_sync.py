"""Lưu các file SQLite của Kho ETHT lên Turso (SQLite trên cloud).

Vercel chỉ có /tmp và /tmp mất khi máy chủ tạm bị thu hồi, nên mỗi request:
  1. kéo về những file mà Turso có bản mới hơn (so số phiên bản, rất nhẹ),
  2. chạy app như bình thường trên file SQLite cục bộ,
  3. đẩy lên những file vừa đổi; nếu nơi khác đã ghi trước thì huỷ và báo 409.
Mỗi file .db (danh bạ tài khoản + mỗi kho một file) là một dòng trong bảng kho_files.

Cấu hình (biến môi trường trên Vercel):
  TURSO_DATABASE_URL  libsql://ten-db-ten-org.turso.io
  TURSO_AUTH_TOKEN    token tạo bằng: turso db tokens create ten-db
"""
import base64
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

URL = os.getenv("TURSO_DATABASE_URL", "").strip().replace("libsql://", "https://", 1).rstrip("/")
TOKEN = os.getenv("TURSO_AUTH_TOKEN", "").strip()
BAT = bool(URL and TOKEN)


class XungDot(Exception):
    """Nơi khác vừa ghi cùng file: thao tác này không được lưu."""


def _arg(v):
    if v is None:
        return {"type": "null"}
    if isinstance(v, int):
        return {"type": "integer", "value": str(v)}
    if isinstance(v, bytes):
        return {"type": "blob", "base64": base64.b64encode(v).decode()}
    return {"type": "text", "value": str(v)}


def _val(v):
    t = v["type"]
    if t == "integer":
        return int(v["value"])
    if t == "blob":
        b = v["base64"]
        return base64.b64decode(b + "=" * (-len(b) % 4))
    return None if t == "null" else v["value"]


def _gui(lenh, baton=None, dong=True, url=None, token=None):
    """Một lượt /v2/pipeline. lenh: [(sql, args)]. Trả (kết quả từng lệnh, baton để chạy tiếp)."""
    req = [{"type": "execute", "stmt": {"sql": s, "args": [_arg(a) for a in a_]}} for s, a_ in lenh]
    body = {"baton": baton, "requests": req + ([{"type": "close"}] if dong else [])}
    r = urllib.request.Request((url or URL) + "/v2/pipeline", json.dumps(body).encode(),
                               {"Authorization": "Bearer " + (token or TOKEN), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=25) as f:
            out = json.load(f)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Turso trả lỗi {e.code}: {e.read()[:200].decode(errors='replace')}") from None
    kq = []
    for o in out["results"][:len(req)]:
        if o["type"] == "error":
            raise RuntimeError("Turso: " + o["error"]["message"])
        res = o["response"]["result"]
        kq.append({"rows": [[_val(v) for v in row] for row in res["rows"]], "doi": res["affected_row_count"]})
    return kq, out.get("baton")


class DongBo:
    """Đồng bộ mọi file *.db nằm trực tiếp trong thư mục root với Turso."""

    def __init__(self, root, url=None, token=None, bo_qua=()):
        self.root, self.url, self.token, self.bo_qua = Path(root), url, token, set(bo_qua)
        self.root.mkdir(parents=True, exist_ok=True)
        self.ver = {}   # tên file -> phiên bản trên Turso lúc đồng bộ gần nhất
        self.dau = {}   # tên file -> (mtime_ns, size) ngay sau lần đồng bộ đó
        self._sql([("CREATE TABLE IF NOT EXISTS kho_files(name TEXT PRIMARY KEY, ver INTEGER NOT NULL, data BLOB NOT NULL)", ())])

    def _sql(self, lenh, **kw):
        return _gui(lenh, url=self.url, token=self.token, **kw)

    def _dau(self, p):
        st = p.stat()
        return st.st_mtime_ns, st.st_size

    def keo(self):
        """Lấy về các file Turso có bản khác bản đang giữ; xoá file đã bị xoá ở nơi khác."""
        tren = dict(self._sql([("SELECT name, ver FROM kho_files", ())])[0][0]["rows"])
        can = [n for n, v in tren.items() if self.ver.get(n) != v or self.dau.get(n) is None
               or not (self.root / n).exists()]
        if can:
            dau_hoi = ",".join("?" * len(can))
            for ten, ver, data in self._sql([(f"SELECT name, ver, data FROM kho_files WHERE name IN ({dau_hoi})", can)])[0][0]["rows"]:
                p = self.root / ten
                tam = p.with_name(ten + ".tai")
                tam.write_bytes(data)
                os.replace(tam, p)
                self.ver[ten], self.dau[ten] = ver, self._dau(p)
        for ten in [n for n in self.ver if n not in tren]:
            (self.root / ten).unlink(missing_ok=True)
            self.ver.pop(ten)
            self.dau.pop(ten, None)

    def _co(self):
        return {p.name: p for p in self.root.glob("*.db") if p.name not in self.bo_qua}

    def huy(self):
        """Sau XungDot: bỏ thay đổi chưa lưu được, lấy lại bản trên Turso."""
        for n in self._co():
            if n not in self.ver:
                (self.root / n).unlink(missing_ok=True)
        self.dau.clear()
        self.keo()

    def day(self):
        """Đẩy các file vừa đổi lên trong một transaction. Ai đó ghi trước thì huỷ cả lượt và báo XungDot."""
        co = self._co()
        doi = [n for n, p in co.items() if self.dau.get(n) != self._dau(p)]
        xoa = [n for n in self.ver if n not in co]
        if not doi and not xoa:
            return
        lenh, moi = [], {}
        for n in doi:
            data = co[n].read_bytes()
            moi[n] = (self.ver.get(n, 0) + 1, self._dau(co[n]))
            if n in self.ver:
                lenh.append(("UPDATE kho_files SET data=?, ver=ver+1 WHERE name=? AND ver=?", (data, n, self.ver[n])))
            else:
                lenh.append(("INSERT INTO kho_files VALUES(?,1,?) ON CONFLICT(name) DO NOTHING", (n, data)))
        lenh += [("DELETE FROM kho_files WHERE name=? AND ver=?", (n, self.ver[n])) for n in xoa]
        kq, baton = self._sql([("BEGIN IMMEDIATE", ())] + lenh, dong=False)
        ok = all(r["doi"] == 1 for r in kq[1:])
        self._sql([("COMMIT" if ok else "ROLLBACK", ())], baton=baton)
        if not ok:
            raise XungDot()
        for n, (v, d) in moi.items():
            self.ver[n], self.dau[n] = v, d
        for n in xoa:
            self.ver.pop(n)
            self.dau.pop(n, None)
