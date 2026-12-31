"""Kiểm thử bằng assert, không framework.  Chạy:  python test_app.py"""
import asyncio
import io
import os
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8")
os.environ["KHO_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")

import app as A                                 # noqa: E402  (phải set KHO_DB trước)
import excel_io as X                            # noqa: E402
import seed as S                                # noqa: E402
from fastapi import HTTPException, UploadFile   # noqa: E402
from openpyxl import Workbook, load_workbook    # noqa: E402

MA_LA = "CUM-LORA-100A"         # mã chỉ gồm vật tư
MA_SAU = "CHE-MSB-ATS-01"       # mã chế -> tủ -> cụm -> vật tư (4 cấp)
MA_OK = "TU-DB-12"              # đủ tồn để chế
MA_THIEU = "CHE-BOM-PCCC-01"    # thiếu biến tần, tồn = 0
VT = "VT-DENBAO"


def fresh():
    A.init()
    c = A.db()
    c.execute("BEGIN IMMEDIATE")
    S.seed(c)
    c.execute("COMMIT")
    return c


def ton(c, item):
    r = c.execute("SELECT COALESCE(ton,0) t FROM ton WHERE item=?", (item,)).fetchone()
    return r["t"] if r else 0


def dic(rows):
    return {r["code"]: round(r["can_dung"], 6) for r in rows}


def no_tay(ma, sl=1):
    """Nổ định mức bằng Python thuần — bản đối chiếu độc lập với câu SQL."""
    con = [(ch, q) for p, ch, q in S.BOM if p == ma]
    if not con:
        return {ma: sl}
    out = {}
    for child, q in con:
        for k, v in no_tay(child, sl * q).items():
            out[k] = round(out.get(k, 0) + v, 6)
    return out


def fails(fn, code=None):
    try:
        fn()
    except HTTPException as e:
        assert code is None or e.status_code == code, f"mong {code}, nhận {e.status_code}: {e.detail}"
        return e
    raise AssertionError("đáng ra phải lỗi mà lại chạy được")


def up(data):
    return UploadFile(filename="x.xlsx", file=io.BytesIO(data))


c = fresh()

# 1. bóc mã một cấp: câu SQL phải khớp bản tính tay
assert dic(A.explode(c, [(MA_LA, 1)])) == no_tay(MA_LA), dic(A.explode(c, [(MA_LA, 1)]))
assert dic(A.explode(c, [(MA_LA, 7)])) == no_tay(MA_LA, 7)

# 2. bóc mã sâu 4 cấp, và không trả về cụm/tủ trung gian
sau = dic(A.explode(c, [(MA_SAU, 2)]))
assert sau == no_tay(MA_SAU, 2), sau
assert not [k for k in sau if not k.startswith("VT-")], "còn sót cụm/tủ trong kết quả"
# vật tư dùng ở nhiều nhánh phải được cộng dồn, không phải ghi 2 dòng
assert sau["VT-COSSE-16"] == no_tay(MA_SAU, 2)["VT-COSSE-16"] > 0

# 3. tổng hợp nhiều mã = cộng từng mã lại (đúng cột "Tổng" của file Excel đề bài)
ds = [("TU-MSB-1000", 1), ("TU-DB-12", 2), ("TU-ATS-250", 1)]
cong = {}
for ma, sl in ds:
    for k, v in no_tay(ma, sl).items():
        cong[k] = round(cong.get(k, 0) + v, 6)
assert dic(A.explode(c, ds)) == cong

# 4. mã chưa có định mức -> chặn, không trả về chính nó
fails(lambda: A.che(A.Che(ma=VT, sl=1)), 400)

# 5. chế mã trừ tồn đúng định mức đã nổ, phiếu giữ khách hàng / đơn hàng
can = no_tay(MA_OK, 2)
t0 = {k: ton(c, k) for k in can}
r = A.che(A.Che(ma=MA_OK, sl=2, khach="CT Xây lắp ABC", don_hang="ĐH-2412-99", nguoi="test"))
assert {k: ton(c, k) for k in can} == {k: t0[k] - v for k, v in can.items()}
doc_che = r["doc_id"]
p = c.execute("SELECT khach, don_hang FROM docs WHERE id=?", (doc_che,)).fetchone()
assert (p["khach"], p["don_hang"]) == ("CT Xây lắp ABC", "ĐH-2412-99")

# 6. thiếu vật tư -> chặn, KHÔNG ghi dòng kho nào
n_moves = c.execute("SELECT COUNT(*) n FROM moves").fetchone()["n"]
t1 = {k: ton(c, k) for k in no_tay(MA_THIEU)}
e = fails(lambda: A.che(A.Che(ma=MA_THIEU, sl=1)), 409)
assert [x["code"] for x in e.detail["thieu"]] == ["VT-BIENTAN-7R5"], e.detail
assert c.execute("SELECT COUNT(*) n FROM moves").fetchone()["n"] == n_moves, "đã ghi kho dù bị chặn"
assert {k: ton(c, k) for k in t1} == t1, "tồn bị đổi dù bị chặn"

# 7. hoàn phiếu -> tồn về đúng như trước khi chế, và mang theo khách hàng của phiếu gốc
hoan = A.huy(doc_che, nguoi="test")
assert {k: ton(c, k) for k in t0} == t0
assert c.execute("SELECT khach FROM docs WHERE id=?",
                 (hoan["doc_id"],)).fetchone()["khach"] == "CT Xây lắp ABC"
fails(lambda: A.huy(doc_che), 409)                       # không hoàn hai lần

# 8. nhập kho
A.nhap(A.Nhap(item=VT, sl=25))
assert ton(c, VT) == t0.get(VT, S.TON[VT]) + 25

# 9. định mức lặp vòng -> chặn (CHE-MSB-ATS-01 đã chứa TU-MSB-1000)
fails(lambda: A.add_bom(A.BomLine(parent="TU-MSB-1000", child=MA_SAU, qty=1)), 400)
fails(lambda: A.add_bom(A.BomLine(parent="TU-MSB-1000", child="TU-MSB-1000", qty=1)), 400)
A.add_bom(A.BomLine(parent=MA_LA, child="VT-OCVIT", qty=2))      # dòng hợp lệ vẫn thêm được
assert dic(A.explode(c, [(MA_LA, 1)]))["VT-OCVIT"] == 2

