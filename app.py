"""Quản lý vật tư / chế mã — ETHT.  Chạy: uvicorn app:app --reload"""
from accounts import current_db, current_user, portal
import hashlib
import os
import sqlite3
from contextlib import closing
from typing import List, Optional, Literal

from datetime import date

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response

import excel_io
from pydantic import BaseModel, Field

HERE = os.path.dirname(os.path.abspath(__file__))
# Trên Vercel ổ đĩa chỉ đọc, chỉ /tmp ghi được — và /tmp mất khi instance bị thu hồi.
# Vì vậy bản trên Vercel là bản DEMO, trừ khi cấu hình Turso (turso_sync.py) để giữ dữ liệu thật.
TREN_VERCEL = bool(os.environ.get("VERCEL"))
DB = os.environ.get("KHO_DB") or ("/tmp/kho/kho.db" if TREN_VERCEL else os.path.join(HERE, "kho.db"))
os.makedirs(os.path.dirname(DB), exist_ok=True)
MAX_CAP = 10        # chặn định mức lặp vòng
EPS = 1e-9          # ponytail: sai số float khi so tồn; đổi sang Decimal nếu cần số lẻ chính xác

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS mua_ngoai (
  don TEXT PRIMARY KEY, ghi_chu TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
  code   TEXT PRIMARY KEY,
  name   TEXT NOT NULL,
  uom    TEXT NOT NULL DEFAULT 'cái',
  kind   TEXT NOT NULL CHECK(kind IN ('vattu','ma')),
  active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS bom (
  parent TEXT NOT NULL REFERENCES items(code),
  child  TEXT NOT NULL REFERENCES items(code),
  qty    REAL NOT NULL CHECK(qty > 0),
  PRIMARY KEY (parent, child)
);
CREATE TABLE IF NOT EXISTS docs (
  id      INTEGER PRIMARY KEY,
  ts      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  type    TEXT NOT NULL CHECK(type IN ('che','nhap','dieuchinh','huy')),
  item    TEXT, qty REAL,
  nguoi   TEXT, note TEXT,
  nhan    TEXT,
  khach   TEXT, don_hang TEXT,
  huy_boi INTEGER REFERENCES docs(id),
  goc     INTEGER REFERENCES docs(id)
);
CREATE TABLE IF NOT EXISTS moves (
  id     INTEGER PRIMARY KEY,
  doc_id INTEGER NOT NULL REFERENCES docs(id),
  item   TEXT NOT NULL REFERENCES items(code),
  qty    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_moves_item ON moves(item);
CREATE TABLE IF NOT EXISTS chuyen (
  id     INTEGER PRIMARY KEY,
  ts     TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  ngay   TEXT, xe TEXT, tai_xe TEXT, sdt TEXT, tuyen TEXT, note TEXT, nguoi TEXT,
  trang_thai TEXT NOT NULL DEFAULT 'Chờ giao'
         CHECK(trang_thai IN ('Chờ giao','Đang giao','Đã giao','Đã hủy'))
);
CREATE TABLE IF NOT EXISTS chuyen_phieu (
  chuyen_id INTEGER NOT NULL REFERENCES chuyen(id),
  doc_id    INTEGER NOT NULL UNIQUE REFERENCES docs(id)
);
CREATE TABLE IF NOT EXISTS don (
  id      INTEGER PRIMARY KEY,
  ts      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  ma      TEXT NOT NULL UNIQUE,
  loai    TEXT NOT NULL DEFAULT 'ban' CHECK(loai IN ('ban','mua')),
  doi_tac TEXT, ngay TEXT, han TEXT, note TEXT, nguoi TEXT,
  huy     INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS don_dong (
  don_id INTEGER NOT NULL REFERENCES don(id),
  item   TEXT NOT NULL REFERENCES items(code),
  sl     REAL NOT NULL CHECK(sl > 0),
  PRIMARY KEY (don_id, item)
);
CREATE VIEW IF NOT EXISTS ton AS SELECT item, SUM(qty) AS ton FROM moves GROUP BY item;
"""


def db(path: str = None) -> sqlite3.Connection:
    c = sqlite3.connect(path or current_db.get() or DB, isolation_level=None)   # tự quản lý transaction
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def init(path: str = None) -> None:
    with closing(sqlite3.connect(path or DB)) as c:
        c.executescript(SCHEMA)
        if "category" not in {r[1] for r in c.execute("PRAGMA table_info(items)")}:
            c.execute("ALTER TABLE items ADD COLUMN category TEXT")
            c.execute("UPDATE items SET category='custom' WHERE kind='ma' AND name LIKE '[Chế] %'")
        cot = {r[1] for r in c.execute("PRAGMA table_info(docs)")}
        if "nhan" not in cot:                       # DB cũ: thêm cột nhãn phiếu
            c.execute("ALTER TABLE docs ADD COLUMN nhan TEXT")
            c.execute("UPDATE docs SET nhan=CASE type WHEN 'che' THEN 'Chế mã' "
                      "WHEN 'nhap' THEN 'Nhập kho' WHEN 'huy' THEN 'Hoàn phiếu' "
                      "ELSE 'Điều chỉnh' END WHERE nhan IS NULL")
        if "ben" not in {r[1] for r in c.execute("PRAGMA table_info(mua_ngoai)")}:
            c.execute("ALTER TABLE mua_ngoai ADD COLUMN ben TEXT")
        if "ck_phieu" not in cot:                   # phiếu đối ứng ở kho bên kia khi chuyển kho
            c.execute("ALTER TABLE docs ADD COLUMN ck_phieu INTEGER")
        if "delivery" not in cot:
            c.execute("ALTER TABLE docs ADD COLUMN delivery TEXT")
        cot_i = {r[1] for r in c.execute("PRAGMA table_info(items)")}
        for moi, kieu in (("min_ton", "REAL"), ("gia", "REAL"), ("vi_tri", "TEXT")):
            if moi not in cot_i:                    # tồn tối thiểu, đơn giá, vị trí kệ
                c.execute(f"ALTER TABLE items ADD COLUMN {moi} {kieu}")
        if "stt" not in cot_i:                      # thứ tự hiển thị; DB cũ: rowid = thứ tự đã nạp vào
            c.execute("ALTER TABLE items ADD COLUMN stt INTEGER")
            c.execute("UPDATE items SET stt=rowid")
        for moi in ("khach", "don_hang"):            # DB cũ: thêm khách hàng / đơn hàng
            if moi not in cot:
                c.execute(f"ALTER TABLE docs ADD COLUMN {moi} TEXT")
        c.commit()


# ---------------------------------------------------------------- động cơ BOM

def explode(c, lines):
    """Nổ định mức nhiều cấp. lines=[(ma, sl)] -> [{code,name,uom,can_dung,ton}],
    theo thứ tự dòng của bảng định mức (rowid = thứ tự nạp)."""
    if not lines:
        return []
    seed = " UNION ALL ".join(["SELECT ? AS code, ? AS qty"] * len(lines))
    params = [v for ma, sl in lines for v in (ma, sl)]
    rows = c.execute(f"""
        WITH RECURSIVE seed(code, qty) AS ({seed}),
        ex(code, qty, cap, tt) AS (
          SELECT code, qty, 0, printf('%09d', ROW_NUMBER() OVER ()) FROM seed
          UNION ALL
          SELECT b.child, e.qty * b.qty, e.cap + 1, e.tt || printf('.%09d', b.rowid)
            FROM ex e JOIN bom b ON b.parent = e.code
           WHERE e.cap < {MAX_CAP}
        )
        SELECT e.code, i.name, i.uom,
               ROUND(SUM(e.qty), 6) AS can_dung,
               COALESCE(t.ton, 0)   AS ton
          FROM ex e JOIN items i ON i.code = e.code
          LEFT JOIN ton t ON t.item = e.code
         WHERE e.code NOT IN (SELECT parent FROM bom)
         GROUP BY e.code ORDER BY MIN(e.tt)
    """, params).fetchall()
    return [dict(r) for r in rows]


def check_ma(c, ma):
    """Mã phải tồn tại và phải có định mức, nếu không 'nổ' nó sẽ ra chính nó."""
    if not c.execute("SELECT 1 FROM items WHERE code=?", (ma,)).fetchone():
        raise HTTPException(404, f"Không có mã '{ma}'")
    if not c.execute("SELECT 1 FROM bom WHERE parent=?", (ma,)).fetchone():
        raise HTTPException(400, f"Mã '{ma}' chưa có định mức vật tư")


def nguoi_lap(ten):
    """Người lập phiếu: tên gõ tay, không có thì lấy tài khoản đang đăng nhập."""
    return (ten or "").strip() or current_user.get()


def thieu_hang(need):
    return [x for x in need if x["ton"] + EPS < x["can_dung"]]


# ---------------------------------------------------------------- API

app = FastAPI(title="Kho ETHT")


class Line(BaseModel):
    ma: str
    sl: float = Field(gt=0)


class Che(BaseModel):
    ma: str
    sl: float = Field(gt=0)
    khach: Optional[str] = None
    don_hang: Optional[str] = None
    nguoi: Optional[str] = None
    note: Optional[str] = None


class Nhap(BaseModel):
    don_hang: Optional[str] = None
    item: str
    sl: float = Field(gt=0)
    ben: Optional[str] = None       # bên giao hàng; lưu ở cột khach
    nguoi: Optional[str] = None
    note: Optional[str] = None


class BomLine(BaseModel):
    parent: str
    child: str
    qty: float = Field(gt=0)


class Item(BaseModel):
    code: str
    name: str
    uom: str = "cái"
    kind: str = "vattu"
    category: Optional[Literal["ready", "custom"]] = None


class ProductCategory(BaseModel):
    code: str
    category: Literal["ready", "custom"]


@app.put("/items/category")
def set_category(r: ProductCategory):
    with closing(db()) as c:
        if not c.execute("UPDATE items SET category=? WHERE code=? AND kind='ma'",
                         (r.category, r.code)).rowcount:
            raise HTTPException(404, "Không tìm thấy thành phẩm")
    return {"ok": True}


@app.get("/")
def home():
    return FileResponse(os.path.join(HERE, "index.html"))


@app.get("/items")
def items(kind: Optional[str] = None):
    c = db()
    try:
        q = ("SELECT i.*, COALESCE(t.ton,0) AS ton, "
             "EXISTS(SELECT 1 FROM bom WHERE parent=i.code) AS co_bom, "
             "EXISTS(SELECT 1 FROM bom WHERE child=i.code)  AS duoc_dung "
             "FROM items i LEFT JOIN ton t ON t.item=i.code")
        p = ()
        if kind:
            q += " WHERE i.kind=?"
            p = (kind,)
        return [dict(r) for r in c.execute(q + f" ORDER BY {excel_io.XEP}", p)]
    finally:
        c.close()


class MuaNgoai(BaseModel):
    don: str = Field(min_length=1, max_length=100)
    ghi_chu: str = Field(max_length=4000)
    ben: Optional[str] = Field(None, max_length=200)


@app.get("/mua-ngoai")
def mua_ngoai(don: str):
    with closing(db()) as c:
        row = c.execute("SELECT ghi_chu, ben FROM mua_ngoai WHERE don=?", (don.strip(),)).fetchone()
        return {"ghi_chu": row[0] if row else "", "ben": (row[1] or "") if row else ""}


@app.put("/mua-ngoai")
def luu_mua_ngoai(r: MuaNgoai):
    if not r.don.strip():
        raise HTTPException(400, "Thiếu số đơn hàng")
    with closing(db()) as c:
        c.execute("INSERT OR REPLACE INTO mua_ngoai(don,ghi_chu,ben) VALUES (?,?,?)",
                  (r.don.strip(), r.ghi_chu.strip(), (r.ben or "").strip() or None))
    return {"ok": True}



@app.get("/bom/{ma}")
def bom(ma: str, sl: float = 1):
    """Cấu tạo 1 mã: 1 cấp + bóc phẳng ra vật tư."""
    c = db()
    try:
        check_ma(c, ma)
        mot_cap = [dict(r) for r in c.execute("""
            SELECT b.child AS code, i.name, i.uom, b.qty, i.kind,
                   EXISTS(SELECT 1 FROM bom WHERE parent=b.child) AS la_ma
              FROM bom b JOIN items i ON i.code=b.child
             WHERE b.parent=? ORDER BY b.rowid""", (ma,))]
        return {"ma": ma, "sl": sl, "mot_cap": mot_cap, "vat_tu": explode(c, [(ma, sl)])}
    finally:
        c.close()


@app.post("/explode")
def explode_many(lines: List[Line]):
    """Cột 'Tổng' của Excel: bóc nhiều mã, cộng dồn vật tư trùng nhau."""
    c = db()
    try:
        for l in lines:
            check_ma(c, l.ma)
        need = explode(c, [(l.ma, l.sl) for l in lines])
        return {"vat_tu": need, "thieu": thieu_hang(need)}
    finally:
        c.close()


def che(r: Che):
    """Chế 1 mã: nổ định mức -> kiểm tra đủ -> ghi phiếu + trừ tồn, trong 1 transaction."""
    c = db()
    try:
        check_ma(c, r.ma)
        c.execute("BEGIN IMMEDIATE")
        try:
            need = explode(c, [(r.ma, r.sl)])
            thieu = thieu_hang(need)
            if thieu:
                c.execute("ROLLBACK")
                raise HTTPException(409, {"loi": "Không đủ vật tư trong kho", "thieu": thieu})
            did = c.execute(
                "INSERT INTO docs(type,item,qty,khach,don_hang,nguoi,note,nhan) "
                "VALUES('che',?,?,?,?,?,?,'Chế mã')",
                (r.ma, r.sl, r.khach, r.don_hang, nguoi_lap(r.nguoi), r.note)).lastrowid
            c.executemany("INSERT INTO moves(doc_id,item,qty) VALUES(?,?,?)",
                          [(did, x["code"], -x["can_dung"]) for x in need])
            c.execute("COMMIT")
        except HTTPException:
            raise
        except Exception:
            c.execute("ROLLBACK")
            raise
        return {"doc_id": did, "ma": r.ma, "sl": r.sl, "da_tru": need}
    finally:
        c.close()


def thao(r: Che):
    """Tháo một mã đã lắp ra, trả vật tư về kho. Ngược chiều với /che."""
    c = db()
    try:
        check_ma(c, r.ma)
        c.execute("BEGIN IMMEDIATE")
        try:
            tra = explode(c, [(r.ma, r.sl)])
            did = c.execute("INSERT INTO docs(type,item,qty,khach,don_hang,nguoi,note,nhan) "
                            "VALUES('dieuchinh',?,?,?,?,?,?,'Tháo mã')",
                            (r.ma, r.sl, r.khach, r.don_hang, nguoi_lap(r.nguoi), r.note)).lastrowid
            c.executemany("INSERT INTO moves(doc_id,item,qty) VALUES(?,?,?)",
                          [(did, x["code"], x["can_dung"]) for x in tra])
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        return {"doc_id": did, "ma": r.ma, "sl": r.sl, "da_tra": tra}
    finally:
        c.close()


@app.post("/nhap")
def nhap(r: Nhap):
    c = db()
    try:
        if not c.execute("SELECT 1 FROM items WHERE code=?", (r.item,)).fetchone():
            raise HTTPException(404, f"Không có vật tư '{r.item}'")
        c.execute("BEGIN IMMEDIATE")
        did = c.execute("INSERT INTO docs(type,item,qty,khach,don_hang,nguoi,note,nhan) "
                        "VALUES('nhap',?,?,?,?,?,?,'Nhập kho')",
                        (r.item, r.sl, r.ben, r.don_hang, nguoi_lap(r.nguoi), r.note)).lastrowid
        c.execute("INSERT INTO moves(doc_id,item,qty) VALUES(?,?,?)", (did, r.item, r.sl))
        c.execute("COMMIT")
        return {"doc_id": did}
    finally:
        c.close()


class Xuat(BaseModel):
    ma: str
    sl: float = Field(gt=0)
    ben: Optional[str] = None       # bên nhận hàng; lưu ở cột khach
    don_hang: Optional[str] = None
    nguoi: Optional[str] = None
    note: Optional[str] = None


@app.post("/xuat")
def xuat(r: Xuat):
    """Xuất bộ cho một bên. Kho còn đủ thành phẩm thì trừ thành phẩm;
    không đủ thì lắp từ vật tư theo định mức (như chế mã)."""
    # ponytail: không trộn nửa thành phẩm nửa vật tư; cần thì tách 2 phiếu
    with closing(db()) as c:
        tp = c.execute("SELECT i.code, i.name, i.uom, COALESCE(t.ton,0) ton FROM items i "
                       "LEFT JOIN ton t ON t.item=i.code WHERE i.code=?", (r.ma,)).fetchone()
        if not tp:
            raise HTTPException(404, f"Không có mã '{r.ma}'")
        c.execute("BEGIN IMMEDIATE")
        try:
            tru = [{**dict(tp), "can_dung": r.sl}]
            if tp["ton"] + EPS < r.sl and c.execute("SELECT 1 FROM bom WHERE parent=?", (r.ma,)).fetchone():
                tru = explode(c, [(r.ma, r.sl)])
            thieu = thieu_hang(tru)
            if thieu:
                raise HTTPException(409, {"loi": "Không đủ hàng trong kho", "thieu": thieu})
            did = c.execute("INSERT INTO docs(type,item,qty,khach,don_hang,nguoi,note,nhan) "
                            "VALUES('che',?,?,?,?,?,?,'Xuất kho')",
                            (r.ma, r.sl, r.ben, r.don_hang, nguoi_lap(r.nguoi), r.note)).lastrowid
            c.executemany("INSERT INTO moves(doc_id,item,qty) VALUES(?,?,?)",
                          [(did, x["code"], -x["can_dung"]) for x in tru])
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        return {"doc_id": did, "da_tru": tru}


@app.get("/xuat-thang")
def xuat_thang():
    """Số bộ đã xuất theo tháng, theo mã. Tính cả phiếu chế mã cũ, bỏ phiếu đã hoàn."""
    with closing(db()) as c:
        return [dict(r) for r in c.execute("""
            SELECT strftime('%Y-%m', d.ts) AS thang, d.item AS code, i.name, i.uom,
                   SUM(d.qty) AS so_bo, COUNT(*) AS so_phieu
              FROM docs d JOIN items i ON i.code=d.item
             WHERE d.type='che' AND d.huy_boi IS NULL
             GROUP BY thang, d.item ORDER BY thang DESC, so_bo DESC, d.item""")]


class CheDoi(BaseModel):
    them: List[Line] = Field(default_factory=list, max_length=30)
    goc: str
    sl_goc: float = Field(gt=0)
    dich: str
    sl_dich: float = Field(gt=0)
    ben: Optional[str] = None
    nguoi: Optional[str] = None
    note: Optional[str] = None


def bang_che(c, r: CheDoi):
    """Bảng chế như file Excel: hàng gốc vs hàng cần chế, từng vật tư ->
    sang (dùng lại), xuất kho (thiếu phải lấy thêm), nhập kho (thừa trả về)."""
    if r.goc == r.dich:
        raise HTTPException(400, "Hàng gốc và hàng cần chế phải khác nhau")
    check_ma(c, r.goc)
    outputs = [(r.dich, r.sl_dich)] + [(line.ma, line.sl) for line in r.them]
    if len({r.goc, *(code for code, _ in outputs)}) != len(outputs) + 1:
        raise HTTPException(400, "Các mã hàng phải khác nhau")
    for code, _ in outputs:
        check_ma(c, code)
    # Định mức 1 bộ của từng mã, như cột "VN-6B 240-CU/3" trong file bảng chế.
    dm = [{x["code"]: x for x in explode(c, [(code, 1)])} for code in [r.goc] + [o[0] for o in outputs]]
    rows = []
    for code in dict.fromkeys(k for d in dm for k in d):
        x = next(d[code] for d in dm if code in d)
        per = [d[code]["can_dung"] if code in d else 0 for d in dm]
        g = round(per[0] * r.sl_goc, 6)
        ra = [round(q * sl, 6) for q, (_, sl) in zip(per[1:], outputs)]
        d = round(sum(ra), 6)
        rows.append({"code": code, "name": x["name"], "uom": x["uom"], "ton": x["ton"],
                     "dm": per, "ra": ra,
                     "goc": g, "dich": d, "sang": min(g, d),
                     "xuat": round(max(d - g, 0), 6), "nhap": round(max(g - d, 0), 6)})
    tp = c.execute("SELECT i.code, i.name, i.uom, COALESCE(t.ton,0) ton FROM items i "
                   "LEFT JOIN ton t ON t.item=i.code WHERE i.code=?", (r.goc,)).fetchone()
    thieu = [{**dict(tp), "can_dung": r.sl_goc}] if tp["ton"] + EPS < r.sl_goc else []
    thieu += [{**x, "can_dung": x["xuat"]} for x in rows if x["ton"] + EPS < x["xuat"]]
    return rows, thieu


@app.post("/che-doi")
def che_doi(r: CheDoi, ap_dung: bool = False):
    """ap_dung=false -> chỉ tính bảng. true -> ghi 1 phiếu: trừ hàng gốc,
    cộng hàng cần chế, vật tư chênh lệch xuất/nhập kho."""
    with closing(db()) as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            rows, thieu = bang_che(c, r)
            if not ap_dung:
                c.execute("ROLLBACK")
                return {"rows": rows, "thieu": thieu}
            if thieu:
                raise HTTPException(409, {"loi": "Không đủ hàng để chế", "thieu": thieu})
            note = f"Chế từ {r.sl_goc:g} {r.goc}" + (f" — {r.note}" if r.note else "")
            did = c.execute("INSERT INTO docs(type,item,qty,khach,nguoi,note,nhan) "
                            "VALUES('dieuchinh',?,?,?,?,?,'Chế đổi')",
                            (r.dich, r.sl_dich, r.ben, nguoi_lap(r.nguoi), note)).lastrowid
            mv = [(did, r.goc, -r.sl_goc), (did, r.dich, r.sl_dich)]
            if r.them:
                more = ", ".join(f"{x.sl:g} {x.ma}" for x in r.them)
                c.execute("UPDATE docs SET note=? WHERE id=?", (f"{note} · Chế thêm {more}", did))
                mv.extend((did, x.ma, x.sl) for x in r.them)
            mv += [(did, x["code"], x["nhap"] - x["xuat"]) for x in rows if x["nhap"] or x["xuat"]]
            c.executemany("INSERT INTO moves(doc_id,item,qty) VALUES(?,?,?)", mv)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        return {"doc_id": did, "rows": rows}


class GoiY(BaseModel):
    goc: str
    sl_goc: float = Field(gt=0)
    dich: List[str] = Field(min_length=1, max_length=4)


def goi_y(c, r: GoiY):
    """Gợi ý chia hàng gốc ra các mã đích, thử mọi tổ hợp số bộ nguyên.
    Điều kiện: phần phải lấy thêm của mỗi vật tư không vượt tồn kho.
    Ba phương án: ít lấy thêm nhất · chế được nhiều bộ nhất · dùng hết hàng gốc nhất."""
    from itertools import product
    if r.goc in r.dich or len(set(r.dich)) != len(r.dich):
        raise HTTPException(400, "Các mã hàng phải khác nhau")
    for code in [r.goc, *r.dich]:
        check_ma(c, code)
    goc = {x["code"]: x for x in explode(c, [(r.goc, r.sl_goc)])}
    dm = [{x["code"]: x for x in explode(c, [(code, 1)])} for code in r.dich]
    vt = sorted(goc.keys() | set().union(*dm))
    ton = {k: (goc.get(k) or next(d[k] for d in dm if k in d))["ton"] for k in vt}
    co = {k: goc[k]["can_dung"] if k in goc else 0 for k in vt}
    # Mỗi mã tối đa bao nhiêu bộ nếu chế riêng mã đó (hàng gốc + tồn kho).
    tran = [int(min((co[k] + ton[k]) / q["can_dung"] for k, q in d.items() if q["can_dung"] > 0) + EPS)
            for d in dm]
    # ponytail: vét cạn, giới hạn ~20 mức mỗi mã; đổi sang quy hoạch tuyến tính nếu cần nhiều mã hơn.
    buoc = [max(1, -(-t // 20)) for t in tran]
    ket = []
    for sl in product(*[range(0, t + 1, b) for t, b in zip(tran, buoc)]):
        if not any(sl):
            continue
        can = {k: sum(d[k]["can_dung"] * n for d, n in zip(dm, sl) if k in d) for k in vt}
        lay = {k: max(can[k] - co[k], 0) for k in vt}
        if any(lay[k] > ton[k] + EPS for k in vt):
            continue
        thua = [max(co[k] - can[k], 0) / co[k] for k in vt if co[k]]
        ket.append({"sl": list(sl), "bo": sum(sl),
                    "lay": sum(1 for k in vt if lay[k] > EPS),
                    "tra": sum(1 for k in vt if co[k] - can[k] > EPS),
                    "du": round(sum(thua) / max(len(thua), 1), 4)})
    if not ket:
        return {"dich": r.dich, "tran": tran, "phuong_an": []}
    chon = [
        ("Ít phải lấy thêm nhất", "Tận dụng vật tư tháo ra, ít loại phải lấy từ kho nhất.",
         ket, lambda k: (k["lay"], -k["bo"], k["du"])),
        ("Chế được nhiều bộ nhất", "Dùng thêm tồn kho để ra nhiều bộ nhất.",
         ket, lambda k: (-k["bo"], k["lay"], k["du"])),
        ("Dùng hết hàng gốc nhất", "Ít vật tư thừa phải trả lại kho nhất.",
         ket, lambda k: (k["du"], k["lay"], -k["bo"])),
    ]
    pa, da_co = [], set()
    for ten, mo_ta, ds, key in chon:
        if ds:
            best = min(ds, key=key)
            pa.append({"ten": ten, "mo_ta": mo_ta, **best, "trung": tuple(best["sl"]) in da_co})
            da_co.add(tuple(best["sl"]))
    return {"dich": r.dich, "tran": tran, "phuong_an": pa}


@app.post("/che-goi-y")
def che_goi_y(r: GoiY):
    with closing(db()) as c:
        return goi_y(c, r)


@app.post("/che-doi/excel")
def che_doi_excel(r: CheDoi):
    """Bảng chế ra Excel, đúng bố cục file kho đang dùng."""
    with closing(db()) as c:
        rows, _ = bang_che(c, r)
        codes = [r.goc, r.dich] + [x.ma for x in r.them]
        names = {k: v for k, v in c.execute(
            f"SELECT code,name FROM items WHERE code IN ({','.join('?' * len(codes))})", codes)}
    sl = [r.sl_goc, r.sl_dich] + [x.sl for x in r.them]
    return _xlsx(excel_io.bang_che([(k, names[k], q) for k, q in zip(codes, sl)], rows, r.ben, r.note),
                 "bang-che.xlsx")


@app.post("/phieu/{doc_id}/huy")
def huy(doc_id: int, nguoi: Optional[str] = None):
    """Hoàn phiếu: ghi dòng kho ngược dấu. Không sửa, không xoá dòng cũ."""
    c = db()
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            d = c.execute("SELECT * FROM docs WHERE id=?", (doc_id,)).fetchone()
            if not d:
                raise HTTPException(404, f"Không có phiếu #{doc_id}")
            if d["huy_boi"]:
                raise HTTPException(409, f"Phiếu #{doc_id} đã hoàn bằng phiếu #{d['huy_boi']}")
            if d["type"] == "huy":
                raise HTTPException(409, "Không hoàn phiếu hoàn")
            if d["nhan"] in CHUYEN_KHO:
                raise HTTPException(409, "Phiếu chuyển kho không hoàn được: hãy chuyển ngược lại từ kho nhận")
            cp = c.execute("SELECT c.id, c.trang_thai FROM chuyen_phieu p JOIN chuyen c ON c.id=p.chuyen_id "
                           "WHERE p.doc_id=?", (doc_id,)).fetchone()
            if cp and cp["trang_thai"] != "Chờ giao":
                raise HTTPException(409, f"Phiếu #{doc_id} đang ở chuyến #{cp['id']} ({cp['trang_thai']})")
            c.execute("DELETE FROM chuyen_phieu WHERE doc_id=?", (doc_id,))
            mv = c.execute("SELECT item, qty FROM moves WHERE doc_id=?", (doc_id,)).fetchall()
            # hoàn phiếu nhập = rút hàng ra, phải kiểm tra không âm tồn
            am = []
            for m in mv:
                if m["qty"] > 0:
                    t = c.execute("SELECT COALESCE(ton,0) t FROM ton WHERE item=?", (m["item"],)).fetchone()
                    if (t["t"] if t else 0) + EPS < m["qty"]:
                        am.append({"code": m["item"], "can_dung": m["qty"], "ton": t["t"] if t else 0})
            if am:
                raise HTTPException(409, {"loi": "Hoàn phiếu sẽ làm tồn âm", "thieu": am})
            nid = c.execute("INSERT INTO docs(type,item,qty,khach,don_hang,nguoi,note,goc,nhan) "
                            "VALUES('huy',?,?,?,?,?,?,?,'Hoàn phiếu')",
                            (d["item"], d["qty"], d["khach"], d["don_hang"], nguoi_lap(nguoi),
                             f"Hoàn phiếu #{doc_id}", doc_id)).lastrowid
            c.executemany("INSERT INTO moves(doc_id,item,qty) VALUES(?,?,?)",
                          [(nid, m["item"], -m["qty"]) for m in mv])
            c.execute("UPDATE docs SET huy_boi=? WHERE id=?", (nid, doc_id))
            c.execute("COMMIT")
        except HTTPException:
            c.execute("ROLLBACK")
            raise
        except Exception:
            c.execute("ROLLBACK")
            raise
        return {"doc_id": nid, "hoan_cho": doc_id}
    finally:
        c.close()


@app.get("/phieu")
def docs(limit: int = 100):
    c = db()
    try:
        return [dict(r) for r in c.execute("""
            SELECT d.*, i.name AS item_name,
                   (SELECT COUNT(*) FROM moves WHERE doc_id=d.id) AS so_dong
              FROM docs d LEFT JOIN items i ON i.code=d.item
             ORDER BY d.id DESC LIMIT ?""", (limit,))]
    finally:
        c.close()


@app.get("/phieu/{doc_id}")
def doc(doc_id: int):
    c = db()
    try:
        d = c.execute("SELECT * FROM docs WHERE id=?", (doc_id,)).fetchone()
        if not d:
            raise HTTPException(404, f"Không có phiếu #{doc_id}")
        mv = [dict(r) for r in c.execute(
            "SELECT m.item AS code, i.name, i.uom, m.qty FROM moves m "
            "JOIN items i ON i.code=m.item WHERE m.doc_id=? ORDER BY m.id", (doc_id,))]
        return {**dict(d), "dong": mv}
    finally:
        c.close()


# ------------------------------------------------- sửa danh mục / định mức

def tu_chua(c, ma):
    """ma có nằm trong hậu duệ của chính nó không (qua >= 1 cấp)? -> định mức lặp vòng."""
    return c.execute(f"""
        WITH RECURSIVE d(code, cap) AS (
          SELECT child, 1 FROM bom WHERE parent = ?
          UNION ALL
          SELECT b.child, d.cap + 1 FROM d JOIN bom b ON b.parent = d.code WHERE d.cap < {MAX_CAP}
        ) SELECT 1 FROM d WHERE code = ? LIMIT 1""", (ma, ma)).fetchone() is not None


@app.post("/items")
def add_item(r: Item):
    if r.kind not in ("vattu", "ma"):
        raise HTTPException(400, "kind phải là 'vattu' hoặc 'ma'")
    c = db()
    try:
        c.execute("""INSERT INTO items(code,name,uom,kind,category) VALUES(?,?,?,?,?)
                     ON CONFLICT(code) DO UPDATE SET name=excluded.name, uom=excluded.uom,
                     kind=excluded.kind, category=CASE WHEN excluded.kind='ma'
                     THEN COALESCE(excluded.category,items.category) END""",
                  (r.code.strip(), r.name.strip(), r.uom.strip(), r.kind,
                   r.category if r.kind == "ma" else None))
        return {"ok": True}
    finally:
        c.close()


class SuaItem(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    uom: Optional[str] = Field(None, min_length=1, max_length=30)
    min_ton: Optional[float] = Field(None, ge=0)
    gia: Optional[float] = Field(None, ge=0)
    vi_tri: Optional[str] = Field(None, max_length=60)


@app.put("/items/{code}")
def sua_item(code: str, r: SuaItem):
    """Sửa tên/ĐVT/tồn tối thiểu/đơn giá/vị trí. Trường không gửi thì giữ nguyên; gửi null để xoá số."""
    f = r.model_dump(exclude_unset=True)
    if f.get("name") is None:
        f.pop("name", None)
    if f.get("uom") is None:
        f.pop("uom", None)
    with closing(db()) as c:
        if f:
            n = c.execute(f"UPDATE items SET {', '.join(k + '=?' for k in f)} WHERE code=?",
                          (*f.values(), code)).rowcount
        else:
            n = c.execute("SELECT 1 FROM items WHERE code=?", (code,)).fetchone()
        if not n:
            raise HTTPException(404, f"Không có mã '{code}'")
    return {"ok": True}


@app.get("/tong-quan")
def tong_quan(ngay: int = 14):
    """Số liệu cho trang tổng quan: chỉ số, biểu đồ nhập/xuất theo ngày, hàng sắp hết, phiếu mới."""
    ngay = max(1, min(int(ngay), 90))
    with closing(db()) as c:
        k = dict(c.execute("""
            SELECT COUNT(*) AS so_ma,
                   COALESCE(SUM(i.kind='vattu'), 0) AS so_vattu,
                   COALESCE(SUM(i.kind='ma'), 0) AS so_tp,
                   COALESCE(ROUND(SUM(MAX(COALESCE(t.ton,0),0) * COALESCE(i.gia,0)), 0), 0) AS gia_tri,
                   COALESCE(SUM(i.kind='vattu' AND COALESCE(t.ton,0) <= 0), 0) AS het,
                   COALESCE(SUM(i.min_ton > 0 AND COALESCE(t.ton,0) > 0 AND COALESCE(t.ton,0) < i.min_ton), 0) AS sap_het
              FROM items i LEFT JOIN ton t ON t.item=i.code WHERE i.active=1""").fetchone())
        k.update(c.execute("""SELECT (SELECT COUNT(DISTINCT parent) FROM bom) AS so_dinh_muc,
                (SELECT COUNT(*) FROM docs WHERE nhan='Nhập kho') AS so_nhap,
                (SELECT COUNT(*) FROM docs WHERE nhan IN ('Xuất kho','Chế mã','Chế hàng','Chế đổi')) AS so_xuat,
                (SELECT COUNT(*) FROM chuyen) AS so_chuyen,
                (SELECT COUNT(*) FROM chuyen WHERE trang_thai IN ('Chờ giao','Đang giao')) AS chuyen_mo,
                (SELECT COUNT(*) FROM docs d WHERE d.huy_boi IS NULL AND d.nhan IN ('Xuất kho','Chế mã','Chế hàng')
                   AND COALESCE(d.delivery,'') <> 'Đã giao'
                   AND NOT EXISTS(SELECT 1 FROM chuyen_phieu p WHERE p.doc_id=d.id)) AS cho_xep""").fetchone())
        k["phieu_hom_nay"] = c.execute(
            "SELECT COUNT(*) FROM docs WHERE date(ts)=date('now','localtime')").fetchone()[0]
        # đếm phiếu theo ngày (cộng số lượng khác ĐVT thì vô nghĩa); bỏ cặp phiếu đã hoàn
        theo_ngay = {r["d"]: dict(r) for r in c.execute("""
            SELECT date(ts) AS d, SUM(type='nhap') AS nhap, SUM(type='che') AS xuat
              FROM docs WHERE type IN ('nhap','che') AND huy_boi IS NULL
               AND date(ts) > date('now','localtime', ?)
             GROUP BY date(ts)""", (f"-{ngay} day",))}
        ds = [r[0] for r in c.execute(
            "WITH RECURSIVE n(i) AS (SELECT ? UNION ALL SELECT i-1 FROM n WHERE i>0) "
            "SELECT date('now','localtime', '-' || i || ' day') FROM n", (ngay - 1,))]
        bieu_do = [theo_ngay.get(d, {"d": d, "nhap": 0, "xuat": 0}) for d in ds]
        canh_bao = [dict(r) for r in c.execute("""
            SELECT i.code, i.name, i.uom, i.vi_tri, i.min_ton, COALESCE(t.ton,0) AS ton
              FROM items i LEFT JOIN ton t ON t.item=i.code
             WHERE i.active=1 AND (COALESCE(t.ton,0) < i.min_ton
                   OR (i.kind='vattu' AND COALESCE(t.ton,0) <= 0 AND EXISTS(SELECT 1 FROM bom WHERE child=i.code)))
             ORDER BY COALESCE(t.ton,0) / MAX(COALESCE(i.min_ton,1), 1e-9), i.code LIMIT 50""")]
        moi = [dict(r) for r in c.execute("""
            SELECT d.id, d.ts, d.nhan, d.item, d.qty, d.khach, d.huy_boi, i.name AS item_name
              FROM docs d LEFT JOIN items i ON i.code=d.item ORDER BY d.id DESC LIMIT 8""")]
    return {"chi_so": k, "bieu_do": bieu_do, "canh_bao": canh_bao, "moi": moi}


@app.get("/the-kho/{code}")
def the_kho(code: str, limit: int = 200):
    """Thẻ kho: từng lần phát sinh của một mã, kèm tồn sau mỗi lần (mới nhất trước)."""
    with closing(db()) as c:
        it = c.execute("SELECT code, name, uom FROM items WHERE code=?", (code,)).fetchone()
        if not it:
            raise HTTPException(404, f"Không có mã '{code}'")
        rows = [dict(r) for r in c.execute("""
            SELECT d.id AS doc_id, d.ts, d.nhan, d.khach, d.don_hang, d.note, d.huy_boi,
                   SUM(m.qty) AS qty,
                   SUM(SUM(m.qty)) OVER (ORDER BY d.id) AS ton_sau
              FROM moves m JOIN docs d ON d.id=m.doc_id
             WHERE m.item=? GROUP BY d.id ORDER BY d.id DESC LIMIT ?""", (code, limit))]
    return {**dict(it), "dong": rows}


@app.post("/bom")
def add_bom(r: BomLine):
    c = db()
    try:
        for x in (r.parent, r.child):
            if not c.execute("SELECT 1 FROM items WHERE code=?", (x,)).fetchone():
                raise HTTPException(404, f"Không có mã '{x}'")
        c.execute("BEGIN IMMEDIATE")
        try:
            c.execute("INSERT INTO bom(parent,child,qty) VALUES(?,?,?) "
                      "ON CONFLICT DO UPDATE SET qty=excluded.qty",      # giữ rowid = giữ chỗ trong bảng
                      (r.parent, r.child, r.qty))
            if tu_chua(c, r.parent):
                raise HTTPException(400, f"Định mức lặp vòng: '{r.child}' đã chứa '{r.parent}'")
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        return {"ok": True}
    finally:
        c.close()


@app.delete("/bom")
def del_bom(parent: str, child: str):
    c = db()
    try:
        c.execute("DELETE FROM bom WHERE parent=? AND child=?", (parent, child))
        return {"ok": True}
    finally:
        c.close()


# --------------------------------------------------- nạp định mức hàng loạt

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@app.get("/excel")
def excel_tai():
    """Xuất danh mục + định mức hiện có. File này cũng chính là file mẫu để điền."""
    c = db()
    try:
        return Response(excel_io.build(c), media_type=XLSX, headers={
            "Content-Disposition": 'attachment; filename="dinh-muc-kho.xlsx"'})
    finally:
        c.close()


def xep_theo_file(cu, codes):
    """Xếp danh sách mã `cu` theo thứ tự dòng trong file. Mã đã có chỉ đổi chỗ cho nhau,
    mã mới chen ngay sau dòng đứng trước nó, nên nạp file vài dòng không xáo cả kho."""
    co = set(cu)
    quen = [x for x in codes if x in co]
    cum = {x: [x] for x in quen}                    # mã cũ -> [mã cũ, các mã mới đứng ngay sau nó]
    dau, sau = [], None
    for x in codes:
        if x in co:
            sau = cum[x]
        else:
            (dau if sau is None else sau).append(x)
    if not quen:
        return cu + dau
    cum[quen[0]][:0] = dau                          # mã mới nằm trên mọi mã cũ trong file
    it = iter(quen)
    return [y for x in cu for y in (cum[next(it)] if x in cum else [x])]


def nap(c, vat_tu, dinh_muc):
    """Áp dụng nội dung file vào DB. Gọi trong transaction; trả bảng thay đổi."""
    cu = {r["code"]: dict(r) for r in c.execute(f"SELECT code,name,uom,kind FROM items i ORDER BY {excel_io.XEP}")}
    thu_tu = list(cu)
    ma_set = {d["parent"] for d in dinh_muc}
    them_item, sua_item, loi = [], [], []

    def upsert(code, name, uom, kind):
        o = cu.get(code)
        if o is None:
            c.execute("INSERT INTO items(code,name,uom,kind) VALUES(?,?,?,?)",
                      (code, name or code, uom or "cái", kind))
            cu[code] = {"code": code, "name": name or code, "uom": uom or "cái", "kind": kind}
            them_item.append({"code": code, "name": name or code, "kind": kind})
            return
        moi = {"name": name or o["name"], "uom": uom or o["uom"],
               "kind": "ma" if "ma" in (kind, o["kind"]) else o["kind"]}
        if moi != {k: o[k] for k in moi}:
            c.execute("UPDATE items SET name=?,uom=?,kind=? WHERE code=?",
                      (moi["name"], moi["uom"], moi["kind"], code))
            sua_item.append({"code": code, "tu": o, "thanh": moi})
            cu[code] = {"code": code, **moi}

    for v in vat_tu:
        upsert(v["code"], v["name"], v["uom"], "ma" if v["code"] in ma_set else "vattu")
    for d in dinh_muc:
        upsert(d["parent"], d["pname"], None, "ma")
    for d in dinh_muc:
        upsert(d["child"], d["cname"], None, "ma" if d["child"] in ma_set else "vattu")

    # thứ tự hiển thị: sheet vật tư quyết định, sheet định mức chỉ xếp những mã còn lại
    moi = xep_theo_file(thu_tu, [v["code"] for v in vat_tu])
    for cot in ("parent", "child"):
        co = set(moi) if cot == "child" else {v["code"] for v in vat_tu}
        moi = xep_theo_file(moi, [m for m in dict.fromkeys(d[cot] for d in dinh_muc) if m not in co])
    c.executemany("UPDATE items SET stt=? WHERE code=?", [(i, m) for i, m in enumerate(moi, 1)])
    la_cu = set(thu_tu)
    xep_lai = thu_tu != [m for m in moi if m in la_cu]

    # định mức: thay nguyên cụm của từng mã có trong file, không trộn lẫn
    truoc = {}
    if ma_set:
        ph = ",".join("?" * len(ma_set))
        truoc = {(r["parent"], r["child"]): r["qty"] for r in
                 c.execute(f"SELECT parent,child,qty FROM bom WHERE parent IN ({ph}) ORDER BY rowid", list(ma_set))}
        c.execute(f"DELETE FROM bom WHERE parent IN ({ph})", list(ma_set))
        c.executemany("INSERT INTO bom(parent,child,qty) VALUES(?,?,?)",
                      [(d["parent"], d["child"], d["qty"]) for d in dinh_muc])

    sau = {(d["parent"], d["child"]): d["qty"] for d in dinh_muc}
    bom_them = [{"parent": p, "child": ch, "qty": q} for (p, ch), q in sau.items() if (p, ch) not in truoc]
    bom_sua = [{"parent": p, "child": ch, "tu": truoc[(p, ch)], "thanh": q}
               for (p, ch), q in sau.items() if (p, ch) in truoc and abs(truoc[(p, ch)] - q) > EPS]
    ma = lambda k: k[0]                             # sorted giữ nguyên thứ tự dòng trong từng mã
    xep_lai = xep_lai or sorted((k for k in truoc if k in sau), key=ma) != sorted((k for k in sau if k in truoc), key=ma)
    bom_xoa = [{"parent": p, "child": ch, "qty": q} for (p, ch), q in truoc.items() if (p, ch) not in sau]

    for ma in sorted(ma_set):
        if tu_chua(c, ma):
            loi.append(f"Định mức lặp vòng ở mã '{ma}'")

    # tồn kho: chỉnh về đúng số trong file, ghi 1 phiếu điều chỉnh
    ton_sua = []
    for v in vat_tu:
        if v["ton"] is None:
            continue
        r = c.execute("SELECT COALESCE(ton,0) t FROM ton WHERE item=?", (v["code"],)).fetchone()
        hien = r["t"] if r else 0
        if abs(hien - v["ton"]) > EPS:
            ton_sua.append({"code": v["code"], "tu": hien, "thanh": v["ton"]})
    if ton_sua:
        did = c.execute("INSERT INTO docs(type,note,nhan) "
                        "VALUES('dieuchinh','Nạp từ file Excel','Nạp Excel')").lastrowid
        c.executemany("INSERT INTO moves(doc_id,item,qty) VALUES(?,?,?)",
                      [(did, t["code"], t["thanh"] - t["tu"]) for t in ton_sua])

    return {"loi": loi, "them_item": them_item, "sua_item": sua_item,
            "bom_them": bom_them, "bom_sua": bom_sua, "bom_xoa": bom_xoa, "ton_sua": ton_sua,
            "xep_lai": xep_lai}


@app.post("/excel")
async def excel_nap(file: UploadFile = File(...), ap_dung: bool = False,
                    mode: Literal["standard", "layout", "materials"] = "standard",
                    sheet: Optional[str] = None, header: Optional[int] = None,
                    code: Optional[int] = None, name: Optional[int] = None,
                    uom: Optional[int] = None, ton: Optional[int] = None,
                    end: Optional[int] = None, skip_invalid: bool = False):
    """ap_dung=false -> chỉ xem trước. Xem trước chạy ĐÚNG code áp dụng rồi ROLLBACK,
    nên những gì xem được chính là những gì sẽ xảy ra."""
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(413, "File quá lớn (>20MB)")
    skipped = []
    if mode == "standard":
        vat_tu, dinh_muc, loi = excel_io.parse(data)
    else:
        try:
            if mode == "layout":
                return excel_io.material_layout(data, sheet, header)
            vat_tu, dinh_muc, loi = excel_io.parse_materials(
                data, sheet, header, code, name, uom, ton, end, skipped if skip_invalid else None)
        except ValueError as exc:
            return {"ok": False, "loi": [str(exc)]}
        except Exception:
            return {"ok": False, "loi": ["Không đọc được bảng vật tư. Hãy kiểm tra file .xlsx."]}
    if loi:
        return {"ok": False, "loi": loi}
    if skipped and not vat_tu:
        return {"ok": False, "loi": ["Không có dòng hợp lệ để nạp. Kiểm tra lại cột mã vật tư."],
                "skipped": skipped}
    if not vat_tu and not dinh_muc:
        return {"ok": False, "loi": ["Không có dòng vật tư hoặc định mức để nhập."]}
    c = db()
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            kq = nap(c, vat_tu, dinh_muc)
            if mode == "materials":
                kq["material_count"] = len(vat_tu)
                kq["skipped"] = skipped
            if kq["loi"] or not ap_dung:
                c.execute("ROLLBACK")
                return {"ok": not kq["loi"], "da_ap_dung": False, **kq}
            c.execute("COMMIT")
            return {"ok": True, "da_ap_dung": True, **kq}
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()


def _xlsx(data: bytes, ten: str):
    return Response(data, media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{ten}"'})


@app.get("/bao-cao/excel")
def bao_cao_excel():
    c = db()
    try:
        return _xlsx(excel_io.bao_cao(c), "bao-cao-kho.xlsx")
    finally:
        c.close()


@app.post("/ke-hoach/excel")
def mua_hang_excel(lines: List[Line]):
    """Đề nghị mua cho một kế hoạch chế mã: phần tồn kho không gánh nổi."""
    c = db()
    try:
        for l in lines:
            check_ma(c, l.ma)
        need = explode(c, [(l.ma, l.sl) for l in lines])
        return _xlsx(excel_io.mua_hang([l.model_dump() for l in lines], need),
                     "de-nghi-mua.xlsx")
    finally:
        c.close()


# ----------------------------------------------------------------- kiểm kê

@app.get("/kiem-ke/excel")
def kiem_ke_tai():
    c = db()
    try:
        return _xlsx(excel_io.build_kiem_ke(c), "phieu-kiem-ke.xlsx")
    finally:
        c.close()


@app.post("/kiem-ke")
async def kiem_ke_nap(file: UploadFile = File(...), ap_dung: bool = False,
                      nguoi: Optional[str] = None):
    """Chốt kiểm kê: đưa tồn về đúng số đếm, ghi 1 phiếu điều chỉnh.
    Xem trước chạy đúng code áp dụng rồi ROLLBACK."""
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(413, "File quá lớn (>20MB)")
    dem, loi = excel_io.parse_kiem_ke(data)
    if loi:
        return {"ok": False, "loi": loi}
    c = db()
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            lech = []
            for d in dem:
                r = c.execute("SELECT i.name, i.uom, COALESCE(t.ton,0) ton FROM items i "
                              "LEFT JOIN ton t ON t.item=i.code WHERE i.code=?",
                              (d["code"],)).fetchone()
                if not r:
                    loi.append(f"KiemKe dòng {d['dong']}: không có vật tư '{d['code']}'")
                    continue
                if abs(r["ton"] - d["dem"]) > EPS:
                    lech.append({"code": d["code"], "name": r["name"], "uom": r["uom"],
                                 "so_sach": r["ton"], "dem": d["dem"],
                                 "chenh": round(d["dem"] - r["ton"], 6)})
            if loi:
                c.execute("ROLLBACK")
                return {"ok": False, "loi": loi}
            did = None
            if lech:
                did = c.execute("INSERT INTO docs(type,nguoi,note,nhan) VALUES"
                                "('dieuchinh',?,?,'Kiểm kê')",
                                (nguoi_lap(nguoi), f"Kiểm kê {len(lech)} vật tư lệch")).lastrowid
                c.executemany("INSERT INTO moves(doc_id,item,qty) VALUES(?,?,?)",
                              [(did, x["code"], x["chenh"]) for x in lech])
            if not ap_dung:
                c.execute("ROLLBACK")
                return {"ok": True, "da_ap_dung": False, "loi": [], "da_dem": len(dem), "lech": lech}
            c.execute("COMMIT")
            return {"ok": True, "da_ap_dung": True, "loi": [], "da_dem": len(dem),
                    "lech": lech, "doc_id": did}
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()



# ------------------------------------------- phiếu chế hàng nạp từ file Excel kho gửi

def _ten(s):
    return " ".join(s.lower().split())


def ghi_che_hang(c, phieu, ten=None, khach=None, don_hang=None, nguoi=None, note=None):
    """Ghi 1 phiếu 'Chế hàng' trong transaction đang mở của c:
    trừ hàng xuất chế, cộng hàng nhập lại; hàng cần xuất là thành phẩm giao đi.
    Dòng khớp mã kho theo SKU, không có SKU thì theo tên; chưa có thì tạo mã mới."""
    co = {r["code"]: dict(r) for r in c.execute(
        "SELECT i.code, i.name, i.uom, COALESCE(t.ton,0) ton FROM items i LEFT JOIN ton t ON t.item=i.code")}
    theo_ten = {_ten(r["name"]): k for k, r in co.items()}
    moi = {}
    for khuc in ("xuat", "ra", "nhap"):
        for x in phieu[khuc]:
            code = x["sku"] if x["sku"] in co else theo_ten.get(_ten(x["name"])) or x["sku"]
            if not code:                    # không SKU, tên lạ: mã tạm theo tên
                code = "MOI-" + hashlib.md5(_ten(x["name"]).encode()).hexdigest()[:6].upper()
            x["code"] = code
            if code not in co:
                co[code] = moi[code] = {"code": code, "name": x["name"], "uom": x["uom"], "ton": 0}
                theo_ten[_ten(x["name"])] = code
    doi = {}
    for khuc, dau in (("xuat", -1), ("nhap", 1)):
        for x in phieu[khuc]:
            doi[x["code"]] = doi.get(x["code"], 0) + dau * x["sl"]
    dong = {k: [{**x, "ton": co[x["code"]]["ton"], "moi": x["code"] in moi} for x in v]
            for k, v in phieu.items()}
    thieu = [{**co[k], "can_dung": -q} for k, q in doi.items() if co[k]["ton"] + q < -EPS]
    if thieu:
        return {"dong": dong, "moi": list(moi.values()), "thieu": thieu}
    c.executemany("INSERT INTO items(code,name,uom,kind) VALUES(?,?,?,'vattu')",
                  [(m["code"], m["name"], m["uom"]) for m in moi.values()])
    ra = phieu["ra"]
    ghi = " · ".join(filter(None, [f"Theo file {ten}" if ten else None,
                                    "Giao " + ", ".join(f"{x['sl']:g} {x['code']}" for x in ra) if len(ra) > 1 else None,
                                    note]))
    did = c.execute("INSERT INTO docs(type,item,qty,khach,don_hang,nguoi,note,nhan) "
                    "VALUES('che',?,?,?,?,?,?,'Chế hàng')",
                    (ra[0]["code"] if ra else None, ra[0]["sl"] if ra else None,
                     khach, don_hang, nguoi_lap(nguoi), ghi or None)).lastrowid
    c.executemany("INSERT INTO moves(doc_id,item,qty) VALUES(?,?,?)",
                  [(did, k, q) for k, q in doi.items() if abs(q) > EPS])
    return {"dong": dong, "moi": list(moi.values()), "thieu": [], "doc_id": did}


@app.post("/che-hang/excel")
async def che_hang_excel(file: UploadFile = File(...), ap_dung: bool = False,
                         khach: Optional[str] = None, don_hang: Optional[str] = None,
                         nguoi: Optional[str] = None, note: Optional[str] = None,
                         sheet: Optional[str] = None):
    """Nạp file phiếu chế hàng. Xem trước chạy đúng code ghi rồi ROLLBACK."""
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(413, "File quá lớn (>20MB)")
    phieu, loi, sheets = excel_io.parse_che_hang(data, sheet)
    if loi or not sheets:                            # không sheet nào đúng mẫu: để người dùng tự chọn cột
        return {"ok": False, "loi": loi, "sheets": sheets}
    return {"sheets": sheets, **chay_che_hang(ap_dung, phieu, file.filename, khach, don_hang, nguoi, note)}


@app.post("/che-hang/bang")
async def che_hang_bang(file: UploadFile = File(...), sheet: Optional[str] = None):
    """File Excel bất kỳ -> bảng thô kèm cột đoán sẵn. Không ghi gì."""
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(413, "File quá lớn (>20MB)")
    try:
        return excel_io.bang_tho(data, sheet)
    except Exception as e:
        raise HTTPException(400, f"Không đọc được file Excel: {e}")


class DongCheHang(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    sku: Optional[str] = Field(None, max_length=100)
    uom: Optional[str] = Field(None, max_length=30)
    sl: float = Field(gt=0, allow_inf_nan=False)


class PhieuCheHang(BaseModel):
    xuat: List[DongCheHang] = Field(default_factory=list, max_length=excel_io.MAX_DONG * 2)
    ra: List[DongCheHang] = Field(default_factory=list, max_length=excel_io.MAX_DONG * 2)
    nhap: List[DongCheHang] = Field(default_factory=list, max_length=excel_io.MAX_DONG * 2)
    ten: Optional[str] = Field(None, max_length=300)
    khach: Optional[str] = Field(None, max_length=200)
    don_hang: Optional[str] = Field(None, max_length=100)


@app.post("/che-hang")
def che_hang(r: PhieuCheHang, ap_dung: bool = False):
    """Ghi phiếu chế hàng từ các dòng người dùng đã chọn trong file bất kỳ."""
    phieu = {k: [{"name": " ".join(x.name.split()) or x.name, "sku": (x.sku or "").strip() or None,
                  "uom": (x.uom or "").strip() or "cái", "sl": x.sl} for x in getattr(r, k)] for k in ("xuat", "ra", "nhap")}
    if not phieu["xuat"] and not phieu["nhap"]:
        raise HTTPException(400, "Phiếu chưa có dòng nào trừ kho hoặc nhập lại")
    return chay_che_hang(ap_dung, phieu, r.ten, r.khach, r.don_hang)


def chay_che_hang(ap_dung, *phieu):
    with closing(db()) as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            kq = ghi_che_hang(c, *phieu)
            if kq["thieu"] or not ap_dung:
                c.execute("ROLLBACK")
                return {"ok": not kq["thieu"], "da_ap_dung": False, "loi": [], **kq}
            c.execute("COMMIT")
            return {"ok": True, "da_ap_dung": True, "loi": [], **kq}
        except Exception:
            c.execute("ROLLBACK")
            raise


init()


# ------------------------------------------------- vận chuyển: gom phiếu xuất theo đơn thành chuyến

GIAO = ("Xuất kho", "Chế mã", "Chế hàng")          # loại phiếu có hàng đi giao cho khách
BUOC = ["Chưa xếp chuyến", "Chờ giao", "Đang giao", "Đã giao"]


class Chuyen(BaseModel):
    doc_ids: List[int] = Field(min_length=1, max_length=500)
    ngay: Optional[str] = Field(None, max_length=20)
    xe: Optional[str] = Field(None, max_length=40)
    tai_xe: Optional[str] = Field(None, max_length=80)
    sdt: Optional[str] = Field(None, max_length=30)
    tuyen: Optional[str] = Field(None, max_length=300)
    note: Optional[str] = Field(None, max_length=500)


def phieu_giao(c, where="1=1", params=()):
    return [dict(r) for r in c.execute(f"""
        SELECT d.id, d.ts, d.nhan, d.item, i.name, i.uom, d.qty, d.khach, d.don_hang, d.note,
               COALESCE(d.delivery,'Chưa cập nhật') AS delivery, p.chuyen_id, ch.trang_thai AS tt_chuyen
          FROM docs d JOIN items i ON i.code=d.item
          LEFT JOIN chuyen_phieu p ON p.doc_id=d.id LEFT JOIN chuyen ch ON ch.id=p.chuyen_id
         WHERE d.huy_boi IS NULL AND d.nhan IN {GIAO} AND {where}
         ORDER BY d.id DESC""", params)]


def gom_don(rows):
    """Gom phiếu theo (mã đơn, khách). Trạng thái đơn = bước chậm nhất trong các phiếu."""
    don = {}
    for r in rows:
        k = ((r["don_hang"] or "").strip(), (r["khach"] or "").strip())
        d = don.setdefault(k, {"don_hang": k[0], "khach": k[1], "phieu": [], "mat_hang": {}})
        d["phieu"].append(r)
        m = d["mat_hang"].setdefault(r["item"], {"code": r["item"], "name": r["name"], "uom": r["uom"], "qty": 0})
        m["qty"] += r["qty"]
    out = []
    for d in don.values():
        buoc = [r["tt_chuyen"] if r["chuyen_id"] else
                (r["delivery"] if r["delivery"] in BUOC[2:] else BUOC[0]) for r in d["phieu"]]
        d["trang_thai"] = min(buoc, key=BUOC.index)
        d["mat_hang"] = list(d["mat_hang"].values())
        d["ts"] = max(r["ts"] for r in d["phieu"])
        out.append(d)
    return sorted(out, key=lambda d: d["ts"], reverse=True)


@app.get("/don-hang")
def don_hang():
    """Tổng hợp hàng đi giao theo đơn hàng, kèm trạng thái vận chuyển."""
    with closing(db()) as c:
        return gom_don(phieu_giao(c))


@app.get("/cho-giao")
def cho_giao():
    """Phiếu xuất chưa xếp chuyến và chưa giao xong, gom theo đơn."""
    with closing(db()) as c:
        return gom_don(phieu_giao(c, "p.chuyen_id IS NULL AND COALESCE(d.delivery,'') <> 'Đã giao'"))


@app.post("/chuyen")
def tao_chuyen(r: Chuyen):
    ids = sorted(set(r.doc_ids))
    with closing(db()) as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            ok = {x["id"]: x for x in phieu_giao(c, f"d.id IN ({','.join('?' * len(ids))})", ids)}
            sai = [i for i in ids if i not in ok]
            if sai:
                raise HTTPException(400, f"Phiếu không xếp chuyến được (không phải phiếu xuất hoặc đã hoàn): "
                                         + ", ".join(f"#{i}" for i in sai))
            da = [i for i in ids if ok[i]["chuyen_id"]]
            if da:
                raise HTTPException(409, "Phiếu đã có chuyến: " + ", ".join(
                    f"#{i} (chuyến #{ok[i]['chuyen_id']})" for i in da))
            cid = c.execute("INSERT INTO chuyen(ngay,xe,tai_xe,sdt,tuyen,note,nguoi) VALUES(?,?,?,?,?,?,?)",
                            (r.ngay, r.xe, r.tai_xe, r.sdt, r.tuyen, r.note, nguoi_lap(None))).lastrowid
            c.executemany("INSERT INTO chuyen_phieu(chuyen_id,doc_id) VALUES(?,?)", [(cid, i) for i in ids])
            c.executemany("UPDATE docs SET delivery='Chờ giao' WHERE id=?", [(i,) for i in ids])
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise
    return {"id": cid, "so_phieu": len(ids)}


@app.get("/chuyen")
def ds_chuyen():
    with closing(db()) as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM chuyen ORDER BY id DESC")]
        for r in rows:
            r["don"] = gom_don(phieu_giao(c, "p.chuyen_id=?", (r["id"],)))
            r["so_phieu"] = sum(len(d["phieu"]) for d in r["don"])
        return rows


@app.get("/chuyen/{cid}")
def chuyen(cid: int):
    with closing(db()) as c:
        r = c.execute("SELECT * FROM chuyen WHERE id=?", (cid,)).fetchone()
        if not r:
            raise HTTPException(404, f"Không có chuyến #{cid}")
        return {**dict(r), "don": gom_don(phieu_giao(c, "p.chuyen_id=?", (cid,)))}


@app.put("/chuyen/{cid}/trang-thai")
def trang_thai_chuyen(cid: int, status: Literal["Chờ giao", "Đang giao", "Đã giao", "Đã hủy"]):
    """Đổi trạng thái chuyến, các phiếu trong chuyến đổi theo. Hủy chuyến thì trả phiếu về hàng chờ."""
    with closing(db()) as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            r = c.execute("SELECT trang_thai FROM chuyen WHERE id=?", (cid,)).fetchone()
            if not r:
                raise HTTPException(404, f"Không có chuyến #{cid}")
            if r["trang_thai"] == "Đã hủy":
                raise HTTPException(409, "Chuyến đã hủy")
            if status == "Đã hủy" and r["trang_thai"] == "Đã giao":
                raise HTTPException(409, "Chuyến đã giao xong, không hủy được")
            c.execute("UPDATE chuyen SET trang_thai=? WHERE id=?", (status, cid))
            moi = "Chưa cập nhật" if status == "Đã hủy" else status
            c.execute("UPDATE docs SET delivery=? WHERE id IN (SELECT doc_id FROM chuyen_phieu WHERE chuyen_id=?)",
                      (moi, cid))
            if status == "Đã hủy":
                c.execute("DELETE FROM chuyen_phieu WHERE chuyen_id=?", (cid,))
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise
    return {"ok": True}


@app.put("/phieu/{doc_id}/delivery")
def delivery(doc_id: int, status: Literal["Chưa cập nhật", "Chờ giao", "Đang giao", "Đã giao"]):
    with closing(db()) as c:
        if not c.execute("""UPDATE docs SET delivery=? WHERE id=? AND huy_boi IS NULL
                            AND nhan IN ('Nhập kho','Xuất kho')""", (status, doc_id)).rowcount:
            raise HTTPException(409, "Phiếu không hợp lệ hoặc đã hoàn")
    return {"ok": True}


# ---------------------------------------------------------------- đơn hàng
# Đơn bán / đơn mua khai số lượng đặt; phiếu nhập xuất ghi cùng mã đơn được tính vào tiến độ.
NHAN_DON = {"ban": ("Xuất kho", "Chế mã", "Chế hàng"), "mua": ("Nhập kho",)}


class DongDon(BaseModel):
    ma: str
    sl: float = Field(gt=0)


class Don(BaseModel):
    ma: str = Field(min_length=1, max_length=100)
    loai: Literal["ban", "mua"] = "ban"
    doi_tac: Optional[str] = Field(None, max_length=200)
    ngay: Optional[str] = Field(None, max_length=20)
    han: Optional[str] = Field(None, max_length=20)
    note: Optional[str] = Field(None, max_length=500)
    dong: List[DongDon] = Field(min_length=1, max_length=200)


def chi_tiet_don(c, d):
    d = dict(d)
    nh = NHAN_DON[d["loai"]]
    d["dong"] = [dict(r) for r in c.execute(f"""
        SELECT dd.item AS code, i.name, i.uom, dd.sl, COALESCE(t.ton, 0) AS ton,
               COALESCE((SELECT SUM(x.qty) FROM docs x WHERE x.don_hang=? AND x.item=dd.item
                          AND x.huy_boi IS NULL AND x.nhan IN ({",".join("?" * len(nh))})), 0) AS da
          FROM don_dong dd JOIN items i ON i.code=dd.item LEFT JOIN ton t ON t.item=dd.item
         WHERE dd.don_id=? ORDER BY dd.rowid""", (d["ma"], *nh, d["id"]))]
    for x in d["dong"]:
        x["con"] = max(0, round(x["sl"] - x["da"], 6))
    tong = sum(x["sl"] for x in d["dong"])
    d["tien_do"] = round(sum(min(x["da"], x["sl"]) for x in d["dong"]) / tong * 100, 1) if tong else 0
    d["trang_thai"] = ("Đã hủy" if d["huy"] else "Hoàn thành" if all(x["con"] <= EPS for x in d["dong"])
                       else "Đang thực hiện" if any(x["da"] > EPS for x in d["dong"]) else "Chưa thực hiện")
    d["tre_han"] = bool(d["han"] and d["han"] < str(date.today())
                        and d["trang_thai"] in ("Chưa thực hiện", "Đang thực hiện"))
    d["so_phieu"] = c.execute("SELECT COUNT(*) FROM docs WHERE don_hang=? AND huy_boi IS NULL AND type<>'huy'",
                              (d["ma"],)).fetchone()[0]
    giao = gom_don(phieu_giao(c, "d.don_hang=?", (d["ma"],))) if d["loai"] == "ban" else []
    d["giao"] = min((g["trang_thai"] for g in giao), key=BUOC.index) if giao else None
    return d


@app.get("/don")
def ds_don():
    with closing(db()) as c:
        return [chi_tiet_don(c, d) for d in c.execute("SELECT * FROM don ORDER BY id DESC").fetchall()]


@app.post("/don")
def tao_don(r: Don):
    ma = r.ma.strip()
    gop = {}
    for x in r.dong:                                 # cùng mã khai 2 dòng thì cộng dồn
        gop[x.ma] = gop.get(x.ma, 0) + x.sl
    with closing(db()) as c:
        sai = [m for m in gop if not c.execute("SELECT 1 FROM items WHERE code=?", (m,)).fetchone()]
        if sai:
            raise HTTPException(404, "Không có mã: " + ", ".join(sai))
        c.execute("BEGIN IMMEDIATE")
        try:
            if c.execute("SELECT 1 FROM don WHERE ma=?", (ma,)).fetchone():
                raise HTTPException(409, f"Mã đơn '{ma}' đã có")
            did = c.execute("INSERT INTO don(ma,loai,doi_tac,ngay,han,note,nguoi) VALUES(?,?,?,?,?,?,?)",
                            (ma, r.loai, r.doi_tac, r.ngay, r.han, r.note, nguoi_lap(None))).lastrowid
            c.executemany("INSERT INTO don_dong(don_id,item,sl) VALUES(?,?,?)",
                          [(did, m, sl) for m, sl in gop.items()])
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise
    return {"id": did, "ma": ma}


@app.get("/don/{did}")
def don(did: int):
    with closing(db()) as c:
        d = c.execute("SELECT * FROM don WHERE id=?", (did,)).fetchone()
        if not d:
            raise HTTPException(404, f"Không có đơn #{did}")
        d = chi_tiet_don(c, d)
        d["phieu"] = [dict(r) for r in c.execute("""
            SELECT d.id, d.ts, d.nhan, d.item, i.name AS item_name, d.qty, d.nguoi, d.note, d.huy_boi, d.delivery
              FROM docs d LEFT JOIN items i ON i.code=d.item
             WHERE d.don_hang=? AND d.type<>'huy' ORDER BY d.id DESC""", (d["ma"],))]
        return d


@app.put("/don/{did}/huy")
def huy_don(did: int, huy: bool = True):
    """Hủy (hoặc mở lại) đơn. Phiếu đã ghi giữ nguyên; muốn trả hàng thì hoàn từng phiếu."""
    with closing(db()) as c:
        if not c.execute("UPDATE don SET huy=? WHERE id=?", (int(huy), did)).rowcount:
            raise HTTPException(404, f"Không có đơn #{did}")
    return {"ok": True}


# ---------------------------------------------------------------- chuyển kho
# Mỗi kho là một file SQLite; chuyển kho ATTACH file kho nhận để ghi 2 phiếu trong 1 transaction.
CHUYEN_KHO = ("Chuyển kho đi", "Chuyển kho đến")


class DieuChuyen(BaseModel):
    den: int
    item: str
    sl: float = Field(gt=0)
    note: Optional[str] = Field(None, max_length=500)


def chuyen_kho(den_file, ten_di, ten_den, item, sl, note=None, nguoi=None):
    """Xuất khỏi kho hiện tại và nhập vào kho den_file. Kho nhận chưa có mã thì tạo mã giống hệt."""
    with closing(db()) as c:
        c.execute("ATTACH DATABASE ? AS den", (den_file,))
        c.execute("BEGIN IMMEDIATE")
        try:
            it = c.execute("SELECT * FROM main.items WHERE code=?", (item,)).fetchone()
            if not it:
                raise HTTPException(404, f"Không có mã '{item}'")
            ton = c.execute("SELECT COALESCE(SUM(qty),0) FROM main.moves WHERE item=?", (item,)).fetchone()[0]
            if ton + EPS < sl:
                raise HTTPException(409, {"loi": "Không đủ hàng để chuyển", "thieu": [
                    {"code": item, "name": it["name"], "uom": it["uom"], "can_dung": sl, "ton": ton}]})
            co = c.execute("SELECT uom FROM den.items WHERE code=?", (item,)).fetchone()
            if co and co["uom"] != it["uom"]:
                raise HTTPException(409, f"Mã '{item}' ở kho nhận dùng ĐVT '{co['uom']}', khác '{it['uom']}'")
            if not co:
                c.execute("INSERT INTO den.items(code,name,uom,kind,category,gia,min_ton) VALUES(?,?,?,?,?,?,?)",
                          (it["code"], it["name"], it["uom"], it["kind"], it["category"], it["gia"], it["min_ton"]))
            ai = nguoi_lap(nguoi)
            di = c.execute("INSERT INTO main.docs(type,item,qty,khach,nguoi,note,nhan) "
                           "VALUES('dieuchinh',?,?,?,?,?,'Chuyển kho đi')", (item, sl, ten_den, ai, note)).lastrowid
            c.execute("INSERT INTO main.moves(doc_id,item,qty) VALUES(?,?,?)", (di, item, -sl))
            den = c.execute("INSERT INTO den.docs(type,item,qty,khach,nguoi,note,nhan,ck_phieu) "
                            "VALUES('nhap',?,?,?,?,?,'Chuyển kho đến',?)", (item, sl, ten_di, ai, note, di)).lastrowid
            c.execute("INSERT INTO den.moves(doc_id,item,qty) VALUES(?,?,?)", (den, item, sl))
            c.execute("UPDATE main.docs SET ck_phieu=? WHERE id=?", (den, di))
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise
        finally:
            c.execute("DETACH DATABASE den")
    return {"doc_id": di, "doc_den": den}


@app.get("/cac-kho")
def cac_kho(request: Request):
    """Các kho người dùng vào được (để chọn kho nhận), không lộ tên file."""
    return [{k: v for k, v in x.items() if k != "file"} for x in request.state.cac_kho()]


@app.post("/dieu-chuyen")
def dieu_chuyen(r: DieuChuyen, request: Request):
    ds = request.state.cac_kho()
    di = next(k for k in ds if k["hien_tai"])
    den = next((k for k in ds if k["id"] == r.den), None)
    if not den:
        raise HTTPException(404, "Không tìm thấy kho nhận")
    if den["hien_tai"]:
        raise HTTPException(400, "Kho nhận phải khác kho hiện tại")
    if den["role"] == "xem":
        raise HTTPException(403, f"Bạn chỉ có quyền xem kho '{den['name']}'")
    return chuyen_kho(den["file"], di["name"], den["name"], r.item, r.sl, r.note)


@app.get("/dieu-chuyen")
def ds_dieu_chuyen():
    with closing(db()) as c:
        return [dict(r) for r in c.execute(f"""
            SELECT d.id, d.ts, d.nhan, d.item, i.name, i.uom, d.qty, d.khach AS kho, d.nguoi, d.note, d.ck_phieu
              FROM docs d JOIN items i ON i.code=d.item WHERE d.nhan IN {CHUYEN_KHO} ORDER BY d.id DESC""")]


@app.get("/ton-cac-kho/{code}")
def ton_cac_kho(code: str, request: Request):
    """Tồn của một mã ở mọi kho người dùng vào được."""
    out = []
    for k in request.state.cac_kho():
        with closing(db(k["file"])) as c:
            r = c.execute("SELECT i.uom, COALESCE(t.ton,0) AS ton FROM items i LEFT JOIN ton t ON t.item=i.code "
                          "WHERE i.code=?", (code,)).fetchone()
        if r:
            out.append({"id": k["id"], "name": k["name"], "hien_tai": k["hien_tai"], **dict(r)})
    return out


@app.get("/nhu-cau")
def nhu_cau():
    """Nhu cầu vật tư (MRP rút gọn) cho các đơn bán đang mở:
    phần còn phải giao -> dùng thành phẩm có sẵn trước -> phần thiếu bóc định mức ra vật tư.
    So với tồn + hàng đang về (đơn mua chưa nhập đủ), đề xuất mua bù cả mức tồn tối thiểu."""
    # ponytail: thành phẩm có sẵn chia theo hạn giao sớm nhất trước, không giữ chỗ thật trong kho
    with closing(db()) as c:
        dons = [chi_tiet_don(c, d) for d in c.execute(
            "SELECT * FROM don WHERE huy=0 ORDER BY COALESCE(han, '9999'), ngay, id").fetchall()]
        ton = {r[0]: r[1] for r in c.execute("SELECT item, ton FROM ton")}
        con_tp = dict(ton)
        can, dang_ve, vi_don = {}, {}, {}
        for d in dons:
            for x in d["dong"]:
                if x["con"] <= EPS:
                    continue
                if d["loai"] == "mua":
                    dang_ve[x["code"]] = dang_ve.get(x["code"], 0) + x["con"]
                    continue
                lay = min(max(con_tp.get(x["code"], 0), 0), x["con"])
                con_tp[x["code"]] = con_tp.get(x["code"], 0) - lay
                for v in explode(c, [(x["code"], x["con"] - lay)]) if x["con"] - lay > EPS else []:
                    can[v["code"]] = can.get(v["code"], 0) + v["can_dung"]
                    vi_don.setdefault(v["code"], []).append(d["ma"])
                if lay > EPS:
                    can[x["code"]] = can.get(x["code"], 0) + lay
                    vi_don.setdefault(x["code"], []).append(d["ma"])
        out = []
        for r in c.execute("SELECT code, name, uom, kind, min_ton, gia FROM items i WHERE active=1 ORDER BY " + excel_io.XEP):
            k = r["code"]
            cn, t, ve, mn = can.get(k, 0), ton.get(k, 0), dang_ve.get(k, 0), r["min_ton"] or 0
            if cn <= EPS and not (mn and t + ve < mn):
                continue
            thieu = max(0, cn - t - ve)
            out.append({**dict(r), "can": round(cn, 6), "ton": t, "dang_ve": round(ve, 6),
                        "thieu": round(thieu, 6), "de_xuat": round(max(0, cn + mn - t - ve), 6),
                        "don": list(dict.fromkeys(vi_don.get(k, [])))})
        out.sort(key=lambda x: (x["thieu"] <= EPS, -x["de_xuat"]))
        return {"so_don": sum(d["loai"] == "ban" and d["trang_thai"] in ("Chưa thực hiện", "Đang thực hiện")
                              for d in dons), "dong": out}


import turso_sync
app = portal(app, DB, init, db, demo=TREN_VERCEL and not os.getenv("KHO_DB") and not turso_sync.BAT)
