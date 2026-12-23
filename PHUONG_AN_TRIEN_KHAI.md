# Phương án triển khai — Phần mềm quản lý vật tư / chế mã (ETHT)

## 1. Đọc lại đề bài

File `Copy of ý tưởng lm chuyển đổi kho etht.xlsx` (sheet `Sheet2`) mô tả:

| Vùng | Nội dung |
|---|---|
| Cột A–B | Mã sản phẩm → danh sách vật tư. Mã 1 = x1..x5, Mã 2 = y1..y7, Mã 3 = z1..z3 |
| Cột D | Tổng hợp theo vật tư: `Vật tư 1 = x1+y1+z1` (ghi chú: *"là những sản phẩm giống nhau"*) |
| Cột G–H | Mã sản phẩm cần chế: Mã A = a1..a4 |
| D20 | Yêu cầu nghiệp vụ |

Quy ra 3 chức năng cốt lõi:

1. **Tra cấu tạo mã** — nhập 1 mã, hiện đủ vật tư bên trong.
2. **Tổng hợp vật tư** — bóc nhiều mã cùng lúc, cộng dồn vật tư trùng nhau (cột D).
3. **Xuất chế mã** — nhập mã chế + số lượng → tự liệt kê vật tư cần → **tự trừ tồn kho**.

→ Đây là bài toán **BOM (định mức vật tư) + sổ kho**. Không phải bài toán mới, có mẫu chuẩn.

## 2. Nhận định trước khi làm

- **x1, y1, z1 là CÙNG một vật tư.** Nên phải có **danh mục vật tư dùng chung** (mã vật tư duy nhất), các mã sản phẩm chỉ tham chiếu tới. Nếu mỗi mã giữ danh sách tên vật tư riêng thì cột "Tổng" sẽ sai ngay khi có người gõ lệch tên.
- **"Mã chế" không cần kiểu dữ liệu riêng.** Mã 1 và Mã A đều là "thứ có công thức". Dùng 1 bảng duy nhất → tự động hỗ trợ **mã lồng mã** (Mã A chứa Mã 1) mà không viết thêm code.
- **Không dùng Excel/Google Sheet.** Sheet làm được mục 1–2 bằng SUMIF, nhưng không làm được mục 3 an toàn: trừ tồn tự động cần *giao dịch nguyên khối + lịch sử + hoàn phiếu*. Một người sửa tay 1 ô là lệch kho không ai truy được.
- **Tồn kho = tổng sổ phát sinh, không phải 1 con số bị ghi đè.** Mỗi lần xuất/nhập ghi 1 dòng. Tồn là phép SUM. Được 3 thứ miễn phí: lịch sử đầy đủ, hoàn phiếu (ghi dòng ngược), và không bao giờ mất dấu khi sai.

## 3. Kiến trúc — tối giản

```
D:\ETHT_code\
  kho.db          SQLite (1 file, backup = copy file)
  app.py          FastAPI, ~200 dòng
  index.html      1 trang, vanilla JS + fetch, KHÔNG build, KHÔNG npm
  import_excel.py chạy 1 lần, nạp dữ liệu từ Excel
  test_app.py     kiểm thử bằng assert
```

Chạy: `uvicorn app:app` → mở `http://localhost:8000`. Nhiều máy trong LAN dùng chung: đổi thành `--host 0.0.0.0`.

Lý do chọn: SQLite + Python đã có sẵn trên máy (Python 3.12.3, SQLite 3.45.1, FastAPI đã cài). Không thêm server DB, không Docker, không framework frontend.

## 4. Cấu trúc dữ liệu

