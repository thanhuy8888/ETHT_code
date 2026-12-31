"""Xuất file Excel định mức và đọc file kho điền về.

File có 2 sheet:
  VatTu   : Mã | Tên | ĐVT | Tồn kho
  DinhMuc : Mã | Tên mã | Thành phần | Tên thành phần | Định mức

Cột "Mã" ở sheet DinhMuc để trống thì hiểu là lặp lại mã của dòng trên —
đúng cách kho đang gõ trong file Excel gốc.

File xuất ra CHÍNH LÀ file mẫu: kho sửa trên dữ liệu thật rồi nạp lại,
không phải gõ lại từ đầu.
"""
import io
import math
import unicodedata

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

XEP = "i.stt IS NULL, i.stt, i.rowid"       # thứ tự dòng trong file đã nạp; mã thêm tay nằm cuối
COT_VT = ["Mã", "Tên", "ĐVT", "Tồn kho"]
COT_DM = ["Mã", "Tên mã", "Thành phần", "Tên thành phần", "Định mức"]
RONG_VT = [14, 34, 10, 12]
RONG_DM = [14, 34, 16, 34, 12]


def _sheet(ws, cols, widths):
    ws.append(cols)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.alignment = Alignment(vertical="center")
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"


def build(c) -> bytes:
    """Xuất toàn bộ danh mục + định mức hiện có ra xlsx."""
    wb = Workbook()
    ws = wb.active
    ws.title = "VatTu"
    _sheet(ws, COT_VT, RONG_VT)
    for r in c.execute(f"""SELECT i.code, i.name, i.uom, COALESCE(t.ton,0) ton
                            FROM items i LEFT JOIN ton t ON t.item=i.code
                           WHERE i.kind='vattu' ORDER BY {XEP}"""):
        ws.append([r["code"], r["name"], r["uom"], r["ton"]])

    ws = wb.create_sheet("DinhMuc")
    _sheet(ws, COT_DM, RONG_DM)
    truoc = None
    for r in c.execute(f"""SELECT b.parent, i.name pname, b.child, ch.name cname, b.qty
                            FROM bom b JOIN items i  ON i.code=b.parent
                                       JOIN items ch ON ch.code=b.child
                           ORDER BY {XEP}, b.rowid"""):
        dau = r["parent"] != truoc
        truoc = r["parent"]
        ws.append([r["parent"] if dau else None, r["pname"] if dau else None,
                   r["child"], r["cname"], r["qty"]])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _txt(v):
    return str(v).strip() if v is not None and str(v).strip() != "" else None


def _header(value):
    text = unicodedata.normalize("NFD", str(value or "").casefold().replace("đ", "d"))
    return "".join(c for c in text if c.isalnum())


_STOCK_COLUMNS = {
    "code": {"ma", "mahang", "mahanghoa", "mavattu", "masanpham", "masp", "mavt", "sku", "ma3m", "mahang3m", "partnumber", "itemcode", "productcode"},
    "name": {"ten", "tenhang", "tenhanghoa", "tenvattu", "tensanpham", "tensp", "tenvt", "mota", "description", "tenhanghoavattu"},
    "uom": {"dvt", "donvi", "donvitinh", "unit", "uom"},
    "ton": {"ton", "tonkho", "slton", "sltonkho", "soluongton", "soluongtonkho",
            "toncuoi", "toncuoiky", "sltoncuoiky", "soluongtoncuoiky", "tonthucte"},
}


def _stock_header(ws):
    for n, row in enumerate(ws.iter_rows(max_row=min(ws.max_row, 30), values_only=True), 1):
        headers = [_header(value) for value in row]
        matches = {key: [i for i, h in enumerate(headers) if h in aliases]
                   for key, aliases in _STOCK_COLUMNS.items()}
        if matches["code"] and matches["ton"]:
            return n, matches
    return None


