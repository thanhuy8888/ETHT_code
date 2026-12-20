from datetime import date, timedelta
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
    ("HT002000327",  "Băng bán dẫn Scotch 13 19 x 4,5mm",       "cuộn", 70,  9, 7),
    ("80610833404", "Băng cao áp Scotch 130C",                "cuộn", 120, 23, 18),
    ("80012024016",  "Băng lưới đồng Scotch 24",                "cuộn", 40,  8, 6),
    ("XA010904531",   "Băng chịu lực",                           "cuộn", 30,  2, 2),
    ("FE510085288",       "Băng lưới độn P-3F",                      "cuộn", 60, 17, 12),
    ("XA004498078",     "Dây tiếp đất đồng bện 25mm2 x 1,333",     "cái",  10,  3, 0),
    ("XA004498086",     "Dây tiếp đất đồng bện 35mm2 x 1,333",     "cái",  30,  0, 3),
    ("80610592992",       "Gói chùi cáp CC2",                        "cái",  20,  1, 1),
    ("78801899465",       "CFS - 4 (small)",                         "cái",  40,  6, 6),
    ("78801899838",       "CFS - 6 (large)",                         "cái",  20,  2, 2),
    ("TT-VAN-IF",    "Van bơm IF",                              "cái",  10,  2, 2),
    ("KE235117683",   "Nhựa resin PU cách điện 40",              "bịch", 80, 20, 14),
    ("XA010900505",    "Băng PVC trong 764",                      "cuộn", 30,  3, 3),
    ("1010214684", "Temflexplus PVC 18mm x 5m, đỏ",           "cuộn", 10,  1, 1),
    ("7012764606", "Temflexplus PVC 18mm x 5m, vàng",         "cuộn", 10,  1, 1),
    ("1010214683", "Temflexplus PVC 18mm x 5m, xanh",         "cuộn", 10,  1, 1),
    ("XA010908037",   "Găng tay đa dụng 3M",                     "đôi",  10,  1, 1),
    ("TT-2220",      "Băng keo điện điều áp 2220 19mm x 4,5m",  "cuộn", 0,   3, 0),
]
VAT_TU += [(k, n, u) for k, n, u, *_ in TT_VT]
MA += [("VN-6B-240-CU3", "Bộ trung thế VN-6B 240-CU/3"),
       ("VN-5B-400-CU3", "Bộ trung thế VN-5B 400-CU/3")]
BOM += [("VN-6B-240-CU3", k, a) for k, _, _, _, a, _ in TT_VT if a]
BOM += [("VN-5B-400-CU3", k, b) for k, _, _, _, _, b in TT_VT if b]
TON.update({k: t for k, _, _, t, *_ in TT_VT if t})
TON["VN-6B-240-CU3"] = 6

# ---------------------------- phiếu chế hàng đầu cáp 3M: đúng 6 file kho gửi (5/2026)
# Mỗi phiếu: (bên, file, hàng xuất chế, hàng cần xuất, hàng nhập lại); dòng = (tên, SKU, ĐVT, SL).
# SKU trống thì hệ thống khớp theo tên (CFS - 4 trong file J4S).
TF = [("Temflexplus PVC 18MM x 5M x 0.13MM* x 500Rolls/Ctn, " + m, s, "cuộn")
      for m, s in (("RED", "XA010908284"), ("YELLOW", "XA010908292"), ("BLUE", "XA010908276"))]
NBR = ("3M NBR Coating Gloves - Orange (Size L)", "XA010906106", "đôi")
DB1 = ("3M Glove (DB1PU) level 1 - Grey - (Size L) 100 PR/CS", "XA010908672", "đôi")
CSBB_240 = ("24kV CSBB, 1.5m Sil Slv 3Cx240 -300", "XA010913185", "hộp")
CSBB_50 = ("24KV CSBB, 1.5M SILICONE 3CX50-95", "XA010913441", "hộp")
CFS4, CFS5, CFS6 = (("CFS - 4 (small)", "78801899465", "cái"), ("CFS - 5 (large)", "78801899820", "cái"),
                    ("CFS - 6 (large)", "78801899838", "cái"))