```sql
-- Vật tư, mã sản phẩm, mã chế dùng CHUNG một bảng
CREATE TABLE items (
  code   TEXT PRIMARY KEY,              -- 'VT001', 'MA1', 'MA_A'
  name   TEXT NOT NULL,
  uom    TEXT NOT NULL DEFAULT 'cái',   -- đơn vị tính
  kind   TEXT NOT NULL CHECK(kind IN ('vattu','ma')),  -- chỉ dùng để lọc trên UI
  active INTEGER NOT NULL DEFAULT 1
);

-- Định mức: mã nào gồm những gì, bao nhiêu
CREATE TABLE bom (
  parent TEXT NOT NULL REFERENCES items(code),
  child  TEXT NOT NULL REFERENCES items(code),
  qty    REAL NOT NULL CHECK(qty > 0),
  PRIMARY KEY (parent, child)
);

-- Phiếu
CREATE TABLE docs (
  id    INTEGER PRIMARY KEY,
  ts    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  type  TEXT NOT NULL,          -- 'che' | 'nhap' | 'dieuchinh' | 'huy'
  item  TEXT, qty REAL,         -- mã chế + số lượng (với phiếu chế)
  nguoi TEXT, note TEXT,
  huy_boi INTEGER REFERENCES docs(id)
);

-- Sổ kho, chỉ ghi thêm, không sửa, không xoá
CREATE TABLE moves (
  id     INTEGER PRIMARY KEY,
  doc_id INTEGER NOT NULL REFERENCES docs(id),
  item   TEXT NOT NULL REFERENCES items(code),
  qty    REAL NOT NULL           -- dương = nhập, âm = xuất
);
CREATE INDEX idx_moves_item ON moves(item);

CREATE VIEW ton AS SELECT item, SUM(qty) AS ton FROM moves GROUP BY item;
```

**Toàn bộ "động cơ" bóc mã là 1 câu SQL** (recursive CTE), không cần code xử lý cây:

```sql
WITH RECURSIVE no(code, qty, cap) AS (
  SELECT :ma, :sl, 0
  UNION ALL
  SELECT b.child, no.qty * b.qty, no.cap + 1
    FROM no JOIN bom b ON b.parent = no.code
   WHERE no.cap < 10                        -- chặn công thức lặp vòng
)
SELECT n.code, i.name, i.uom, SUM(n.qty) AS can_dung, COALESCE(t.ton, 0) AS ton
  FROM no n JOIN items i ON i.code = n.code
  LEFT JOIN ton t ON t.item = n.code
 WHERE n.code NOT IN (SELECT parent FROM bom)   -- chỉ lấy lá = vật tư thật
 GROUP BY n.code;
```

Cột "Tổng" trong Excel = đúng câu trên với nhiều mã đầu vào. Một engine, cả 3 chức năng.

## 5. API — 7 endpoint

| Method | Đường dẫn | Việc |
|---|---|---|
| GET | `/items?kind=vattu` | danh mục vật tư / danh mục mã |
| GET | `/bom/{ma}` | cấu tạo 1 mã: 1 cấp + bóc phẳng |
| POST | `/explode` | body `[{ma, sl}...]` → tổng hợp vật tư, tồn, **thiếu bao nhiêu** |
| POST | `/che` | body `{ma, sl, note}` → kiểm tra đủ → ghi phiếu + trừ tồn |
| POST | `/nhap` | nhập kho |
| POST | `/docs/{id}/huy` | hoàn phiếu (ghi dòng kho ngược dấu) |
| GET | `/docs` | lịch sử phiếu, tra cứu |

`POST /che` là chỗ duy nhất phải làm cẩn thận:
```
BEGIN IMMEDIATE
  nổ BOM → danh sách vật tư cần
  so với tồn → nếu thiếu: ROLLBACK, trả 409 + danh sách thiếu (không trừ gì cả)
  INSERT docs; INSERT moves (qty âm)
COMMIT
```
Toàn bộ trong 1 transaction → không bao giờ trừ nửa vời. Không đủ tồn thì **chặn**, không cho tồn âm.

## 6. Giao diện — 7 màn hình

