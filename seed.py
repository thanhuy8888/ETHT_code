"""Dữ liệu demo — xưởng lắp ráp tủ điện.

Ba tầng, đúng cách xưởng tủ điện vẫn nghĩ:

    vật tư mua về  ->  CỤM (cụm vỏ, cụm thanh cái, cụm đo lường, cụm khởi động)
                   ->  TỦ chuẩn (MSB, DB, tủ bơm, tủ tụ bù, ATS)
                   ->  MÃ CHẾ theo yêu cầu khách (ghép tủ chuẩn + bổ sung)

Mã chế CHE-MSB-ATS-01 sâu 4 cấp: mã chế -> tủ -> cụm -> vật tư.
Bóc một phát ra thẳng vật tư, không phải bóc từng tầng.

Tồn kho cố tình để thiếu 3 thứ (MCCB 250A, biến tần, tụ bù) để demo
cảnh báo thiếu hàng và bảng đề nghị mua.

Chạy:  python seed.py          (xoá sạch rồi nạp lại)
"""
import sys

import app as A

sys.stdout.reconfigure(encoding="utf-8")   # console Windows mặc định cp1252

# ----------------------------------------------------------------- vật tư
VAT_TU = [
    # đóng cắt
    ("VT-MCCB-250",  "MCCB 3P 250A 36kA",                  "cái"),
    ("VT-MCCB-100",  "MCCB 3P 100A 25kA",                  "cái"),
    ("VT-MCB-C32",   "MCB 3P C32 6kA",                     "cái"),
    ("VT-MCB-C16",   "MCB 1P C16 6kA",                     "cái"),
    ("VT-RCBO-C20",  "RCBO 1P+N C20 30mA",                 "cái"),
    # điều khiển
    ("VT-CONT-65",   "Contactor 3P 65A coil 220V",         "cái"),
    ("VT-CONT-25",   "Contactor 3P 25A coil 220V",         "cái"),
    ("VT-OLR-25",    "Rơ le nhiệt 18-25A",                 "cái"),
    ("VT-RLTG",      "Rơ le trung gian 8 chân 220V + đế",  "bộ"),
    ("VT-TIMER",     "Timer đa năng 220V",                 "cái"),
    ("VT-PLC-14",    "PLC 14 I/O",                         "bộ"),
    ("VT-NGUON-24",  "Nguồn 24VDC 5A",                     "cái"),
    ("VT-BIENTAN-7R5", "Biến tần 3P 7.5kW",                "cái"),
    ("VT-ATS-CTRL",  "Bộ điều khiển ATS 2 nguồn",          "bộ"),
    # đo lường, báo hiệu
    ("VT-CT-300",    "Biến dòng CT 300/5A",                "cái"),
    ("VT-DHDN",      "Đồng hồ đa năng 3 pha",              "cái"),
    ("VT-VOLT-SW",   "Vôn kế + chuyển mạch vôn",           "bộ"),
    ("VT-DENBAO",    "Đèn báo pha 22mm",                   "cái"),
    ("VT-NUTNHAN",   "Nút nhấn 22mm có đèn",               "cái"),
    ("VT-CHUYENMACH", "Chuyển mạch 3 vị trí 22mm",         "cái"),
    # bù công suất
    ("VT-TU-25KVAR", "Tụ bù khô 3P 25kVAr 440V",           "cái"),
    ("VT-BDK-6CAP",  "Bộ điều khiển tụ bù 6 cấp",          "bộ"),
    # dẫn điện
    ("VT-TC-5X30",   "Thanh cái đồng 5x30mm",              "m"),
    ("VT-TC-3X20",   "Thanh cái đồng 3x20mm",              "m"),
    ("VT-SU-DO",     "Sứ đỡ thanh cái M8",                 "cái"),
    ("VT-DAY-16",    "Dây điện 1x16mm²",                   "m"),
    ("VT-DAY-2R5",   "Dây điện 1x2.5mm²",                  "m"),
    ("VT-DAY-1R0",   "Dây điều khiển 1x1.0mm²",            "m"),
    ("VT-COSSE-16",  "Đầu cosse bấm 16mm²",                "cái"),
    ("VT-CAUDAU",    "Cầu đấu domino 4mm²",                "cái"),
    # cơ khí, phụ kiện
    ("VT-VO-2000",   "Vỏ tủ sơn tĩnh điện 2000x800x600",   "cái"),
    ("VT-VO-800",    "Vỏ tủ sơn tĩnh điện 800x600x250",    "cái"),
    ("VT-VO-600",    "Vỏ tủ treo tường 600x400x200",       "cái"),
    ("VT-MANGGEN",   "Máng ghen đi dây 40x60",             "m"),
    ("VT-RAY-DIN",   "Thanh ray DIN 35mm",                 "m"),
    ("VT-QUAT",      "Quạt thông gió tủ 120 + lưới lọc",   "bộ"),
    ("VT-KHOA",      "Khoá tủ tay gạt + chìa",             "cái"),
    ("VT-TEM",       "Bộ tem nhãn sơ đồ + cảnh báo",       "bộ"),
    ("VT-OCVIT",     "Bộ ốc vít, long đen, ty treo",       "bộ"),
]