# 10. hoàn phiếu nhập khi hàng đã dùng hết -> chặn, không cho tồn âm
A.add_item(A.Item(code="VT-TEST", name="Phụ kiện test", uom="cái"))
A.add_bom(A.BomLine(parent=MA_LA, child="VT-TEST", qty=1))
d = A.nhap(A.Nhap(item="VT-TEST", sl=1))
A.che(A.Che(ma=MA_LA, sl=1))
assert ton(c, "VT-TEST") == 0
fails(lambda: A.huy(d["doc_id"]), 409)
assert ton(c, "VT-TEST") == 0, "tồn bị đổi dù bị chặn"

# ---------------------------------------------------------- nạp Excel

# 11. xuất ra đọc lại được; cột Mã lặp lại thì bỏ trống đúng như kho vẫn gõ
data = X.build(c)
vt, dm, loi = X.parse(data)
assert not loi, loi
assert {d["parent"] for d in dm} == {p for p, _, _ in S.BOM} | {MA_LA}
assert load_workbook(io.BytesIO(data))["DinhMuc"]["A3"].value is None

# 12. nạp lại chính file vừa xuất -> KHÔNG có thay đổi nào
c.execute("BEGIN IMMEDIATE")
kq = A.nap(c, vt, dm)
c.execute("ROLLBACK")
assert not any(kq[k] for k in kq), kq

# 13. sửa file: đổi định mức, xoá 1 dòng, thêm 1 dòng, chỉnh tồn
dm2 = [dict(d) for d in dm if not (d["parent"] == MA_OK and d["child"] == "VT-DENBAO")]
for d in dm2:
    if d["parent"] == MA_OK and d["child"] == "VT-MCB-C16":
        d["qty"] = 18
dm2.append({"dong": 0, "parent": MA_OK, "pname": None,
            "child": "VT-NUTNHAN", "cname": None, "qty": 4})
vt2 = [dict(v) for v in vt]
muc_tieu = next(v for v in vt2 if v["code"] == "VT-CAUDAU")
muc_tieu["ton"] = 1234
ton_cu = ton(c, "VT-CAUDAU")
c.execute("BEGIN IMMEDIATE")
kq = A.nap(c, vt2, dm2)
c.execute("COMMIT")
assert [x["child"] for x in kq["bom_xoa"]] == ["VT-DENBAO"], kq["bom_xoa"]
assert [x["child"] for x in kq["bom_them"]] == ["VT-NUTNHAN"], kq["bom_them"]
assert kq["bom_sua"] == [{"parent": MA_OK, "child": "VT-MCB-C16", "tu": 12, "thanh": 18}]
assert kq["ton_sua"] == [{"code": "VT-CAUDAU", "tu": ton_cu, "thanh": 1234}]
moi = dic(A.explode(c, [(MA_OK, 1)]))
assert moi["VT-MCB-C16"] == 18 and moi["VT-NUTNHAN"] == 4
assert "VT-DENBAO" not in moi, "dòng xoá khỏi file vẫn còn trong định mức"
assert ton(c, "VT-CAUDAU") == 1234

# 14. file sai -> gom hết lỗi, không nạp gì
wb = Workbook(); wb.active.title = "VatTu"; wb.active.append(X.COT_VT)
ws = wb.create_sheet("DinhMuc"); ws.append(X.COT_DM)
ws.append(["MA-X", "Mã lỗi", "VT-DENBAO", None, "abc"])    # không phải số
ws.append([None, None, "VT-KHOA", None, -1])               # <= 0
ws.append([None, None, "VT-KHOA", None, 1])                # trùng dòng trên
buf = io.BytesIO(); wb.save(buf)
_, _, loi3 = X.parse(buf.getvalue())
assert len(loi3) == 3, loi3
assert not c.execute("SELECT 1 FROM items WHERE code='MA-X'").fetchone()

# 15. định mức lặp vòng trong file -> chặn và trả nguyên trạng
truoc = dic(A.explode(c, [("TU-MSB-1000", 1)]))
c.execute("BEGIN IMMEDIATE")
kq = A.nap(c, [], [{"dong": 2, "parent": "TU-MSB-1000", "pname": None,
                    "child": MA_SAU, "cname": None, "qty": 1}])
c.execute("ROLLBACK")
assert kq["loi"] and "lặp vòng" in kq["loi"][0], kq["loi"]
assert dic(A.explode(c, [("TU-MSB-1000", 1)])) == truoc, "đã sửa định mức dù bị chặn"

# ------------------------------------------- tháo mã / kiểm kê / báo cáo

# 16. tháo mã trả vật tư về kho; chế rồi tháo thì tồn về chỗ cũ
can = dic(A.explode(c, [(MA_OK, 1)]))     # lấy từ DB: định mức đã bị test 13 sửa
t0 = {k: ton(c, k) for k in can}
d_che = A.che(A.Che(ma=MA_OK, sl=1))
d_thao = A.thao(A.Che(ma=MA_OK, sl=1, nguoi="test"))
assert {k: ton(c, k) for k in can} == t0, "tháo không trả đủ vật tư"
assert c.execute("SELECT nhan FROM docs WHERE id=?", (d_thao["doc_id"],)).fetchone()["nhan"] == "Tháo mã"
A.huy(d_thao["doc_id"])                                    # hoàn được cả phiếu tháo
assert {k: ton(c, k) for k in can} == {k: t0[k] - v for k, v in can.items()}
A.huy(d_che["doc_id"])
assert {k: ton(c, k) for k in can} == t0

# 17. kiểm kê: chỉ dòng có điền số mới bị đụng tới
wb = load_workbook(io.BytesIO(X.build_kiem_ke(c)))
ws = wb["KiemKe"]
goc = {ws.cell(r, 1).value: ws.cell(r, 4).value for r in range(2, ws.max_row + 1)}
for r in range(2, ws.max_row + 1):
    m = ws.cell(r, 1).value
    if m == "VT-DENBAO":
        ws.cell(r, 5).value = goc[m] + 5          # thừa
    elif m == "VT-KHOA":
        ws.cell(r, 5).value = goc[m] - 2          # thiếu
    elif m == "VT-QUAT":
        ws.cell(r, 5).value = goc[m]              # khớp -> không vào danh sách lệch