1. **Tra mã** — gõ mã → bảng vật tư (tên, ĐVT, định mức, tồn). Dùng cho yêu cầu "bóc mã ra xem có gì".
2. **Tổng hợp** — chọn nhiều mã + số lượng → bảng tổng vật tư, tô đỏ dòng thiếu. Đúng cột D của Excel.
3. **Chế mã** — gõ mã chế + số lượng → xem trước vật tư sẽ trừ → nút **Xác nhận chế** → trừ kho, in phiếu.
4. **Kho & phiếu** — tồn hiện tại, nhập kho, danh sách phiếu, nút hoàn phiếu, xuất Excel báo cáo.
5. **Định mức** — sửa định mức từng mã, thêm vật tư / mã mới.
6. **Kiểm kê** — tải phiếu đếm, nạp lại, xem lệch, chốt.
7. **Excel** — nạp định mức hàng loạt.

Có xem trước trước khi trừ: người dùng thấy sẽ trừ gì rồi mới bấm. Không trừ ngầm.

## 7. Giai đoạn triển khai

| GĐ | Nội dung | Kết quả kiểm được | Ước lượng |
|---|---|---|---|
| **0** | Chuẩn hoá dữ liệu: gộp x/y/z trùng thành danh mục vật tư duy nhất, gán mã, nhập định mức từng mã | **đã xong phần công cụ** — tab Excel tải/nạp hàng loạt; còn lại là công nhập liệu của kho | 0.5–1 ngày (cần người của kho xác nhận số) |
| **1** | DB + câu nổ BOM + màn "Tra mã" và "Tổng hợp" | đáp ứng yêu cầu 1 & 2, dùng được ngay dù chưa có trừ kho | 1 ngày |
| **2** | Sổ kho, `POST /che`, màn "Chế mã", hoàn phiếu | đáp ứng yêu cầu 3 — trọn đề bài | 1–1.5 ngày |
| **3** | Nhập kho, tháo mã, kiểm kê, đề nghị mua, xuất Excel báo cáo | **đã xong** | — |
| **4** *(chỉ làm khi cần)* | Đăng nhập + phân quyền, giá vốn / FIFO, lô - hạn dùng | — | **chưa làm, cố ý** |

Dùng được thật từ cuối GĐ2. GĐ0 là đường găng: không có định mức đúng thì phần mềm chạy đúng vẫn ra số sai.

## 8. Kiểm thử

Một file `test_app.py`, chạy bằng `python test_app.py`, không framework:
- nổ Mã 1 ra đúng x1..x5 với số lượng đúng
- bóc Mã 1 + Mã 2 + Mã 3 → vật tư 1 = x1+y1+z1 (đúng cột D của Excel)
- chế Mã A khi đủ tồn → tồn giảm đúng định mức
- chế Mã A khi thiếu 1 vật tư → bị chặn, **tồn không đổi dòng nào**
- hoàn phiếu → tồn về đúng như trước
- thêm BOM lặp vòng (A chứa B, B chứa A) → bị chặn

## 9. Những điểm cố tình làm gọn (và khi nào nâng)

- Tồn = `SUM(moves)` mỗi lần truy vấn. Dưới ~100k dòng kho là tức thì. Khi chậm mới thêm cột tồn đã chốt theo kỳ.
- Không phân quyền, không đăng nhập ở GĐ1–3; chỉ ghi tên người vào phiếu. Thêm khi dùng nhiều máy chung.
- Không FIFO/giá vốn/lô-hạn. Đề bài chỉ hỏi số lượng. Thêm khi cần tính giá thành.
- SQLite 1 file: 1 người ghi tại 1 thời điểm. Đủ cho 1 kho. Chuyển Postgres nếu có nhiều điểm ghi đồng thời.

## 10. Cần xác nhận trước khi code

1. **Số lượng định mức:** Excel chỉ liệt kê *tên* vật tư (x1, x2...), chưa có số lượng. Mỗi mã cần **mấy cái** mỗi vật tư? (tạm mặc định 1, nhưng phải nhập đúng ở GĐ0)
2. **Mã lồng mã:** Mã chế A có chứa mã sản phẩm khác (Mã 1, Mã 2) hay chỉ chứa vật tư rời?
3. **"Bóc mã"** là chỉ *xem* thành phần, hay là *tháo mã thật* và trả vật tư về kho (tăng tồn)? Nếu tháo thật thì cần thêm phiếu tháo — vẫn dùng chung sổ kho, không phát sinh kiến trúc.
4. **Tồn kho hiện tại** đang ở đâu? Có file Excel tồn để nạp lần đầu không?
5. **Dùng ở đâu:** 1 máy tính của kho, hay nhiều máy trong mạng nội bộ?
6. **Mã chế có nhiều phiên bản không** (cùng Mã A nhưng khách yêu cầu khác nhau)? Nếu có thì định mức cần ngày hiệu lực.