# ------------------------------------------------- cụm / tủ / mã chế
MA = [
    ("CUM-VO-2000",     "Cụm vỏ tủ đứng 2000 (đã gá ray, máng, quạt)"),
    ("CUM-VO-800",      "Cụm vỏ tủ 800 (đã gá ray, máng)"),
    ("CUM-TC-1000A",    "Cụm thanh cái 1000A"),
    ("CUM-DOLUONG",     "Cụm đo lường 3 pha (CT + đồng hồ + vôn kế)"),
    ("CUM-LORA-100A",   "Cụm ngăn lộ ra 100A"),
    ("CUM-KHOIDONG-7R5", "Cụm khởi động động cơ 7.5kW (contactor + rơ le nhiệt)"),

    ("TU-MSB-1000",     "Tủ phân phối tổng MSB 1000A - 6 lộ ra"),
    ("TU-DB-12",        "Tủ phân phối DB 3 pha 12 lộ"),
    ("TU-BOM-2X7R5",    "Tủ điều khiển 2 bơm 7.5kW luân phiên"),
    ("TU-TUBU-100",     "Tủ tụ bù 100kVAr 4 cấp"),
    ("TU-ATS-250",      "Tủ ATS 2 nguồn 250A"),

    ("CHE-MSB-ATS-01",  "[Chế] Tủ MSB 1000A tích hợp ATS 250A"),
    ("CHE-BOM-PCCC-01", "[Chế] Tủ bơm chữa cháy 7.5kW có biến tần"),
    ("CHE-DB-NGOAITROI", "[Chế] Tủ phân phối ngoài trời 8 lộ IP55"),
]