sl = lambda n, *dong: [(*d, n) for d in dong]
CHE_HANG = [
    ("C50 (n.anh)", "C50_n.anh  M8s-33 -22-5-26.xlsx",
     [("36KV OD 3C-QTII(M)8S-13-300/500", "XA004464732", "đầu đơn", 6), (*CSBB_240, 2), *sl(2, NBR, *TF)],
     [("36KV OD 3C-QTII(M)8S-33-300/400", "XA004487303", "bộ", 2)],
     [(*CFS5, 6), (*NBR, 2), ("Băng keo điện Temflex 150 PVC 19mm x 18m", "TT-TEMFLEX150", "cuộn", 6)]),
    ("C50 (n.anh)", "C50_n.anh J4S-12  22-5-26.xlsx",
     [("24KVID3C-QTII(J)4S-32-25/50/70", "XA004464559", "hộp", 2), ("CFS - 4 (small)", None, "cái", 6),
      *sl(2, DB1, *TF)],
     [("24KV ID 1C-QTII(J)4S-12-25/50/70", "XA004464450", "đầu đơn", 6)],
     [(*CSBB_50, 2)]),
    ("X6", "X6 M6S-12  25-5-26.xlsx",
     [("24KV ID 3C-QTII(M)6S-33-300/400", "XA010916436", "hộp", 24), *sl(72, CFS5, NBR, *TF)],
     [("24KV ID1C-QTII(M)6S-12-400/630", "XA004464542", "đầu đơn", 24)],
     [(*CSBB_240, 24)]),
    ("X6", "X6  K4s-120-185  27 -5-26.xlsx",
     [("24KV ID 3C-QTII(K)4S-32-70/95", "XA004464567", "hộp", 1), (*CFS4, 3), (*CFS6, 1),
      ("Break out 8564 CSBB", "TT-BO-8564", "cái", 1),
      ("REJACKETING TUBING SIL (RJS-4)", "80000236176", "m", 1.5),
      ("REJACKETING BRAID 1.25 ID", "26101712052", "m", 2.1), *sl(2, NBR, *TF)],
     [("24KV ID 3C-QTII(K)4S-32-120/185", "XA004464575", "hộp", 1)],
     [(*CSBB_50, 1)]),
    ("ETRC", "ETRC L4s-12  29-5-26.xlsx",
     [("24KV ID 3C-QTII(L)4S-32-240/300", "XA004464583", "hộp", 1), (*CFS5, 2), *sl(1, DB1, *TF)],
     [("24KV ID 1C-QTII(L)4S-12-240/300", "XA004464484", "đầu đơn", 2)],
     [(*CSBB_240, 8), ("24KV ID 1C-QTII(L)4S-12-240/300", "XA004464484", "đầu đơn", 1)]),
    ("ETRC", "ETRC L6s-12  29-5-26.xlsx",
     [("36KV ID 3C-QTII(L)6S-33-120/240", "XA004464765", "hộp", 1), (*CFS5, 2), *sl(1, DB1, *TF)],
     [("24KV OD 1C-QTII(L)6S-12-240/300", "XA004464534", "đầu đơn", 1)],
     [(*CSBB_240, 1), ("24KV OD 1C-QTII(L)6S-12-240/300", "XA004464534", "đầu đơn", 1)]),
]
# danh mục + tồn đầu kỳ đủ làm 6 phiếu HAI lần (đã ghi sẵn 1 lần, còn đủ để demo nạp lại cả 6 file), dư thêm 6
_co = {k for k, *_ in VAT_TU}
KHO_TT = {k for k, *_ in TT_VT}                # vị trí "Kho cáp TT"
for _, _, xuat, ra, nhap in CHE_HANG:
    for ten, sku, dvt, n in xuat + ra + nhap:
        if sku and sku not in _co:
            _co.add(sku)
            KHO_TT.add(sku)
            VAT_TU.append((sku, ten, dvt))
    for _, sku, _, n in xuat:
        if sku:
            TON[sku] = TON.get(sku, 6) + 2 * n
TON["78801899465"] += 12                # dòng CFS - 4 không SKU trong file J4S (x2)

# đơn giá tham khảo (đ) + tồn tối thiểu cho demo cảnh báo; vị trí kệ chia theo nhóm mã
GIA = {
    "VT-MCCB-250": 6_800_000, "VT-MCCB-100": 2_350_000, "VT-MCB-C32": 420_000, "VT-MCB-C16": 95_000,
    "VT-RCBO-C20": 380_000, "VT-CONT-65": 1_650_000, "VT-CONT-25": 520_000, "VT-OLR-25": 310_000,
    "VT-RLTG": 120_000, "VT-TIMER": 260_000, "VT-PLC-14": 3_900_000, "VT-NGUON-24": 780_000,
    "VT-BIENTAN-7R5": 14_500_000, "VT-ATS-CTRL": 5_200_000, "VT-CT-300": 180_000,
    "VT-DHDN": 1_950_000, "VT-VOLT-SW": 450_000, "VT-DENBAO": 35_000, "VT-NUTNHAN": 55_000,
    "VT-CHUYENMACH": 70_000, "VT-TU-25KVAR": 2_900_000, "VT-BDK-6CAP": 3_400_000,
    "VT-TC-5X30": 520_000, "VT-TC-3X20": 230_000, "VT-SU-DO": 18_000, "VT-DAY-16": 48_000,
    "VT-DAY-2R5": 8_500, "VT-DAY-1R0": 4_200, "VT-COSSE-16": 3_000, "VT-CAUDAU": 9_000,
    "VT-VO-2000": 7_800_000, "VT-VO-800": 1_900_000, "VT-VO-600": 950_000, "VT-MANGGEN": 32_000,
    "VT-RAY-DIN": 25_000, "VT-QUAT": 280_000, "VT-KHOA": 65_000, "VT-TEM": 40_000, "VT-OCVIT": 30_000,
}
MIN_TON = {"VT-MCCB-250": 4, "VT-MCB-C32": 30, "VT-PLC-14": 8, "VT-NGUON-24": 10, "VT-CT-300": 24,
           "VT-DHDN": 6, "VT-TU-25KVAR": 6, "VT-VO-2000": 3, "VT-DENBAO": 60, "XA004498086": 40}