---

## 11. Đã dựng xong — cách chạy

```
python seed.py                             # nạp lại dữ liệu fake (xoá sạch rồi nạp)
python -m uvicorn app:app --port 8077      # mở http://localhost:8077
python test_app.py                         # 11 nhóm kiểm thử
```

Dùng chung trong mạng nội bộ: thêm `--host 0.0.0.0`, các máy khác vào `http://<ip-máy-chủ>:8077`.
Sao lưu: copy file `kho.db`.

File:

| File | Việc |
|---|---|
| `app.py` | schema + câu nổ BOM + 19 endpoint |
| `excel_io.py` | xuất file định mức, đọc file kho điền về |
| `index.html` | toàn bộ giao diện, 1 file, không build, không npm |
| `seed.py` | dữ liệu fake theo đúng sơ đồ Excel |
| `test_app.py` | kiểm thử bằng assert, không framework |
| `kho.db` | dữ liệu (SQLite, tự tạo) |

Dữ liệu fake: 8 vật tư, 5 mã (MA1/MA2/MA3 theo Mã 1/2/3 của Excel, MA_A là mã chế,
MA_B là mã chế **lồng mã** để kiểm chứng nổ nhiều cấp). VT008 để tồn = 1 để thấy
trường hợp thiếu hàng. Số lượng định mức là bịa — mục 10 câu 1 vẫn cần kho xác nhận.

## 12. Nạp định mức hàng loạt bằng Excel (tab "Excel")

Quy trình 3 bước, không phải gõ lại từ đầu:

1. **Tải file Excel** — file xuất ra *chính là file mẫu*, đã có sẵn toàn bộ danh mục và
   định mức hiện tại. Kho sửa trên đó.
2. **Kiểm tra** — xem trước đúng những gì sẽ đổi: thêm mới, sửa định mức, xoá dòng,
   chỉnh tồn. **Chưa ghi gì vào kho.**
3. **Áp dụng** — ghi thật, trong 1 transaction.

Hai sheet:

| Sheet | Cột |
|---|---|
| `VatTu` | Mã · Tên · ĐVT · Tồn kho |
| `DinhMuc` | Mã · Tên mã · Thành phần · Tên thành phần · Định mức |

Quy ước:
- Cột **Mã** ở sheet `DinhMuc` để trống = lặp lại mã dòng trên — đúng cách kho đang gõ
  trong file Excel gốc (Mã 1 ở A2 rồi các dòng dưới bỏ trắng).
- Mã nào xuất hiện trong file thì định mức của mã đó bị **thay nguyên cụm**: xoá dòng
  khỏi file = xoá khỏi định mức. Mã không có trong file thì không đụng tới.
- Vật tư / mã chưa có trong danh mục sẽ được **tạo mới** theo tên trong file.
- Cột **Tồn kho** điền số thì tồn được chỉnh về đúng số đó bằng một **phiếu điều chỉnh**
  (ghi chênh lệch vào sổ, không ghi đè) — để trống thì giữ nguyên tồn.

Hai điểm đáng chú ý về cách làm:

- **Xem trước chạy đúng code của áp dụng**, chỉ khác là kết thúc bằng `ROLLBACK`.
  Nên bảng xem trước không bao giờ lệch với kết quả thật.
- **Lỗi được gom hết rồi trả một lần** (kèm số dòng), không dừng ở lỗi đầu tiên —
  nhập liệu hàng loạt mà sửa từng lỗi một thì mất cả buổi.

## 13. Kiểm kê (tab "Kiểm kê")

Tải phiếu kiểm kê → đi đếm → điền cột **Đếm thực tế** → nạp lại → xem lệch → chốt.