# (mã cha, thành phần, định mức)
BOM = [
    # --- cụm vỏ
    ("CUM-VO-2000", "VT-VO-2000", 1), ("CUM-VO-2000", "VT-QUAT", 2),
    ("CUM-VO-2000", "VT-KHOA", 2), ("CUM-VO-2000", "VT-RAY-DIN", 6),
    ("CUM-VO-2000", "VT-MANGGEN", 12), ("CUM-VO-2000", "VT-TEM", 1),
    ("CUM-VO-2000", "VT-OCVIT", 2),

    ("CUM-VO-800", "VT-VO-800", 1), ("CUM-VO-800", "VT-KHOA", 1),
    ("CUM-VO-800", "VT-RAY-DIN", 3), ("CUM-VO-800", "VT-MANGGEN", 5),
    ("CUM-VO-800", "VT-TEM", 1), ("CUM-VO-800", "VT-OCVIT", 1),

    # --- cụm thanh cái
    ("CUM-TC-1000A", "VT-TC-5X30", 12), ("CUM-TC-1000A", "VT-SU-DO", 24),
    ("CUM-TC-1000A", "VT-COSSE-16", 30), ("CUM-TC-1000A", "VT-OCVIT", 2),

    # --- cụm đo lường
    ("CUM-DOLUONG", "VT-CT-300", 3), ("CUM-DOLUONG", "VT-DHDN", 1),
    ("CUM-DOLUONG", "VT-VOLT-SW", 1), ("CUM-DOLUONG", "VT-DENBAO", 3),
    ("CUM-DOLUONG", "VT-DAY-1R0", 30), ("CUM-DOLUONG", "VT-CAUDAU", 20),

    # --- cụm lộ ra
    ("CUM-LORA-100A", "VT-MCCB-100", 1), ("CUM-LORA-100A", "VT-COSSE-16", 6),
    ("CUM-LORA-100A", "VT-DAY-16", 4), ("CUM-LORA-100A", "VT-TEM", 1),

    # --- cụm khởi động
    ("CUM-KHOIDONG-7R5", "VT-CONT-25", 1), ("CUM-KHOIDONG-7R5", "VT-OLR-25", 1),
    ("CUM-KHOIDONG-7R5", "VT-NUTNHAN", 2), ("CUM-KHOIDONG-7R5", "VT-DENBAO", 2),
    ("CUM-KHOIDONG-7R5", "VT-CHUYENMACH", 1), ("CUM-KHOIDONG-7R5", "VT-RLTG", 2),
    ("CUM-KHOIDONG-7R5", "VT-DAY-1R0", 25), ("CUM-KHOIDONG-7R5", "VT-CAUDAU", 12),

    # --- tủ MSB: cụm vỏ + thanh cái + đo lường + 6 lộ ra
    ("TU-MSB-1000", "CUM-VO-2000", 1), ("TU-MSB-1000", "CUM-TC-1000A", 1),
    ("TU-MSB-1000", "CUM-DOLUONG", 1), ("TU-MSB-1000", "CUM-LORA-100A", 6),
    ("TU-MSB-1000", "VT-MCCB-250", 1), ("TU-MSB-1000", "VT-DAY-16", 20),

    # --- tủ DB 12 lộ
    ("TU-DB-12", "CUM-VO-800", 1), ("TU-DB-12", "VT-MCB-C32", 1),
    ("TU-DB-12", "VT-MCB-C16", 12), ("TU-DB-12", "VT-RCBO-C20", 2),
    ("TU-DB-12", "VT-TC-3X20", 3), ("TU-DB-12", "VT-CAUDAU", 24),
    ("TU-DB-12", "VT-DAY-2R5", 40), ("TU-DB-12", "VT-DENBAO", 3),

    # --- tủ điều khiển 2 bơm
    ("TU-BOM-2X7R5", "CUM-VO-800", 1), ("TU-BOM-2X7R5", "CUM-KHOIDONG-7R5", 2),
    ("TU-BOM-2X7R5", "VT-MCCB-100", 1), ("TU-BOM-2X7R5", "VT-PLC-14", 1),
    ("TU-BOM-2X7R5", "VT-NGUON-24", 1), ("TU-BOM-2X7R5", "VT-TIMER", 1),
    ("TU-BOM-2X7R5", "VT-DENBAO", 3), ("TU-BOM-2X7R5", "VT-DAY-2R5", 30),

    # --- tủ tụ bù
    ("TU-TUBU-100", "CUM-VO-2000", 1), ("TU-TUBU-100", "VT-TU-25KVAR", 4),
    ("TU-TUBU-100", "VT-CONT-65", 4), ("TU-TUBU-100", "VT-BDK-6CAP", 1),
    ("TU-TUBU-100", "VT-MCCB-250", 1), ("TU-TUBU-100", "VT-CT-300", 1),
    ("TU-TUBU-100", "VT-TC-5X30", 6), ("TU-TUBU-100", "VT-DAY-16", 24),
    ("TU-TUBU-100", "VT-COSSE-16", 24),

    # --- tủ ATS
    ("TU-ATS-250", "CUM-VO-800", 1), ("TU-ATS-250", "VT-MCCB-250", 2),
    ("TU-ATS-250", "VT-ATS-CTRL", 1), ("TU-ATS-250", "VT-RLTG", 4),
    ("TU-ATS-250", "VT-DENBAO", 6), ("TU-ATS-250", "VT-DAY-16", 12),
    ("TU-ATS-250", "VT-COSSE-16", 12),

    # --- mã chế: ghép tủ chuẩn + bổ sung  (sâu 4 cấp)
    ("CHE-MSB-ATS-01", "TU-MSB-1000", 1), ("CHE-MSB-ATS-01", "TU-ATS-250", 1),
    ("CHE-MSB-ATS-01", "VT-TC-5X30", 3), ("CHE-MSB-ATS-01", "VT-COSSE-16", 12),
    ("CHE-MSB-ATS-01", "VT-TEM", 1),

    ("CHE-BOM-PCCC-01", "TU-BOM-2X7R5", 1), ("CHE-BOM-PCCC-01", "VT-BIENTAN-7R5", 1),
    ("CHE-BOM-PCCC-01", "VT-CHUYENMACH", 2), ("CHE-BOM-PCCC-01", "VT-DENBAO", 4),
    ("CHE-BOM-PCCC-01", "VT-RLTG", 4), ("CHE-BOM-PCCC-01", "VT-TEM", 1),

    ("CHE-DB-NGOAITROI", "VT-VO-600", 1), ("CHE-DB-NGOAITROI", "VT-MCB-C16", 6),
    ("CHE-DB-NGOAITROI", "VT-RCBO-C20", 2), ("CHE-DB-NGOAITROI", "VT-CAUDAU", 12),
    ("CHE-DB-NGOAITROI", "VT-RAY-DIN", 1), ("CHE-DB-NGOAITROI", "VT-DENBAO", 1),
    ("CHE-DB-NGOAITROI", "VT-KHOA", 1), ("CHE-DB-NGOAITROI", "VT-TEM", 1),
]