def _stock_rows(wb, errors):
    # Ưu tiên bảng mẫu. Không tự chọn một kho khi nhiều bảng cùng khớp.
    sheets = [ws for ws in wb.worksheets if _header(ws.title) == "vattu"]
    candidates = sheets or [ws for ws in wb.worksheets
                            if ws.title != "DinhMuc" and ws.sheet_state == "visible"]
    found = [(ws, header) for ws in candidates if (header := _stock_header(ws))]
    if not found:
        if sheets or "DinhMuc" not in wb.sheetnames:
            errors.append("Không tìm thấy cột Mã hàng và Tồn kho trên cùng một dòng "
                          "trong 30 dòng đầu. Có thể dùng mẫu VatTu (Mã, Tên, ĐVT, Tồn kho).")
        return []
    if len(found) != 1:
        errors.append("Có nhiều bảng tồn kho. Chỉ giữ một bảng cần nhập hoặc đặt tên bảng đó là VatTu.")
        return []
    ws, (start, matches) = found[0]
    if any(len(cols) > 1 for cols in matches.values()):
        errors.append(f"{ws.title} dòng {start}: nhiều cột cùng nghĩa. Chỉ giữ một cột cho mỗi trường.")
        return []
    columns = {key: cols[0] for key, cols in matches.items() if cols}
    return _read_materials(ws, start, columns, errors)


def _read_materials(ws, start, columns, errors, end=None, skipped=None):
    rows, seen, conflicts = [], {}, set()
    partial = skipped is not None

    def reject(n, code, reason):
        if partial:
            skipped.append({"dong": n, "code": code, "reason": reason})
            if code:
                conflicts.add(code)
        else:
            errors.append(f"{ws.title} dòng {n}: {reason}")
    for n, row in enumerate(ws.iter_rows(min_row=start + 1, max_row=end,
                                         max_col=max(columns.values()) + 1), start + 1):
        values = {key: _txt(row[i].value) for key, i in columns.items()}
        code, raw = values["code"], values.get("ton")
        if code and isinstance(row[columns["code"]].value, int):
            fmt = row[columns["code"]].number_format
            if fmt and not fmt.strip("0") and len(fmt) <= 30:
                code = code.zfill(len(fmt))
        if any(row[i].data_type == "e" for i in columns.values()):
            reject(n, code, "Ô chứa lỗi Excel, hãy kiểm tra lại công thức")
            continue
        if not code and not raw and not (partial and any(values.values())):
            continue
        if not code:
            reject(n, code, "Thiếu mã hàng")
            continue
        if partial and code.casefold() in {"na", "n/a", "x"}:
            reject(n, code, "Mã giữ chỗ, cần điền SKU thật")
            continue
        ton = None
        if raw is not None:
            try:
                ton = float(raw.replace(",", "."))
                if not math.isfinite(ton):
                    raise ValueError
            except ValueError:
                reject(n, code, f"Tồn kho '{raw}' không phải số hợp lệ")
                continue
        item = {"code": code, "name": values.get("name"), "uom": values.get("uom"), "ton": ton}
        if code in seen:
            first = seen[code]
            if partial and all(first[k] == v for k, v in item.items()):
                skipped.append({"dong": n, "code": code, "reason": f"Trùng dữ liệu dòng {first['dong']}"})
            else:
                reject(n, code, f"Mã '{code}' trùng dòng {first['dong']}, cần đối chiếu")
            continue
        seen[code] = {"dong": n, **item}
    for code, item in seen.items():
        if code in conflicts:
            reject(item["dong"], code, "Giữ nguyên kho vì có dòng cùng mã bị lỗi hoặc khác dữ liệu")
        else:
            rows.append(item)
    if partial:
        skipped.sort(key=lambda entry: entry["dong"])
    return rows


def material_layout(data, sheet=None, header=None):
    """Trả về tên cột và vài giá trị mẫu, không ghi kho."""
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        sheets = [ws.title for ws in wb.worksheets if ws.sheet_state == "visible"]
        if not sheets:
            raise ValueError("Không có sheet hiển thị.")
        if sheet is None:
            sheet = next((s for s in sheets if _header(s) == "vattu"), sheets[0])
        if sheet not in sheets:
            raise ValueError("Không tìm thấy sheet vật tư.")
        ws = wb[sheet]
        if header is None:
            best = -1
            header = 1
            for n, row in enumerate(ws.iter_rows(max_row=50, max_col=200, values_only=True), 1):
                keys = {_header(v) for v in row if v is not None}
                score = sum(bool(keys & aliases) for aliases in _STOCK_COLUMNS.values())
                if keys & _STOCK_COLUMNS["code"]:
                    score += 5
                if score > best:
                    best, header = score, n
        if not 1 <= header <= 10000:
            raise ValueError("Dòng tiêu đề phải từ 1 đến 10000.")
        sample = list(ws.iter_rows(min_row=header, max_row=header + 3,
                                   max_col=min(ws.max_column or 200, 200), values_only=True))
        if not sample:
            raise ValueError("Không đọc được dòng tiêu đề.")
        columns = []
        for i, cells in enumerate(zip(*sample), 1):
            title = _txt(cells[0]) or ""
            example = next((_txt(v) for v in cells[1:] if _txt(v)), "")
            columns.append({"index": i, "letter": get_column_letter(i),
                            "title": title[:100], "example": example[:80]})
        suggested = {}
        for key, aliases in _STOCK_COLUMNS.items():
            matches = [col["index"] for col in columns if _header(col["title"]) in aliases]
            if len(matches) == 1:
                suggested[key] = matches[0]
        return {"sheets": sheets, "sheet": sheet, "header": header,
                "columns": columns, "suggested": suggested}
    finally:
        wb.close()