buf = io.BytesIO(); wb.save(buf); kk = buf.getvalue()

xem = asyncio.run(A.kiem_ke_nap(up(kk), ap_dung=False))
assert xem["da_dem"] == 3 and {x["code"] for x in xem["lech"]} == {"VT-DENBAO", "VT-KHOA"}, xem
assert ton(c, "VT-DENBAO") == goc["VT-DENBAO"], "xem trước mà đã ghi kho"

chot = asyncio.run(A.kiem_ke_nap(up(kk), ap_dung=True, nguoi="test"))
assert chot["da_ap_dung"]
assert ton(c, "VT-DENBAO") == goc["VT-DENBAO"] + 5
assert ton(c, "VT-KHOA") == goc["VT-KHOA"] - 2
assert ton(c, "VT-QUAT") == goc["VT-QUAT"], "vật tư không đếm mà bị đụng"
assert c.execute("SELECT nhan FROM docs WHERE id=?", (chot["doc_id"],)).fetchone()["nhan"] == "Kiểm kê"
assert not asyncio.run(A.kiem_ke_nap(up(kk), ap_dung=False))["lech"], "chốt xong đếm lại phải khớp"

# 18. phiếu kiểm kê điền sai -> gom lỗi, không ghi gì
wb = Workbook(); wb.active.title = "KiemKe"; wb.active.append(X.COT_KK)
for v in (["VT-DENBAO", None, None, None, "abc"], ["VT-KHOA", None, None, None, -5],
          ["VT-QUAT", None, None, None, 1], ["VT-QUAT", None, None, None, 2]):
    wb.active.append(v)
buf = io.BytesIO(); wb.save(buf)
t1 = ton(c, "VT-QUAT")
kq = asyncio.run(A.kiem_ke_nap(up(buf.getvalue()), ap_dung=True))
assert kq["ok"] is False and len(kq["loi"]) == 3, kq
assert ton(c, "VT-QUAT") == t1

# 19. đếm vật tư không có trong danh mục -> chặn cả file
wb = Workbook(); wb.active.title = "KiemKe"; wb.active.append(X.COT_KK)
wb.active.append(["VT-KHONG-CO", None, None, None, 5])
buf = io.BytesIO(); wb.save(buf)
kq = asyncio.run(A.kiem_ke_nap(up(buf.getvalue()), ap_dung=True))
assert kq["ok"] is False and "VT-KHONG-CO" in kq["loi"][0], kq

# 20. đề nghị mua chỉ liệt kê phần kho không gánh nổi
need = A.explode(c, [("TU-TUBU-100", 10)])
mua = load_workbook(io.BytesIO(X.mua_hang([{"ma": "TU-TUBU-100", "sl": 10}], need)))["DeNghiMua"]
dong = {r[0]: r[5] for r in mua.iter_rows(min_row=2, values_only=True)}
assert dong, "10 tủ tụ bù mà không thiếu gì là sai"
for v in need:
    thieu = v["can_dung"] - v["ton"]
    assert (dong.get(v["code"]) is not None) == (thieu > 0), v["code"]
    if thieu > 0:
        assert abs(dong[v["code"]] - thieu) < 1e-6

# 21. báo cáo đủ 3 sheet và khớp số dòng trong DB
wb = load_workbook(io.BytesIO(X.bao_cao(c)))
assert wb.sheetnames == ["TonKho", "LichSuPhieu", "XuatTheoThang", "ChiTietPhieu"]
assert "Bên" in [x.value for x in wb["LichSuPhieu"][1]]
assert wb["LichSuPhieu"].max_row - 1 == c.execute("SELECT COUNT(*) n FROM docs").fetchone()["n"]
assert wb["ChiTietPhieu"].max_row - 1 == c.execute("SELECT COUNT(*) n FROM moves").fetchone()["n"]

# 22. nạp Excel qua đúng endpoint: xem trước không ghi, áp dụng thì ghi
data = X.build(c)
assert not asyncio.run(A.excel_nap(up(data), ap_dung=False))["bom_sua"]
wb = load_workbook(io.BytesIO(data))
ws = wb["VatTu"]
hang = next(r for r in range(2, ws.max_row + 1) if ws.cell(r, 1).value == "VT-SU-DO")
ws.cell(hang, 4).value = 777
buf = io.BytesIO(); wb.save(buf); data2 = buf.getvalue()
t2 = ton(c, "VT-SU-DO")
kq = asyncio.run(A.excel_nap(up(data2), ap_dung=False))
assert kq["ton_sua"] == [{"code": "VT-SU-DO", "tu": t2, "thanh": 777}], kq["ton_sua"]
assert ton(c, "VT-SU-DO") == t2, "xem trước mà đã ghi kho"
asyncio.run(A.excel_nap(up(data2), ap_dung=True))
assert ton(c, "VT-SU-DO") == 777

# 22b. Tồn kho riêng, tiêu đề sau dòng tên báo cáo, không ghi đè danh mục.
def stock_upload(book, apply):
    buf = io.BytesIO()
    book.save(buf)
    return asyncio.run(A.excel_nap(up(buf.getvalue()), ap_dung=apply))


book = Workbook()
sheet = book.active
sheet.title = "Tồn kho 3M"
sheet.append(["Báo cáo tồn kho"])
sheet.append(["STT", "Tồn cuối kỳ", "Mã hàng"])
sheet.append([1, 0, "VT-SU-DO"])
sheet.append([2, None, "VT-DENBAO"])
old_bom = list(c.execute("SELECT * FROM bom ORDER BY parent,child"))
old_items = [{**dict(r), "stt": 0} for r in c.execute("SELECT * FROM items ORDER BY code")]
old_qty = ton(c, "VT-DENBAO")
preview = stock_upload(book, False)
assert preview["ok"] and preview["ton_sua"] == [{"code": "VT-SU-DO", "tu": 777, "thanh": 0}]
assert ton(c, "VT-SU-DO") == 777
assert stock_upload(book, True)["da_ap_dung"]
assert ton(c, "VT-SU-DO") == 0 and ton(c, "VT-DENBAO") == old_qty
assert list(c.execute("SELECT * FROM bom ORDER BY parent,child")) == old_bom
assert [{**dict(r), "stt": 0} for r in c.execute("SELECT * FROM items ORDER BY code")] == old_items
sheet["B3"] = 777
sheet.append([3, 42, "VT-SU-DO"])
assert not stock_upload(book, True)["ok"] and ton(c, "VT-SU-DO") == 0
sheet.delete_rows(5)
sheet.title = "VatTu"
book.create_sheet("DinhMuc").append(X.COT_DM)
assert stock_upload(book, True)["ok"] and ton(c, "VT-SU-DO") == 777
assert list(c.execute("SELECT * FROM bom ORDER BY parent,child")) == old_bom
assert not stock_upload(Workbook(), True)["ok"]