- Dòng **bỏ trống** cột *Đếm thực tế* = chưa đếm = **tồn giữ nguyên**. Kiểm kê từng phần
  được, không bắt đếm cả kho một lượt.
- Chốt xong ghi **một phiếu điều chỉnh** mang đúng phần chênh lệch. Sổ cũ không bị sửa,
  vẫn truy được ai đếm, đếm ngày nào, lệch bao nhiêu.
- Vật tư lạ không có trong danh mục → chặn cả file, không nạp nửa vời.

## 14. Tháo mã (tab "Chế mã", chọn thao tác "Tháo mã")

Trả lời câu hỏi số 3 ở mục 10: tháo một mã đã lắp, vật tư quay lại kho. Ngược chiều
hoàn toàn với chế mã, dùng chung sổ kho và cũng hoàn phiếu được. Không cần kiểm tra
tồn vì chỉ cộng vào.

## 15. Đề nghị mua (tab "Tổng hợp", nút "Xuất Excel đề nghị mua")

Liệt kê kế hoạch cần chế (nhiều mã, mỗi mã một số lượng) → xuất Excel 2 sheet:
`DeNghiMua` (chỉ phần tồn kho không gánh nổi: cần dùng − tồn) và `KeHoach` (kế hoạch
đã dùng để tính). Đưa thẳng cho bộ phận mua hàng.

## 16. Báo cáo (tab "Kho & phiếu", nút "Xuất Excel báo cáo")

Một file 3 sheet: `TonKho`, `LichSuPhieu`, `ChiTietPhieu` — đủ để kế toán đối chiếu
từng dòng phát sinh về tới phiếu gốc.

## 17. Những gì CÒN LẠI chưa làm, và vì sao

| Chưa làm | Khi nào nên làm |
|---|---|
| Đăng nhập, phân quyền | Khi dùng nhiều máy và cần biết chắc ai làm gì. Hiện chỉ ghi tên người vào phiếu, ai mở được web là sửa được kho. |
| Giá vốn, FIFO, tính giá thành mã chế | Khi cần biết chế một mã hết bao nhiêu tiền, không chỉ bao nhiêu cái. |
| Lô / hạn sử dụng / vị trí kệ | Khi vật tư có hạn dùng hoặc kho đủ lớn để cần tìm chỗ để. |
| Đặt hàng (theo dõi đơn mua đã đặt, hàng về) | Khi muốn biết "đã đặt rồi, đang về" chứ không chỉ "đang thiếu". |

Ba cái đầu đều cần quyết định nghiệp vụ trước khi code, không phải việc thêm màn hình.

## 18. Phiếu gắn khách hàng / đơn hàng

Phiếu chế và phiếu tháo có cột **Khách hàng** và **Đơn hàng** riêng, không nhét chung
vào ghi chú. Ô khách hàng tự gợi ý những khách đã nhập trước đó, nên không bị mỗi
người gõ một kiểu. Hoàn phiếu thì phiếu hoàn mang theo khách hàng của phiếu gốc.
Hai cột này có trong sheet `LichSuPhieu` của báo cáo Excel.

Chưa làm danh mục khách hàng riêng: khi nào cần lọc doanh số / vật tư theo khách thì
mới tách bảng, còn giờ ô gợi ý là đủ.

## 19. Phân tầng vật tư — suy từ dữ liệu, không từ cách đặt mã

Giao diện tự gắn nhãn cho từng mã:

| Nhãn | Nghĩa | Cách suy |
|---|---|---|
| **Vật tư** | thứ mua về, không chế từ gì | không có định mức |
| **Bán thành phẩm** | cụm / tủ được dùng làm thành phần của mã khác | có định mức **và** bị mã khác dùng |
| **Thành phẩm** | thứ bán ra, không nằm trong mã nào | có định mức **và** không ai dùng |

Suy từ bảng định mức chứ không từ tiền tố `VT-` / `CUM-` / `TU-`, nên kho đặt mã kiểu
gì nhãn vẫn đúng, và một tủ chuẩn tự chuyển thành "bán thành phẩm" ngay khi có mã chế
nào gọi tới nó.