# Tồn đầu kỳ. 3 thứ để thiếu: MCCB 250A, biến tần, tụ bù.
TON = {
    "VT-MCCB-250": 2, "VT-MCCB-100": 30, "VT-MCB-C32": 25, "VT-MCB-C16": 180,
    "VT-RCBO-C20": 40, "VT-CONT-65": 18, "VT-CONT-25": 35, "VT-OLR-25": 32,
    "VT-RLTG": 90, "VT-TIMER": 20, "VT-PLC-14": 6, "VT-NGUON-24": 14,
    "VT-BIENTAN-7R5": 0, "VT-ATS-CTRL": 4,
    "VT-CT-300": 26, "VT-DHDN": 9, "VT-VOLT-SW": 11, "VT-DENBAO": 240,
    "VT-NUTNHAN": 85, "VT-CHUYENMACH": 40,
    "VT-TU-25KVAR": 3, "VT-BDK-6CAP": 2,
    "VT-TC-5X30": 95, "VT-TC-3X20": 60, "VT-SU-DO": 150,
    "VT-DAY-16": 800, "VT-DAY-2R5": 1200, "VT-DAY-1R0": 950,
    "VT-COSSE-16": 420, "VT-CAUDAU": 600,
    "VT-VO-2000": 4, "VT-VO-800": 9, "VT-VO-600": 6,
    "VT-MANGGEN": 180, "VT-RAY-DIN": 120, "VT-QUAT": 16, "VT-KHOA": 28,
    "VT-TEM": 60, "VT-OCVIT": 45,
}

# Việc đã làm trong kỳ, để lịch sử phiếu không trống khi demo.
# (loại, mã, SL, khách hàng, đơn hàng, người làm, ghi chú)

# ------------------------------------------- bộ trung thế (file bảng chế C56)
# Tháo bộ VN-6B 240 để chế sang VN-5B 400: đúng file "C56_vn5b-400" kho gửi.
TT_VT = [
    ("TT-SCOTCH13",  "Băng bán dẫn Scotch 13 19 x 4,5mm",       "cuộn", 70,  9, 7),
    ("TT-SCOTCH130C", "Băng cao áp Scotch 130C",                "cuộn", 120, 23, 18),
    ("TT-SCOTCH24",  "Băng lưới đồng Scotch 24",                "cuộn", 40,  8, 6),
    ("TT-BANG-CL",   "Băng chịu lực",                           "cuộn", 30,  2, 2),
    ("TT-P3F",       "Băng lưới độn P-3F",                      "cuộn", 60, 17, 12),
    ("TT-TD-25",     "Dây tiếp đất đồng bện 25mm2 x 1,333",     "cái",  10,  3, 0),
    ("TT-TD-35",     "Dây tiếp đất đồng bện 35mm2 x 1,333",     "cái",  30,  0, 3),
    ("TT-CC2",       "Gói chùi cáp CC2",                        "cái",  20,  1, 1),
    ("TT-LX4",       "Lò xo vòng ép loại số 4",                 "cái",  40,  6, 6),
    ("TT-LX6",       "Lò xo vòng ép loại số 6",                 "cái",  20,  2, 2),
    ("TT-VAN-IF",    "Van bơm IF",                              "cái",  10,  2, 2),
    ("TT-RESIN40",   "Nhựa resin PU cách điện 40",              "bịch", 80, 20, 14),
    ("TT-PVC764",    "Băng PVC trong 764",                      "cuộn", 30,  3, 3),
    ("TT-TEMFLEX-R", "Temflexplus PVC 18mm x 5m, đỏ",           "cuộn", 10,  1, 1),
    ("TT-TEMFLEX-Y", "Temflexplus PVC 18mm x 5m, vàng",         "cuộn", 10,  1, 1),
    ("TT-TEMFLEX-B", "Temflexplus PVC 18mm x 5m, xanh",         "cuộn", 10,  1, 1),
    ("TT-GANGTAY",   "Găng tay đa dụng 3M",                     "đôi",  10,  1, 1),
    ("TT-2220",      "Băng keo điện điều áp 2220 19mm x 4,5m",  "cuộn", 0,   3, 0),
]
VAT_TU += [(k, n, u) for k, n, u, *_ in TT_VT]
MA += [("VN-6B-240-CU3", "Bộ trung thế VN-6B 240-CU/3"),
       ("VN-5B-400-CU3", "Bộ trung thế VN-5B 400-CU/3")]