# 22c. Ánh xạ file gốc, cột giá không được dùng làm số tồn.
def original_upload(**options):
    buf = io.BytesIO()
    original.save(buf)
    return asyncio.run(A.excel_nap(up(buf.getvalue()), **options))


original = Workbook()
original.active.title = "Bìa"
material = original.create_sheet("Vật tư")
material.append(["Bảng giá 3M"])
material.append(["Đơn giá", "Tên vật tư", "Mã VT", "ĐVT", "SL cuối"])
material.append([95000, "Vật tư mẫu", 142, "hộp", 6])
material["C3"].number_format = "00000"
material.append([None, "Tổng cộng", None, None, 6])
original.create_sheet("DinhMuc").append(X.COT_DM)
original["DinhMuc"].append(["Vòng", "", "Vòng", "", 1])
layout = original_upload(mode="layout")
assert layout["sheet"] == "Vật tư" and layout["header"] == 2
assert layout["suggested"] == {"name": 2, "code": 3, "uom": 4}
mapping = dict(mode="materials", sheet="Vật tư", header=2, code=3, name=2, uom=4, end=3)
assert not original_upload(**mapping, ton=3, ap_dung=True)["ok"]
assert original_upload(**mapping)["them_item"][0]["code"] == "00142"
assert not c.execute("SELECT 1 FROM items WHERE code='00142'").fetchone()
assert original_upload(**mapping, ap_dung=True)["da_ap_dung"]
assert ton(c, "00142") == 0
assert original_upload(**mapping, ton=5, ap_dung=True)["da_ap_dung"]
assert ton(c, "00142") == 6
assert list(c.execute("SELECT * FROM bom ORDER BY parent,child")) == old_bom

# 22d. Sheet Theo dõi BO: SKU giữ chỗ, dòng lặp và xung đột.
bo = original.create_sheet("Theo dõi BO")
bo.append(["STT", "MÔ TẢ", "", "", "", "", "", "SKU", "", "", "", "", "ĐVT"])
for idx, (sku, title) in enumerate([
    ("NA", "Cáp"), ("NA", "Dây"), ("x", "Ống"), ("N/A", "Tủ"),
    ("BO-01", "Van"), ("BO-01", "Van"),
    ("BO-02", "Van lớn"), ("BO-02", "Van nhỏ"),
    ("BO-03", "Tủ điện")], 1):
    bo.append([idx, title, None, None, None, None, None, sku, None, None, None, None, "Bộ"])
opts = dict(mode="materials", sheet=bo.title, header=1, code=8, name=2, uom=13)
assert not original_upload(**opts, ap_dung=True)["ok"]
assert not original_upload(**opts, skip_invalid=True, end=5, ap_dung=True)["ok"]
preview = original_upload(**opts, skip_invalid=True)
assert preview["ok"] and preview["material_count"] == 2
assert [x["dong"] for x in preview["skipped"]] == [2, 3, 4, 5, 7, 8, 9]
assert not c.execute("SELECT 1 FROM items WHERE code='BO-01'").fetchone()
done = original_upload(**opts, skip_invalid=True, ap_dung=True)
assert done["da_ap_dung"] and done["skipped"] == preview["skipped"]
assert [x["code"] for x in done["them_item"]] == ["BO-01", "BO-03"]
assert not done["ton_sua"] and not done["bom_xoa"]
assert not original_upload(**opts, skip_invalid=True)["them_item"]

# 23. Mua ngoài tách theo đơn, không ghi phiếu.
before = len(A.docs())
A.luu_mua_ngoai(A.MuaNgoai(don=" DH01 ", ghi_chu="20 đầu cốt", ben=" Cty ABC "))
assert A.mua_ngoai("DH01") == {"ghi_chu": "20 đầu cốt", "ben": "Cty ABC"}
assert A.mua_ngoai("DH02")["ghi_chu"] == ""
assert len(A.docs()) == before
assert not {"/che", "/thao"}.intersection(r.path for r in A.app.routes)

# 24. Thành phẩm nhập sẵn vẫn có trong báo cáo dù chưa có cấu tạo.
A.add_item(A.Item(code="TP-01", name="Tủ nhập", uom="cái", kind="ma"))
A.nhap(A.Nhap(item="TP-01", sl=3))
sheet = load_workbook(io.BytesIO(X.bao_cao(c)))["TonKho"]
assert any(row[0] == "TP-01" and row[3:5] == (3, "Thành phẩm") for row in sheet.values)
A.set_category(A.ProductCategory(code="TP-01", category="ready"))
assert next(i for i in A.items() if i["code"] == "TP-01")["category"] == "ready"
assert ton(c, "TP-01") == 3
fails(lambda: A.set_category(A.ProductCategory(code=VT, category="custom")), 404)

# 26. Nhập/xuất ghi được bên nào; xuất ưu tiên thành phẩm trong kho, hết thì trừ vật tư.
d = A.nhap(A.Nhap(item=VT, sl=1, ben="Cty Điện ABC"))["doc_id"]
assert c.execute("SELECT khach FROM docs WHERE id=?", (d,)).fetchone()[0] == "Cty Điện ABC"
vt_truoc = ton(c, VT)
x1 = A.xuat(A.Xuat(ma="TP-01", sl=2, ben="Khách X"))
assert ton(c, "TP-01") == 1 and ton(c, VT) == vt_truoc
fails(lambda: A.xuat(A.Xuat(ma="TP-01", sl=5)), 409)        # không có định mức, tồn không đủ
can = A.explode(c, [(MA_OK, 1)])
truoc = {x["code"]: ton(c, x["code"]) for x in can}
x2 = A.xuat(A.Xuat(ma=MA_OK, sl=1, ben="Khách Y"))
assert {k: round(truoc[k] - ton(c, k), 6) for k in truoc} == dic(can)
fails(lambda: A.xuat(A.Xuat(ma=MA_THIEU, sl=1)), 409)
fails(lambda: A.xuat(A.Xuat(ma="KHONG-CO", sl=1)), 404)