## 20. Deploy lên Vercel — CHỈ ĐỂ DEMO

```powershell
vercel login
vercel deploy --prod
```
(cần `uv` trong PATH: `pip install uv`)

File cấu hình: `vercel.json` (route toàn bộ về `app.py`) + `requirements.txt`.

### Giới hạn phải biết

Vercel chạy serverless: **ổ đĩa chỉ đọc, trừ `/tmp`**, và `/tmp` mất khi máy chủ thu hồi
instance. Nên bản trên Vercel:

- Để DB ở `/tmp/kho.db`, instance mới thì **tự nạp lại dữ liệu demo**.
- Ghi được bình thường trong lúc đang dùng, nhưng **dữ liệu không bền** — vắng người
  dùng một lúc là quay về dữ liệu mẫu.
- Nhiều người vào cùng lúc có thể rơi vào các instance khác nhau → **thấy số liệu khác nhau**.
- **Không có đăng nhập**: ai có link là sửa được kho.

Giao diện tự hiện băng cảnh báo màu cam khi không chạy ở localhost.

### Muốn dùng thật thì phải đổi gì

Thay SQLite bằng Postgres (Vercel Postgres / Neon / Supabase). Phần lớn code giữ nguyên
vì Postgres cũng có `WITH RECURSIVE` — chỗ phải sửa là `datetime('now')`,
`INSERT OR REPLACE`, và `BEGIN IMMEDIATE`. Ước lượng nửa ngày. Kèm theo đó mới nên làm
đăng nhập (mục 17), vì public mà không khoá thì không dùng thật được.

**Hoặc** đơn giản hơn nhiều: chạy trên một máy trong công ty (`--host 0.0.0.0`), giữ
nguyên SQLite. Kho dùng trong mạng nội bộ thì cách này vừa rẻ vừa bền, backup = copy
một file.

## 20. Lưu dữ liệu thật trên Vercel bằng Turso

Trên Vercel chỉ có thư mục tạm `/tmp`, bị xoá mỗi lần deploy hoặc khi máy chủ khởi động lại. Khi chưa có Turso, web chỉ chạy bản demo dùng chung. `turso_sync.py` giữ mọi file SQLite (danh bạ tài khoản và mỗi kho một file) trên Turso:

1. Mỗi request kéo về những file mà Turso có bản mới hơn.
2. App chạy trên file SQLite cục bộ như bình thường.
3. Request xong thì đẩy lên những file vừa đổi, gộp trong một transaction. Nếu máy khác vừa ghi trước, request trả 409 và người dùng thao tác lại.

**Cài đặt (một lần):**
1. Tạo tài khoản ở turso.tech, rồi tạo một database (ví dụ `kho-etht`, chọn vùng Singapore cho gần Việt Nam).
2. Lấy URL database (dạng `libsql://kho-etht-<org>.turso.io`) và tạo một token (Turso dashboard → database → Create token, quyền Read & Write).
3. Vào Vercel → project → Settings → Environment Variables, thêm `TURSO_DATABASE_URL` và `TURSO_AUTH_TOKEN` cho môi trường Production, rồi Redeploy.

Sau khi cấu hình, web tắt bản demo: người dùng đăng ký tài khoản thật, tạo kho, mời thành viên và phân quyền. Dữ liệu còn nguyên qua các lần deploy.

Kiểm thử: `python test_turso.py` chạy một máy chủ giả lập Turso và hai bản app. Đăng ký ở máy A, đăng nhập và ghi phiếu ở máy B, khởi động lại máy A thì dữ liệu vẫn còn.

Giới hạn: mỗi request đi Turso một lượt để so phiên bản, và mỗi lần ghi gửi lại cả file kho (vài chục đến vài trăm KB). Cách này đủ cho một công ty với vài chục người dùng. Khi kho lên tới hàng chục MB hoặc nhiều người ghi cùng lúc, cần chuyển sang kết nối trực tiếp tới Turso (thư viện `libsql`) hoặc một máy chủ riêng.