BOM += [("VN-6B-240-CU3", k, a) for k, _, _, _, a, _ in TT_VT if a]
BOM += [("VN-5B-400-CU3", k, b) for k, _, _, _, _, b in TT_VT if b]
TON.update({k: t for k, _, _, t, *_ in TT_VT if t})
TON["VN-6B-240-CU3"] = 6

LICH_SU = [
    ("che",  "TU-DB-12", 2, "CT CP Xây lắp Minh Khai", "ĐH-2412-07",
     "Chị Lan", "Toà nhà văn phòng Minh Khai - tầng 3,4"),
    ("nhap", "VT-MCB-C16", 60, None, None, "Anh Tuấn", "HĐ mua 2412-31"),
    ("che",  "TU-BOM-2X7R5", 1, "BQL Trạm bơm Yên Sở", "ĐH-2412-09",
     "Anh Hùng", "Thay tủ bơm số 2"),
    ("che",  "CHE-DB-NGOAITROI", 3, "KCN Quang Minh", "ĐH-2412-11",
     "Chị Lan", "Chiếu sáng trục chính, lắp ngoài trời"),
]


def seed(c):
    for t in ("moves", "docs", "bom", "items"):
        c.execute(f"DELETE FROM {t}")
    c.executemany("INSERT INTO items(code,name,uom,kind) VALUES(?,?,?,'vattu')", VAT_TU)
    c.executemany("INSERT INTO items(code,name,uom,kind) VALUES(?,?,'cái','ma')", MA)
    c.execute("UPDATE items SET category='custom' WHERE kind='ma' AND name LIKE '[Chế] %'")
    c.executemany("INSERT INTO bom(parent,child,qty) VALUES(?,?,?)", BOM)
    did = c.execute("INSERT INTO docs(type,nguoi,note,nhan) "
                    "VALUES('nhap','Anh Tuấn','Tồn đầu kỳ','Nhập kho')").lastrowid
    c.executemany("INSERT INTO moves(doc_id,item,qty) VALUES(?,?,?)",
                  [(did, k, v) for k, v in TON.items()])


def nap_demo(c):
    """Danh mục + định mức + tồn đầu kỳ + vài phiếu đã làm trong kỳ."""
    c.execute("BEGIN IMMEDIATE")
    seed(c)
    c.execute("COMMIT")
    for kieu, ma, sl, khach, dh, nguoi, note in LICH_SU:   # dùng đúng API thật
        if kieu == "che":
            A.che(A.Che(ma=ma, sl=sl, khach=khach, don_hang=dh, nguoi=nguoi, note=note))
        else:
            A.nhap(A.Nhap(item=ma, sl=sl, nguoi=nguoi, note=note))


if __name__ == "__main__":
    A.init()
    c = A.db()
    nap_demo(c)

    print(f"Đã nạp: {len(VAT_TU)} vật tư, {len(MA)} cụm/tủ/mã chế, "
          f"{len(BOM)} dòng định mức, {len(LICH_SU) + 1} phiếu -> {A.DB}")
    print("\nThiếu hàng (demo cảnh báo):")
    for r in c.execute("SELECT i.code,i.name,t.ton,i.uom FROM ton t JOIN items i ON i.code=t.item "
                       "WHERE t.ton <= 3 ORDER BY t.ton"):
        print(f"  {r['code']:16} {r['name']:34} {r['ton']:>6} {r['uom']}")
    c.close()