def parse_materials(data, sheet, header, code, name, uom, ton, end=None, skipped=None):
    """Chế độ vật tư không bao giờ đọc hoặc ghi định mức."""
    errors = []
    wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    try:
        if sheet not in wb.sheetnames or wb[sheet].sheet_state != "visible":
            raise ValueError("Chọn sheet vật tư hợp lệ.")
        ws = wb[sheet]
        if header is None or not 1 <= header <= 10000 or (end is not None and not header < end <= 1048576):
            raise ValueError("Kiểm tra dòng tiêu đề và dòng cuối.")
        if not code or not (name or ton):
            raise ValueError("Chọn cột mã vật tư và ít nhất một cột tên hoặc tồn kho.")
        columns = {key: col - 1 for key, col in
                   (("code", code), ("name", name), ("uom", uom), ("ton", ton)) if col is not None}
        if len(set(columns.values())) != len(columns):
            raise ValueError("Mỗi trường phải dùng một cột khác nhau.")
        if min(columns.values()) < 0 or max(columns.values()) >= min(ws.max_column or 200, 200):
            raise ValueError("Cột đã chọn nằm ngoài bảng.")
        rows = _read_materials(ws, header, columns, errors, end, skipped)
        return rows, [], errors
    finally:
        wb.close()


def parse(data: bytes):
    """Đọc file -> (vat_tu, dinh_muc, loi). Gom HẾT lỗi rồi trả một lần."""
    loi, vat_tu, dinh_muc = [], [], []
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True)
    except Exception as e:
        return [], [], [f"Không đọc được file Excel: {e}"]

    vat_tu = _stock_rows(wb, loi)

    if "DinhMuc" in wb.sheetnames:
        ws = wb["DinhMuc"]
        cha = None
        seen = set()
        for n, row in enumerate(ws.iter_rows(min_row=2, values_only=True), 2):
            row = list(row) + [None] * 5
            if not any(_txt(x) for x in row[:5]):
                continue
            if _txt(row[0]):
                cha = _txt(row[0])
            if not cha:
                loi.append(f"DinhMuc dòng {n}: chưa có mã cha ở cột 'Mã'")
                continue
            child = _txt(row[2])
            if not child:
                loi.append(f"DinhMuc dòng {n}: thiếu cột 'Thành phần'")
                continue
            if child == cha:
                loi.append(f"DinhMuc dòng {n}: '{cha}' không thể chứa chính nó")
                continue
            if (cha, child) in seen:
                loi.append(f"DinhMuc dòng {n}: '{cha}' + '{child}' bị khai hai lần")
                continue
            seen.add((cha, child))
            try:
                qty = float(str(row[4]).replace(",", "."))
            except (TypeError, ValueError):
                loi.append(f"DinhMuc dòng {n}: định mức '{row[4]}' không phải số")
                continue
            if qty <= 0:
                loi.append(f"DinhMuc dòng {n}: định mức phải lớn hơn 0")
                continue
            dinh_muc.append({"dong": n, "parent": cha, "pname": _txt(row[1]),
                             "child": child, "cname": _txt(row[3]), "qty": qty})

    return vat_tu, dinh_muc, loi


# ----------------------------------------------------------------- kiểm kê

COT_KK = ["Mã", "Tên", "ĐVT", "Tồn sổ", "Đếm thực tế"]
RONG_KK = [14, 34, 10, 12, 14]