# 27. Xuất theo tháng: cộng số bộ, bỏ phiếu đã hoàn.
thang = c.execute("SELECT strftime('%Y-%m','now','localtime')").fetchone()[0]
bo = lambda ma: sum(r["so_bo"] for r in A.xuat_thang() if r["code"] == ma and r["thang"] == thang)
assert bo("TP-01") == 2
n = bo(MA_OK)
A.huy(x2["doc_id"])
assert bo(MA_OK) == n - 1
assert any(r[0] == thang for r in load_workbook(io.BytesIO(X.bao_cao(c)))["XuatTheoThang"].values)

# 28. Bảng chế: gốc -> cần chế, chênh lệch vật tư = xuất/nhập kho.
GOC, DICH = MA_OK, "CHE-DB-NGOAITROI"
r = A.CheDoi(goc=GOC, sl_goc=1, dich=DICH, sl_dich=2)
bang = A.che_doi(r)
g, d2 = dic(A.explode(c, [(GOC, 1)])), dic(A.explode(c, [(DICH, 2)]))
for row in bang["rows"]:
    assert row["goc"] == g.get(row["code"], 0) and row["dich"] == d2.get(row["code"], 0)
    assert round(row["sang"] + row["xuat"] - row["dich"], 6) == 0
    assert round(row["sang"] + row["nhap"] - row["goc"], 6) == 0
assert any(t["code"] == GOC for t in bang["thieu"])          # chưa có hàng gốc trong kho
fails(lambda: A.che_doi(r, ap_dung=True), 409)
A.nhap(A.Nhap(item=GOC, sl=1))
truoc = {row["code"]: ton(c, row["code"]) for row in bang["rows"]}
kq = A.che_doi(r, ap_dung=True)
assert ton(c, GOC) == 0 and ton(c, DICH) == 2
for row in kq["rows"]:
    assert round(ton(c, row["code"]) - truoc[row["code"]] - row["nhap"] + row["xuat"], 6) == 0
A.huy(kq["doc_id"])
assert ton(c, GOC) == 1 and ton(c, DICH) == 0
fails(lambda: A.che_doi(A.CheDoi(goc=GOC, sl_goc=1, dich=GOC, sl_dich=1)), 400)

# 29. Bảng chế theo file C56 + gợi ý cách chia
c6 = A.CheDoi(goc="VN-6B-240-CU3", sl_goc=6, dich="VN-5B-400-CU3", sl_dich=9)
x = {row["code"]: row for row in A.che_doi(c6)["rows"]}
assert x["80610833404"]["xuat"] == 24 and x["XA004498078"]["nhap"] == 18 and x["XA004498086"]["xuat"] == 27
assert x["FE510085288"]["dm"] == [17, 12] and x["FE510085288"]["ra"] == [108]
assert A.che_doi_excel(c6).body[:2] == b"PK"
gy = A.che_goi_y(A.GoiY(goc="VN-6B-240-CU3", sl_goc=6, dich=["VN-5B-400-CU3"]))["phuong_an"]
assert gy[0]["sl"] == [6] and gy[0]["lay"] == 1                 # 6 bộ, chỉ thiếu dây tiếp đất 35mm²
MSB, DS = "CHE-MSB-ATS-01", ["TU-DB-12", "TU-ATS-250", "CUM-VO-800"]
for pa in A.che_goi_y(A.GoiY(goc=MSB, sl_goc=1, dich=DS))["phuong_an"]:
    ra = [(m, n) for m, n in zip(DS, pa["sl"]) if n]
    rows = A.che_doi(A.CheDoi(goc=MSB, sl_goc=1, dich=ra[0][0], sl_dich=ra[0][1],
                              them=[{"ma": m, "sl": n} for m, n in ra[1:]]))["rows"]
    assert all(r["xuat"] <= r["ton"] + 1e-6 for r in rows)      # phương án nào cũng đủ kho
    assert pa["lay"] == sum(1 for r in rows if r["xuat"])
fails(lambda: A.che_goi_y(A.GoiY(goc=GOC, sl_goc=1, dich=[GOC])), 400)

# 30. Tổng quan, thẻ kho, sửa thông tin mã
A.sua_item(VT, A.SuaItem(min_ton=10**6, gia=1000, vi_tri="Kệ Z-01"))
tq = A.tong_quan()
assert any(r["code"] == VT for r in tq["canh_bao"]) and len(tq["bieu_do"]) == 14
assert tq["chi_so"]["gia_tri"] >= ton(c, VT) * 1000 and tq["chi_so"]["sap_het"] >= 1
A.sua_item(VT, A.SuaItem(min_ton=None))                     # null = bỏ mức tối thiểu
assert c.execute("SELECT min_ton, gia, vi_tri FROM items WHERE code=?", (VT,)).fetchone()[:] == (None, 1000, "Kệ Z-01")
fails(lambda: A.sua_item("KHONG-CO", A.SuaItem(gia=1)), 404)
truoc = ton(c, VT)
d1 = A.nhap(A.Nhap(item=VT, sl=5))["doc_id"]
tk = A.the_kho(VT)["dong"]
assert tk[0]["doc_id"] == d1 and tk[0]["qty"] == 5 and tk[0]["ton_sau"] == truoc + 5 == ton(c, VT)
assert all(round(a["ton_sau"] - a["qty"] - b["ton_sau"], 6) == 0 for a, b in zip(tk, tk[1:]))   # cộng dồn khớp