KE = {"MCCB": "A", "MCB": "A", "RCBO": "A", "CONT": "B", "OLR": "B", "RLTG": "B", "TIMER": "B",
      "PLC": "B", "NGUON": "B", "BIENTAN": "B", "ATS": "B", "CT": "C", "DHDN": "C", "VOLT": "C",
      "DENBAO": "C", "NUTNHAN": "C", "CHUYENMACH": "C", "TU": "D", "BDK": "D", "TC": "E",
      "SU": "E", "DAY": "E", "COSSE": "E", "CAUDAU": "E", "VO": "F", "MANGGEN": "F", "RAY": "F",
      "QUAT": "F", "KHOA": "F", "TEM": "F", "OCVIT": "F"}

LICH_SU = [
    ("che",  "TU-DB-12", 2, "CT CP Xây lắp Minh Khai", "ĐH-2412-07",
     "Chị Lan", "Toà nhà văn phòng Minh Khai - tầng 3,4"),
    ("nhap", "VT-MCB-C16", 60, None, None, "Anh Tuấn", "HĐ mua 2412-31"),
    ("che",  "TU-BOM-2X7R5", 1, "BQL Trạm bơm Yên Sở", "ĐH-2412-09",
     "Anh Hùng", "Thay tủ bơm số 2"),
    ("che",  "CHE-DB-NGOAITROI", 3, "KCN Quang Minh", "ĐH-2412-11",
     "Chị Lan", "Chiếu sáng trục chính, lắp ngoài trời"),
    ("nhap", "VT-DAY-2R5", 500, None, None, "Anh Tuấn", "HĐ mua 2412-35"),
    ("che",  "CUM-LORA-100A", 4, "Công ty Điện Sông Hồng", "ĐH-2412-14",
     "Anh Hùng", "Bổ sung lộ ra tủ phân phối"),
    ("nhap", "VT-CONT-25", 20, None, None, "Anh Tuấn", "HĐ mua 2412-38"),
    ("nhap", "VT-RCBO-C20", 30, None, None, "Anh Tuấn", "HĐ mua 2412-40"),
    ("che",  "TU-DB-12", 1, "Trường THCS Ngọc Lâm", "ĐH-2412-17",
     "Chị Lan", "Tủ điện tầng 2"),
    ("nhap", "VT-MANGGEN", 80, None, None, "Anh Tuấn", "HĐ mua 2412-44"),
    ("che",  "CUM-LORA-100A", 2, "KCN Quang Minh", "ĐH-2412-19",
     "Anh Hùng", "Lộ ra dự phòng"),
]


# đơn bán / đơn mua mẫu: (mã, loại, đối tác, ngày đặt, hạn — tính theo ngày so với hôm nay, dòng hàng)
DON = [
    ("ĐH-2412-07", "ban", "CT CP Xây lắp Minh Khai", -14, -9, [("TU-DB-12", 2)]),
    ("ĐH-2412-09", "ban", "BQL Trạm bơm Yên Sở", -13, -7, [("TU-BOM-2X7R5", 1)]),
    ("ĐH-2412-11", "ban", "KCN Quang Minh", -12, -5, [("CHE-DB-NGOAITROI", 3)]),
    ("ĐH-2412-14", "ban", "Công ty Điện Sông Hồng", -10, 3, [("CUM-LORA-100A", 6)]),
    ("ĐH-2412-17", "ban", "Trường THCS Ngọc Lâm", -6, -1, [("TU-DB-12", 1), ("CUM-LORA-100A", 2)]),
    ("ĐH-2412-19", "ban", "KCN Quang Minh", -3, 4, [("CUM-LORA-100A", 2)]),
    ("ĐH-2412-22", "ban", "Công ty CP Cơ điện Hà Nội", -4, -1, [("TU-DB-12", 2), ("TU-BOM-2X7R5", 1)]),
    ("ĐH-2412-25", "ban", "BQL dự án Long Biên", -1, 10, [("CHE-DB-NGOAITROI", 12)]),
    ("MH-2412-31", "mua", "Công ty TNHH Thiết bị điện Phú Thịnh", -15, -12, [("VT-MCB-C16", 60)]),
    ("MH-2412-44", "mua", "Đại lý cáp điện Trần Phú", -8, -2, [("VT-MANGGEN", 100)]),
    ("MH-2412-50", "mua", "Công ty TNHH Thiết bị điện Phú Thịnh", -2, 5, [("VT-CONT-25", 40), ("VT-RCBO-C20", 20)]),
]