def build_kiem_ke(c) -> bytes:
    """Phiếu kiểm kê trắng: in ra, đi đếm, điền cột cuối rồi nạp lại."""
    wb = Workbook()
    ws = wb.active
    ws.title = "KiemKe"
    _sheet(ws, COT_KK, RONG_KK)
    for r in c.execute(f"""SELECT i.code, i.name, i.uom, COALESCE(t.ton,0) ton
                            FROM items i LEFT JOIN ton t ON t.item=i.code
                           WHERE i.kind='vattu' ORDER BY {XEP}"""):
        ws.append([r["code"], r["name"], r["uom"], r["ton"], None])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse_kiem_ke(data: bytes):
    """Chỉ lấy dòng có điền 'Đếm thực tế'. Bỏ trống = không đếm = giữ nguyên tồn."""
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True)
    except Exception as e:
        return [], [f"Không đọc được file Excel: {e}"]
    if "KiemKe" not in wb.sheetnames:
        return [], ["Thiếu sheet 'KiemKe'"]
    dem, loi, seen = [], [], set()
    for n, row in enumerate(wb["KiemKe"].iter_rows(min_row=2, values_only=True), 2):
        row = list(row) + [None] * 5
        code = _txt(row[0])
        if not code or _txt(row[4]) is None:
            continue
        if code in seen:
            loi.append(f"KiemKe dòng {n}: '{code}' bị đếm hai lần")
            continue
        seen.add(code)
        try:
            sl = float(str(row[4]).replace(",", "."))
        except ValueError:
            loi.append(f"KiemKe dòng {n}: số đếm '{row[4]}' không phải số")
            continue
        if sl < 0:
            loi.append(f"KiemKe dòng {n}: số đếm không thể âm")
            continue
        dem.append({"dong": n, "code": code, "dem": sl})
    if not dem and not loi:
        loi.append("Chưa điền cột 'Đếm thực tế' ở dòng nào")
    return dem, loi


# -------------------------------------------------------- báo cáo / mua hàng