# 31. Vận chuyển: gom phiếu xuất theo đơn thành chuyến
A.nhap(A.Nhap(item=MA_OK, sl=10))
x1 = A.xuat(A.Xuat(ma=MA_OK, sl=2, ben="Khách A", don_hang="ĐH-VC"))["doc_id"]
x2 = A.xuat(A.Xuat(ma=MA_OK, sl=1, ben="Khách A", don_hang="ĐH-VC"))["doc_id"]
nh = A.nhap(A.Nhap(item=VT, sl=1))["doc_id"]
don = next(d for d in A.cho_giao() if d["don_hang"] == "ĐH-VC")
assert {p["id"] for p in don["phieu"]} == {x1, x2} and don["mat_hang"][0]["qty"] == 3
fails(lambda: A.tao_chuyen(A.Chuyen(doc_ids=[x1, nh])), 400)      # phiếu nhập không đi giao
cid = A.tao_chuyen(A.Chuyen(doc_ids=[x1, x2], xe="29C-1"))["id"]
fails(lambda: A.tao_chuyen(A.Chuyen(doc_ids=[x1])), 409)          # 1 phiếu chỉ 1 chuyến
assert not any(d["don_hang"] == "ĐH-VC" for d in A.cho_giao())
A.trang_thai_chuyen(cid, "Đang giao")
assert c.execute("SELECT delivery FROM docs WHERE id=?", (x1,)).fetchone()[0] == "Đang giao"
fails(lambda: A.huy(x1), 409)                                      # đang đi giao thì không hoàn
A.trang_thai_chuyen(cid, "Đã hủy")                                 # hủy chuyến -> phiếu về hàng chờ
assert any(d["don_hang"] == "ĐH-VC" for d in A.cho_giao())
fails(lambda: A.trang_thai_chuyen(cid, "Đang giao"), 409)
cid = A.tao_chuyen(A.Chuyen(doc_ids=[x1, x2]))["id"]
A.huy(x2)                                                          # còn chờ giao thì hoàn được, tự rời chuyến
assert [p["id"] for d in A.chuyen(cid)["don"] for p in d["phieu"]] == [x1]
A.trang_thai_chuyen(cid, "Đã giao")
assert next(d for d in A.don_hang() if d["don_hang"] == "ĐH-VC")["trang_thai"] == "Đã giao"
fails(lambda: A.trang_thai_chuyen(cid, "Đã hủy"), 409)

# 32. Đơn hàng: phiếu ghi cùng mã đơn được tính vào tiến độ
A.nhap(A.Nhap(item=MA_OK, sl=10)); A.nhap(A.Nhap(item=MA_LA, sl=1))
did = A.tao_don(A.Don(ma="ĐH-T1", doi_tac="Khách T", han="2000-01-01",
                      dong=[A.DongDon(ma=MA_OK, sl=2), A.DongDon(ma=MA_LA, sl=1), A.DongDon(ma=MA_OK, sl=1)]))["id"]
fails(lambda: A.tao_don(A.Don(ma="ĐH-T1", dong=[A.DongDon(ma=MA_OK, sl=1)])), 409)
fails(lambda: A.tao_don(A.Don(ma="ĐH-T2", dong=[A.DongDon(ma="KHONG-CO", sl=1)])), 404)
d = A.don(did)
assert [(x["code"], x["sl"]) for x in d["dong"]] == [(MA_OK, 3), (MA_LA, 1)]       # cùng mã thì cộng dồn
assert d["trang_thai"] == "Chưa thực hiện" and d["tre_han"] and d["tien_do"] == 0
x1 = A.xuat(A.Xuat(ma=MA_OK, sl=2, don_hang="ĐH-T1"))["doc_id"]
d = A.don(did)
assert d["trang_thai"] == "Đang thực hiện" and d["dong"][0]["con"] == 1 and d["tien_do"] == 50
assert d["so_phieu"] == 1 and d["phieu"][0]["id"] == x1 and d["giao"] == "Chưa xếp chuyến"
A.huy(x1)
assert A.don(did)["dong"][0]["da"] == 0                                             # phiếu hoàn không tính
A.xuat(A.Xuat(ma=MA_OK, sl=3, don_hang="ĐH-T1")); A.xuat(A.Xuat(ma=MA_LA, sl=1, don_hang="ĐH-T1"))
d = A.don(did)
assert d["trang_thai"] == "Hoàn thành" and d["tien_do"] == 100 and not d["tre_han"]
mid = A.tao_don(A.Don(ma="MH-T1", loai="mua", dong=[A.DongDon(ma=VT, sl=5)]))["id"]
A.nhap(A.Nhap(item=VT, sl=5, don_hang="MH-T1"))
assert A.don(mid)["trang_thai"] == "Hoàn thành"
A.huy_don(mid)
assert A.don(mid)["trang_thai"] == "Đã hủy"
A.huy_don(mid, huy=False)
assert [x["ma"] for x in A.ds_don()][:2] == ["MH-T1", "ĐH-T1"]
fails(lambda: A.huy_don(999), 404)

# 33. Nhu cầu vật tư: thành phẩm có sẵn dùng trước, phần còn lại bóc định mức; đơn mua tính là hàng đang về
can = lambda: {x["code"]: x for x in A.nhu_cau()["dong"]}
truoc = can()
co_san = max(0, next(i["ton"] for i in A.items() if i["code"] == MA_LA))
A.tao_don(A.Don(ma="ĐH-NC", dong=[A.DongDon(ma=MA_LA, sl=co_san + 3)]))
sau, vt = can(), {v["code"]: v["can_dung"] for v in A.explode(c, [(MA_LA, 3)])}
for k, q in vt.items():
    assert abs(sau[k]["can"] - truoc.get(k, {}).get("can", 0) - q) < 1e-6, k
    assert "ĐH-NC" in sau[k]["don"]
k0 = next(iter(vt))
A.tao_don(A.Don(ma="MH-NC", loai="mua", dong=[A.DongDon(ma=k0, sl=7)]))
assert abs(can()[k0]["dang_ve"] - sau[k0]["dang_ve"] - 7) < 1e-6
x = can()[k0]
assert x["thieu"] == max(0, round(x["can"] - x["ton"] - x["dang_ve"], 6))

# 34. Phiếu chế hàng nạp từ file Excel kho gửi: khớp SKU, khớp tên, tạo mã mới, xem trước không ghi
def file_che(xuat, ra, nhap):
    wb = Workbook(); ws = wb.active; ws.title = "chế hàng"
    ws.append([None, "Kế Hoạch"]); ws.append(["STT", "MÔ TẢ", "SKU", "ĐƠN VỊ", "Tồn kho", "Số lượng cần"])
    for ten, dong in (("Hàng xuất chế ", xuat), ("Hàng cần xuất", ra), ("Hàng  nhập lại", nhap)):
        ws.append([None, ten])
        ws.append([None]) if not dong else None
        for n, (mo_ta, sku, sl) in enumerate(dong, 1):
            ws.append([n, mo_ta, sku, "cái", None, sl])
    b = io.BytesIO(); wb.save(b); return b.getvalue()