def nap_kho_phu(den_file):
    """Kho thứ hai của bản demo: nhận vài mã chuyển từ kho đang mở (current_db)."""
    for ma, sl, note in (("VT-MCB-C16", 12, "Cấp cho đội thi công KCN Quang Minh"),
                         ("VT-DAY-2R5", 100, "Cấp cho đội thi công KCN Quang Minh"),
                         ("VT-CONT-25", 4, "Dự phòng tại công trình")):
        A.chuyen_kho(den_file, "Kho mẫu ETHT", "Kho công trình Quang Minh", ma, sl, note, "Anh Tuấn")


def seed(c):
    for t in ("moves", "docs", "bom", "items"):
        c.execute(f"DELETE FROM {t}")
    c.executemany("INSERT INTO items(code,name,uom,kind) VALUES(?,?,?,'vattu')", VAT_TU)
    c.executemany("INSERT INTO items(code,name,uom,kind) VALUES(?,?,'cái','ma')", MA)
    c.execute("UPDATE items SET category='custom' WHERE kind='ma' AND name LIKE '[Chế] %'")
    c.executemany("INSERT INTO bom(parent,child,qty) VALUES(?,?,?)", BOM)
    c.executemany("UPDATE items SET gia=? WHERE code=?", [(v, k) for k, v in GIA.items()])
    c.executemany("UPDATE items SET min_ton=? WHERE code=?", [(v, k) for k, v in MIN_TON.items()])
    dem = {}
    for code, *_ in VAT_TU:
        ke = KE.get((code.split("-") + [""])[1], "G")
        dem[ke] = dem.get(ke, 0) + 1
        c.execute("UPDATE items SET vi_tri=? WHERE code=?", (f"Kệ {ke}-{dem[ke]:02d}", code))
    c.executemany("UPDATE items SET vi_tri='Kho cáp TT' WHERE code=?", [(k,) for k in KHO_TT])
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
            A.nhap(A.Nhap(item=ma, sl=sl, nguoi=nguoi, note=note, don_hang="MH-" + note.split()[-1]))
    for ben, ten, xuat, ra, nhap in CHE_HANG:              # đúng đường nạp file Excel
        phieu = {k: [{"name": t, "sku": s, "uom": u, "sl": n} for t, s, u, n in v]
                 for k, v in (("xuat", xuat), ("ra", ra), ("nhap", nhap))}
        c.execute("BEGIN IMMEDIATE")
        assert not A.ghi_che_hang(c, phieu, ten, ben, nguoi="Anh Hùng")["thieu"], ten
        c.execute("COMMIT")
    hom_nay = date.today()
    ngay = lambda d: str(hom_nay + timedelta(days=d))
    for ma, loai, ben, dat, han, dong in DON:
        A.tao_don(A.Don(ma=ma, loai=loai, doi_tac=ben, ngay=ngay(dat), han=ngay(han),
                        dong=[A.DongDon(ma=m, sl=sl) for m, sl in dong]))
    # rải lịch sử demo về các ngày trước cho biểu đồ tổng quan có số liệu
    c.execute("UPDATE docs SET ts=datetime(ts, '-' || ((SELECT MAX(id) FROM docs) - id) || ' day')")
    # hai chuyến giao mẫu: một chuyến đã giao, một chuyến đang chạy
    giao = [r[0] for r in c.execute("SELECT id FROM docs WHERE nhan IN ('Chế mã','Xuất kho') ORDER BY id")]
    c1 = A.tao_chuyen(A.Chuyen(doc_ids=giao[:2], ngay=str(date.today() - timedelta(days=2)), xe="29C-562.18", tai_xe="Anh Nam", sdt="0912 345 678",
                               tuyen="Minh Khai → Yên Sở", note="Giao trong giờ hành chính"))["id"]
    A.trang_thai_chuyen(c1, "Đã giao")
    c2 = A.tao_chuyen(A.Chuyen(doc_ids=giao[2:4], ngay=str(date.today()), xe="29H-208.66", tai_xe="Anh Bình", sdt="0988 111 222",
                               tuyen="KCN Quang Minh → Long Biên"))["id"]
    A.trang_thai_chuyen(c2, "Đang giao")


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