def bao_cao(c) -> bytes:
    """Tồn kho + toàn bộ lịch sử phiếu, để lưu hoặc gửi kế toán."""
    wb = Workbook()
    ws = wb.active
    ws.title = "TonKho"
    _sheet(ws, ["Mã", "Tên", "ĐVT", "Tồn", "Kho", "Loại thành phẩm"], [18, 34, 10, 12, 22, 36])
    for r in c.execute(f"""SELECT i.*, COALESCE(t.ton,0) ton
                            FROM items i LEFT JOIN ton t ON t.item=i.code
                           ORDER BY i.kind, {XEP}"""):
        ws.append([r["code"], r["name"], r["uom"], r["ton"],
                   "Thành phẩm" if r["kind"] == "ma" else "Nguyên liệu",
                   {"ready": "Thành phẩm bán nguyên trạng", "custom": "Thành phẩm chế theo yêu cầu"}.get(r["category"])])

    ws = wb.create_sheet("LichSuPhieu")
    _sheet(ws, ["Phiếu", "Thời gian", "Loại", "Mã", "Số lượng", "Bên",
                "Đơn hàng", "Người", "Ghi chú", "Đã hoàn bởi"],
           [9, 20, 14, 18, 11, 28, 16, 12, 30, 13])
    for r in c.execute("SELECT * FROM docs ORDER BY id"):
        ws.append([r["id"], r["ts"], r["nhan"] or r["type"], r["item"], r["qty"],
                   r["khach"], r["don_hang"], r["nguoi"], r["note"], r["huy_boi"]])

    ws = wb.create_sheet("XuatTheoThang")
    _sheet(ws, ["Tháng", "Mã", "Tên", "ĐVT", "Số bộ xuất", "Số phiếu"], [10, 18, 34, 10, 12, 10])
    for r in c.execute("""SELECT strftime('%Y-%m', d.ts), d.item, i.name, i.uom, SUM(d.qty), COUNT(*)
                            FROM docs d JOIN items i ON i.code=d.item
                           WHERE d.type='che' AND d.huy_boi IS NULL
                           GROUP BY 1, d.item ORDER BY 1 DESC, 5 DESC"""):
        ws.append(list(r))

    ws = wb.create_sheet("ChiTietPhieu")
    _sheet(ws, ["Phiếu", "Thời gian", "Vật tư", "Tên", "ĐVT", "Phát sinh"],
           [9, 20, 14, 34, 10, 12])
    for r in c.execute("""SELECT m.doc_id, d.ts, m.item, i.name, i.uom, m.qty
                            FROM moves m JOIN docs d ON d.id=m.doc_id
                                         JOIN items i ON i.code=m.item
                           ORDER BY m.doc_id, m.id"""):
        ws.append(list(r))

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def mua_hang(ke_hoach, vat_tu) -> bytes:
    """Đề nghị mua: phần tồn kho không gánh nổi kế hoạch."""
    wb = Workbook()
    ws = wb.active
    ws.title = "DeNghiMua"
    _sheet(ws, ["Mã", "Tên vật tư", "ĐVT", "Cần dùng", "Tồn kho", "Cần mua"],
           [14, 34, 10, 12, 12, 12])
    for v in vat_tu:
        thieu = v["can_dung"] - v["ton"]
        if thieu > 0:
            ws.append([v["code"], v["name"], v["uom"], v["can_dung"], v["ton"], round(thieu, 6)])

    ws = wb.create_sheet("KeHoach")
    _sheet(ws, ["Mã cần chế", "Số lượng"], [16, 12])
    for k in ke_hoach:
        ws.append([k["ma"], k["sl"]])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def bang_che(ma, rows, ben=None, note=None) -> bytes:
    """Bảng chế theo đúng file kho: mỗi mã 3 cột (định mức 1 bộ, số bộ, tổng),
    cuối bảng là Xuất kho (lấy thêm) và Nhập kho (trả lại), có công thức Excel.
    ma = [(code, name, so_bo)], mã đầu là hàng gốc đem tháo."""
    from openpyxl.styles import Border, PatternFill, Side
    wb = Workbook()
    ws = wb.active
    ws.title = "BANG CHE"
    mau = ["FFF2CC"] + ["DDEBF7", "E2EFDA", "FCE4D6", "EDE7F6"][:len(ma) - 1]
    n = 4 + 3 * len(ma)                       # cột cuối của khối mã
    xc, nc, tc = n + 1, n + 2, n + 3
    ws.cell(1, 5, "HÀNG XUẤT CHẾ (tháo ra)")
    ws.merge_cells(start_row=1, start_column=5, end_row=1, end_column=7)
    ws.cell(1, 8, "HÀNG CHẾ RA")
    ws.merge_cells(start_row=1, start_column=8, end_row=1, end_column=n)
    ws.cell(1, xc, "KHO")
    ws.merge_cells(start_row=1, start_column=xc, end_row=1, end_column=tc)
    head = ["STT", "MÔ TẢ", "ĐƠN VỊ", "MÃ VẬT TƯ"]
    for code, name, _ in ma:
        head += [code, "Số bộ", "Tổng " + code]
    ws.append(head + ["Xuất kho (lấy thêm)", "Nhập kho (trả lại)", "Tồn kho"])
    for i, r in enumerate(rows, 1):
        row = i + 2
        vals = [i, r["name"], r["uom"], r["code"]]
        for j, (_, _, sl) in enumerate(ma):
            col = 5 + 3 * j
            a, b = get_column_letter(col), get_column_letter(col + 1)
            vals += [r["dm"][j] or None, sl, f"={a}{row}*{b}{row}"]
        goc = f"{get_column_letter(7)}{row}"
        ra = "+".join(f"{get_column_letter(7 + 3 * j)}{row}" for j in range(1, len(ma)))
        vals += [f"=MAX({ra}-{goc},0)", f"=MAX({goc}-({ra}),0)", r["ton"]]
        ws.append(vals)
    last = len(rows) + 2
    fill = lambda h: PatternFill("solid", fgColor=h)
    thin = Side(style="thin", color="BFBFBF")
    for row in ws.iter_rows(min_row=1, max_row=last, max_col=tc):
        for c in row:
            c.border = Border(left=thin, right=thin, top=thin, bottom=thin)
            if c.row > 2 and c.column >= 5:
                c.number_format = "#,##0.###;-#,##0.###;;@"   # ô 0 để trống như file kho
            if c.row <= 2:
                c.font = Font(bold=True, color="FFFFFF" if c.row == 1 else "000000")
                c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            if c.column >= 5 and c.column <= n:
                c.fill = fill(mau[(c.column - 5) // 3]) if c.row > 1 else fill("10442C")
            elif c.column == xc and c.row > 1:
                c.fill = fill("F8CBAD")
                c.font = Font(bold=True, color="C00000")
            elif c.column == nc and c.row > 1:
                c.fill = fill("C6EFCE")
                c.font = Font(bold=True, color="006100")
            elif c.row == 1:
                c.fill = fill("10442C")
            elif c.row == 2:
                c.fill = fill("F2F2F2")
    for i, w in enumerate([5, 40, 8, 16] + [12, 7, 12] * len(ma) + [12, 12, 9], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.row_dimensions[2].height = 45
    ws.freeze_panes = "E3"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    tom = "Tháo %g %s → chế ra %s" % (ma[0][2], ma[0][0], " + ".join("%g %s" % (q, k) for k, _, q in ma[1:]))
    ws.cell(last + 2, 2, tom).font = Font(bold=True)
    if ben:
        ws.cell(last + 3, 2, "Bên: " + ben)
    if note:
        ws.cell(last + 4, 2, "Ghi chú: " + note)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ------------------------------------------------- phiếu chế hàng (mẫu kho gửi)
# STT | MÔ TẢ | SKU | ĐƠN VỊ | Tồn kho | Số lượng cần, chia 3 khúc theo dòng tiêu đề:
# Hàng xuất chế (lấy ra khỏi kho) · Hàng cần xuất (giao đi) · Hàng nhập lại.
# Kho hay đổi tên sheet, chèn cột, viết hoa: tìm khúc ở mọi sheet, tìm cột theo tiêu đề.
KHUC_CHE = {"xuatche": "xuat", "canxuat": "ra", "nhaplai": "nhap"}
_COT_CHE = {"name": _STOCK_COLUMNS["name"], "sku": _STOCK_COLUMNS["code"], "uom": _STOCK_COLUMNS["uom"],
            "sl": {"soluongcan", "slcan", "soluong", "sl", "quantity", "qty"}}


def _khuc_che(row):
    """Dòng tiêu đề khúc chỉ có tên khúc (cùng lắm thêm số thứ tự), không phải dòng hàng."""
    o = [_header(v) for v in row if _txt(v)]
    thay = [k for x in o for tu, k in KHUC_CHE.items() if tu in x]
    return thay[0] if len(thay) == 1 and len(o) <= 2 else None


def _cot_che(rows):
    """-> {name, sku, uom, sl: số cột}. Không thấy dòng tiêu đề thì theo vị trí của mẫu."""
    for row in rows[:30]:
        o = [_header(v) for v in row]
        cot = {k: next((i for i, x in enumerate(o) if x in ten), None) for k, ten in _COT_CHE.items()}
        if cot["name"] is not None and cot["sl"] is not None:
            return cot
    return {"name": 1, "sku": 2, "uom": 3, "sl": 5}


def _so(v):
    try:
        x = float(str(v).strip().replace(",", "."))
        return x if math.isfinite(x) else None
    except ValueError:
        return None


def _doc_bang(data):
    """Mọi file Excel (.xlsx, .xlsm, .xls đời cũ) -> [(tên sheet, các dòng)], bỏ sheet ẩn."""
    if data[:4] == b"\xd0\xcf\x11\xe0":              # .xls 97-2003
        import xlrd
        wb = xlrd.open_workbook(file_contents=data)
        return [(s.name, [tuple(None if c.ctype in (0, 5, 6) else c.value for c in s.row(n)) for n in range(s.nrows)])
                for s in wb.sheets() if s.visibility == 0]
    wb = load_workbook(io.BytesIO(data), data_only=True)
    return [(ws.title, list(ws.iter_rows(values_only=True))) for ws in wb.worksheets if ws.sheet_state == "visible"]


def _o(v):
    """Ô -> chữ. SKU dạng số 78801899820.0 (hay gặp ở .xls và ô công thức) -> 78801899820."""
    return _txt(int(v) if isinstance(v, float) and v.is_integer() else v)


def parse_che_hang(data: bytes, sheet=None):
    """-> ({xuat, ra, nhap: [{dong, name, sku, uom, sl}]}, loi, các sheet có phiếu).
    File có nhiều phiếu thì đọc `sheet`, không chọn thì phiếu đầu tiên."""
    try:
        bang = _doc_bang(data)
    except Exception as e:
        return {}, [f"Không đọc được file Excel: {e}"], []
    # bảng chế nhiều cột cũng có ô 'hàng xuất chế': phải có thêm khúc khác ở dòng riêng mới là phiếu
    co_phieu = {ten: rows for ten, rows in bang if len(k := {_khuc_che(r) for r in rows} - {None}) > 1 and "xuat" in k}
    if not co_phieu:
        return {}, [], []
    rows = co_phieu.get(sheet) or next(iter(co_phieu.values()))
    cot = _cot_che(rows)
    phieu, loi, khuc = {"xuat": [], "ra": [], "nhap": []}, [], None
    for n, row in enumerate(rows, 1):
        if k := _khuc_che(row):
            khuc = k
            continue
        o = {k: _o(row[i]) if i is not None and i < len(row) else None for k, i in cot.items()}
        ten = " ".join(o["name"].split()) if o["name"] else None
        if not khuc or not ten:
            continue
        sl = _so(o["sl"])
        if sl is None:
            loi.append(f"Dòng {n}: số lượng '{o['sl'] or ''}' của '{ten}' không phải số")
            continue
        if sl <= 0:
            loi.append(f"Dòng {n}: số lượng của '{ten}' phải lớn hơn 0")
            continue
        phieu[khuc].append({"dong": n, "name": ten, "sku": o["sku"], "uom": o["uom"] or "cái", "sl": sl})
    if not phieu["xuat"] and not loi:
        loi.append("Khúc 'Hàng xuất chế' chưa có dòng hàng nào")
    return phieu, loi, list(co_phieu)


# file dạng khác: trả nguyên bảng để người dùng tự chọn cột và loại dòng
_DOAN_COT = {"name": ("mota", "tenhang", "tenvattu", "tensanpham", "description", "diengiai", "itemname", "productname", "ten"),
             "sku": ("sku", "mahang", "mavattu", "masanpham", "mavt", "masp", "partno", "itemno", "code", "ma", *_STOCK_COLUMNS["code"]),
             "uom": ("dvt", "donvi", "unit", "uom"),
             "sl": ("xuatkho", "soluongcan", "slcan", "soluong", "quantity", "qty", "sl"),
             "nhap": ("nhapkho", "nhaplai")}
MAX_DONG, MAX_COT = 1000, 60


def bang_tho(data: bytes, sheet=None):
    """-> {sheets, sheet, rows, cot (đoán), vai (khúc của từng dòng), bo (bộ thành phẩm đọc từ tiêu đề)}."""
    bang = {ten: rows for ten, rows in _doc_bang(data) if any(_txt(v) for r in rows for v in r)}
    if not bang:
        raise ValueError("File không có sheet nào có dữ liệu.")
    ten = sheet if sheet in bang else next(iter(bang))
    goc = bang[ten]
    rows = [[" ".join((_o(v) or "").split())[:300] for v in r[:MAX_COT]] for r in goc[:MAX_DONG]]
    rong = max(map(len, rows))
    rows = [r + [""] * (rong - len(r)) for r in rows]

    def doan(r):
        o, cot = [_header(v) for v in r], {}
        for k, tu in _DOAN_COT.items():                 # khớp cả ô trước, rồi khớp đầu ô
            for hop in (str.__eq__, str.startswith):
                i = next((i for t in tu for i, x in enumerate(o) if x and hop(x, t) and i not in cot.values()), None)
                if i is not None:
                    cot[k] = i
                    break
        return cot
    dau = max(range(min(len(rows), 30)), key=lambda n: (len(doan(rows[n])), -n))
    cot = doan(rows[dau]) if len(doan(rows[dau])) > 1 else {}
    vai, khuc = [], None
    for r in rows:
        khuc = _khuc_che(r) or khuc
        vai.append(khuc)
    # bảng chế nhiều cột: '<mã bộ> | số thùng | tổng <mã bộ>' lặp lại, bộ đầu tháo ra, các bộ sau giao đi
    bo, h = [], [_header(v) for v in rows[dau]]
    for i in range(rong - 2):
        if h[i] and h[i + 1].startswith(("sothung", "sobo")) and h[i + 2].startswith("tong"):
            sl = next((x for r in rows[dau + 1:] if (x := _so(r[i + 1]))), None)
            bo.append({"vai": "ra" if bo else "xuat", "name": rows[dau][i], "sl": sl})
    if bo:                                              # cột xuất kho của bảng này luôn là trừ kho
        vai = ["xuat"] * len(rows)
    return {"sheets": list(bang), "sheet": ten, "rows": rows, "dau": dau, "cot": cot, "vai": vai, "bo": bo,
            "cat": max(0, len(goc) - MAX_DONG)}