nap_che = lambda data, ap: asyncio.run(A.che_hang_excel(UploadFile(io.BytesIO(data), filename="t.xlsx"),
                                                        ap_dung=ap, khach="ETRC"))
assert X.parse_che_hang(file_che([("A", None, "1,5")], [], []))[0]["xuat"][0]["sl"] == 1.5
assert X.parse_che_hang(file_che([("A", None, "x")], [], []))[1]
def doi_che(sua, data=None):                            # sửa file đúng mẫu theo kiểu kho hay làm lệch
    wb = load_workbook(io.BytesIO(data or file_che([("A", "S1", 2)], [("B", "S2", 1)], [("C", None, 3)]))); sua(wb)
    b = io.BytesIO(); wb.save(b); return X.parse_che_hang(b.getvalue())
chuan = doi_che(lambda wb: None)
def dat(o, v): return lambda wb: wb.worksheets[0].__setitem__(o, v)
for i_lech, lech in enumerate((lambda wb: wb.create_sheet("Bìa", 0), lambda wb: wb.worksheets[0].insert_cols(1, 2),
             dat("B3", "I. HÀNG XUẤT CHẾ:"), dat("F2", "SL cần"),
             dat("B2", "Tên hàng"), dat("A3", "I"), lambda wb: wb.worksheets[0].move_range("C2:C9", cols=5))):
    assert doi_che(lech)[:2] == chuan[:2], (i_lech, doi_che(lech), chuan)
assert [len(v) for v in chuan[0].values()] == [1, 1, 1]
def hai_phieu(wb): w = wb.copy_worksheet(wb.worksheets[0]); w.title = "phiếu 2"; w["F4"] = 9
b = io.BytesIO(); wb = load_workbook(io.BytesIO(file_che([("A", "S1", 2)], [], []))); hai_phieu(wb); wb.save(b)
assert X.parse_che_hang(b.getvalue())[2] == ["chế hàng", "phiếu 2"]
assert X.parse_che_hang(b.getvalue(), "phiếu 2")[0]["xuat"][0]["sl"] == 9
def packing(wb): wb.remove(wb.worksheets[0]); wb.create_sheet("PL").append(["STT", "Tên kiện", "Số kiện", "Trọng lượng"])
def nhieu_cot(wb): wb.remove(wb.worksheets[0]); w = wb.create_sheet("TRUNG THE"); w.append([None, None, None, "hàng xuất chế", None, "hàng xuất bán"]); w.append(["STT", "MÔ TẢ", "SKU", "VN-6B", "số thùng", "xuất kho"]); w.append([1, "băng", "HT1", 9, 6, 54])
assert not doi_che(nhieu_cot)[0]                          # bảng chế nhiều cột không bị đọc nhầm thành phiếu
assert doi_che(packing) == ({}, [], [])                   # dạng khác: không báo lỗi, chuyển sang tự chọn cột
def tho(sua, sheet=None):
    wb = Workbook(); sua(wb); b = io.BytesIO(); wb.save(b); return X.bang_tho(b.getvalue(), sheet)
def pl(wb):
    w = wb.active; w.title = "PL"; w.append(["PACKING LIST"]); w.append(["No", "Item code", "Description", "Unit", "Qty"])
    w.append([1, 78801899820.0, "CFS - 5", "cái", 2]); wb.create_sheet("rỗng"); wb.create_sheet("khác").append(["a", "b"])
g = tho(pl)
assert g["sheets"] == ["PL", "khác"] and g["cot"] == {"name": 2, "sku": 1, "uom": 3, "sl": 4} and g["rows"][2][1] == "78801899820"
assert tho(pl, "khác")["rows"] == [["a", "b"]] and set(g["vai"]) == {None}
def c56(wb):
    w = wb.active; w.append([None] * 4 + ["hàng xuất chế", None, None, None, "hàng xuất bán"])
    w.append(["STT", "MÔ TẢ", "ĐƠN VỊ", "SKU", "VN-6B", "số thùng", "Tổng VN-6B", "chuyển", "VN-5B", "số thùng 5b", "Tổng VN-5B", "xuất kho", "nhập kho"])
    w.append([1, "băng", "cuộn", "HT1", 9, 6, 54, None, 7, 9, 63, 9, None])
g = tho(c56)
assert g["cot"] == {"name": 1, "sku": 3, "uom": 2, "sl": 11, "nhap": 12} and set(g["vai"]) == {"xuat"}
assert g["bo"] == [{"vai": "xuat", "name": "VN-6B", "sl": 6}, {"vai": "ra", "name": "VN-5B", "sl": 9}]
assert X.parse_che_hang(b"rac")[1] and X.parse_che_hang(file_che([], [], [("A", None, 1)]))[1]
ten_vt = next(i["name"] for i in A.items() if i["code"] == VT)
f = file_che([(MA_OK, MA_OK, 1), ("  " + ten_vt.upper() + " ", None, 2)],
             [("Đầu cáp thử 1C", "SKU-RA-1", 3)], [("Dây thừa   lạ", None, 4), (MA_OK, MA_OK, 0.5)])
truoc = {k: ton(c, k) for k in (MA_OK, VT)}
xem = nap_che(f, False)
assert xem["ok"] and not xem["da_ap_dung"]
assert [x["code"] for x in xem["dong"]["xuat"]] == [MA_OK, VT]                         # SKU rồi tên
assert {m["code"] for m in xem["moi"]} == {"SKU-RA-1", xem["dong"]["nhap"][0]["code"]}
assert xem["dong"]["nhap"][0]["code"].startswith("MOI-")
assert ton(c, MA_OK) == truoc[MA_OK] and not any(i["code"] == "SKU-RA-1" for i in A.items())
kq = nap_che(f, True)
assert kq["da_ap_dung"] and kq["dong"]["nhap"][0]["code"] == xem["dong"]["nhap"][0]["code"]
assert ton(c, MA_OK) == truoc[MA_OK] - 0.5 and ton(c, VT) == truoc[VT] - 2
assert ton(c, kq["dong"]["nhap"][0]["code"]) == 4 and ton(c, "SKU-RA-1") == 0
d = c.execute("SELECT * FROM docs WHERE id=?", (kq["doc_id"],)).fetchone()
assert (d["type"], d["nhan"], d["item"], d["qty"], d["khach"]) == ("che", "Chế hàng", "SKU-RA-1", 3, "ETRC")
assert nap_che(f, True)["dong"]["nhap"][0]["moi"] is False                              # lần 2 khớp tên mã đã tạo
A.huy(kq["doc_id"])
assert ton(c, MA_OK) == truoc[MA_OK] - 0.5                                             # còn phiếu thứ 2
D = A.DongCheHang; t0 = ton(c, VT)                                                     # phiếu tự chọn cột: cùng luật với file mẫu
tay = A.PhieuCheHang(ten="Packing list.xls", xuat=[D(name="x", sku=" " + VT + " ", sl=1)], nhap=[D(name="Dây thừa mới", sl=2)])
assert A.che_hang(tay)["ok"] and ton(c, VT) == t0
kq = A.che_hang(tay, ap_dung=True)
assert kq["da_ap_dung"] and ton(c, VT) == t0 - 1 and "Packing list.xls" in c.execute("SELECT note FROM docs WHERE id=?", (kq["doc_id"],)).fetchone()[0]
A.huy(kq["doc_id"]); assert ton(c, VT) == t0
assert A.che_hang(A.PhieuCheHang(xuat=[D(name="x", sku=VT, sl=10 ** 6)]), ap_dung=True)["thieu"]
try: A.che_hang(A.PhieuCheHang(ra=[D(name="x", sl=1)])); assert False
except HTTPException as e: assert e.status_code == 400
thieu = nap_che(file_che([(VT, VT, 10 ** 6)], [], []), True)
assert not thieu["ok"] and thieu["thieu"][0]["code"] == VT and not thieu["da_ap_dung"]
# demo: 6 phiếu đúng file thật, dòng CFS - 4 không SKU khớp theo tên, không sinh mã MOI-
c.close()
demo = os.path.join(tempfile.mkdtemp(), "demo.db")
A.current_db.set(demo); A.init(demo); c = A.db()
S.nap_demo(c)
ch = c.execute("SELECT COUNT(*) FROM docs WHERE nhan='Chế hàng'").fetchone()[0]
assert ch == 6 and not c.execute("SELECT 1 FROM items WHERE code LIKE 'MOI-%'").fetchone()
assert ton(c, "XA010913185") == 6 + 2 * 2 - 2 + 24 + 8 + 1                              # CSBB 240-300
for f, ben, xuat, ra, nhap in S.CHE_HANG:                                               # demo nạp lại cả 6 file vẫn đủ hàng
    c.execute("BEGIN IMMEDIATE")
    assert not A.ghi_che_hang(c, {k: [{"name": t, "sku": s, "uom": u, "sl": n} for t, s, u, n in v]
                                  for k, v in (("xuat", xuat), ("ra", ra), ("nhap", nhap))})["thieu"], f
    c.execute("COMMIT")
c.close()
# 35. hiện đúng thứ tự dòng trong Excel, không xếp theo mã
A.current_db.set(os.path.join(tempfile.mkdtemp(), "tt.db")); A.init(A.current_db.get()); c = A.db()
def nap_tt(vt, dm=(), ap=True):
    wb = Workbook(); wb.active.title = "VatTu"; wb.active.append(X.COT_VT)
    for m in vt: wb.active.append([m, "Tên " + m, "cái", 1])
    if dm:
        wb.create_sheet("DinhMuc").append(X.COT_DM)
        for p, ch in dm: wb["DinhMuc"].append([p, None, ch, None, 2])
    b = io.BytesIO(); wb.save(b)
    return asyncio.run(A.excel_nap(UploadFile(io.BytesIO(b.getvalue()), filename="a.xlsx"), ap_dung=ap,
                                   mode="standard", skip_invalid=False))
tt = lambda: [i["code"] for i in A.items()]
assert not nap_tt(["Z9", "10", "A1", "M5"])["xep_lai"] and tt() == ["Z9", "10", "A1", "M5"]
A.add_item(A.Item(code="0TAY", name="thêm tay"))
assert tt()[-1] == "0TAY"                                                    # mã thêm tay nằm cuối
nap_tt(["Z9", "MOI", "10"]); assert tt() == ["Z9", "MOI", "10", "A1", "M5", "0TAY"]      # chen đúng chỗ
nap_tt(["DAU", "Z9"]); assert tt()[:2] == ["DAU", "Z9"]
f = ["M5", "A1", "10", "MOI", "Z9", "DAU"]
x = nap_tt(f, ap=False)                                                      # cùng dữ liệu, chỉ khác thứ tự
assert x["xep_lai"] and not x["ton_sua"] and tt()[0] == "DAU"
nap_tt(f); assert tt() == f + ["0TAY"] and not nap_tt(f, ap=False)["xep_lai"]
nap_tt(["KHAC2", "KHAC1"]); assert tt() == f + ["0TAY", "KHAC2", "KHAC1"]    # file khác nối sau
nap_tt(f, [("BO", "Z9"), ("BO", "10"), ("BO", "M5")])
assert [v["code"] for v in A.bom("BO")["vat_tu"]] == [v["code"] for v in A.bom("BO")["mot_cap"]] == ["Z9", "10", "M5"]
A.add_bom(A.BomLine(parent="BO", child="Z9", qty=7))
assert [v["code"] for v in A.bom("BO")["mot_cap"]] == ["Z9", "10", "M5"]     # sửa số không nhảy dòng
assert nap_tt(f, [("BO", "M5"), ("BO", "Z9"), ("BO", "10")], ap=False)["xep_lai"]
truoc = tt(); b = X.build(c)                                                 # tải về nạp lại: thứ tự giữ nguyên
assert not asyncio.run(A.excel_nap(UploadFile(io.BytesIO(b), filename="b.xlsx"), ap_dung=True,
                                   mode="standard", skip_invalid=False))["xep_lai"] and tt() == truoc
c.execute("ALTER TABLE items RENAME COLUMN stt TO bo"); c.close()            # kho cũ chưa có cột: theo thứ tự đã nạp
A.init(A.current_db.get()); assert tt()[:4] == ["Z9", "10", "A1", "M5"]
print("OK — 36/36 nhóm kiểm thử đạt")
