"""Sao lưu mỗi ngày: tài khoản + mọi kho + ảnh tải lên vào một file zip. Chạy tay: python backup.py"""
import logging
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import zipfile
from contextlib import closing
from datetime import date
from pathlib import Path

GIU = 30            # số bản gần nhất được giữ
NHIP = 300          # giây giữa hai lần kiểm tra "hôm nay đã sao lưu chưa"
log = logging.getLogger("uvicorn.error")


def thu_muc(db_path):
    return Path(os.getenv("KHO_BACKUP") or Path(db_path).resolve().parent / "backup")


def sao_luu(db_path):
    """Tạo (hoặc thay) bản sao lưu của hôm nay, trả về đường dẫn file zip."""
    goc = Path(db_path).resolve()
    so = goc.with_name(goc.name + ".accounts.db")
    dich = thu_muc(db_path)
    dich.mkdir(mode=0o700, parents=True, exist_ok=True)
    mo = []

    def khoa(f):
        # Chờ khoá ngắn hơn 5 giây mặc định của ứng dụng: kẹt thì sao lưu nhường, người dùng không bị lỗi.
        c = sqlite3.connect(f.as_uri() + "?mode=rw", uri=True, timeout=1, isolation_level=None)
        mo.append(c)
        c.execute("BEGIN IMMEDIATE")
        return c

    with tempfile.TemporaryDirectory(dir=dich, prefix=".tam-") as tam:
        try:
            # Khoá ghi mọi file cùng lúc: chuyển kho ghi hai file, chụp lệch nhau là lệch tồn.
            nguon = {so.name: khoa(so)}
            ten = {r[0] for r in nguon[so.name].execute("SELECT file FROM warehouses")}
            for t in sorted(ten | {t for t in (goc.name, "anh.db") if (goc.parent / t).exists()}):
                if (goc.parent / t).exists():
                    nguon[t] = khoa(goc.parent / t)
                else:
                    log.error("Sao lưu: thiếu file kho %s", t)
            for t in nguon:
                # Đọc bằng kết nối riêng: backup() từ chính kết nối đang giữ khoá ghi sẽ chờ mãi.
                with (closing(sqlite3.connect((goc.parent / t).as_uri() + "?mode=ro", uri=True)) as doc,
                      closing(sqlite3.connect(Path(tam) / t)) as ban):
                    doc.backup(ban)
        finally:
            for c in mo:
                c.close()                           # đóng = ROLLBACK, nhả khoá
        zip_tam = Path(tam) / "ban.zip"
        with zipfile.ZipFile(zip_tam, "w", zipfile.ZIP_DEFLATED) as z:
            for t in nguon:
                with closing(sqlite3.connect(Path(tam) / t)) as ban:
                    kq = ban.execute("PRAGMA integrity_check").fetchone()[0]
                if kq != "ok":
                    raise RuntimeError(f"File {t} bị hỏng: {kq}")
                z.write(Path(tam) / t, t)
        zip_tam.chmod(0o600)                        # có mã băm mật khẩu
        xong = dich / f"kho-{date.today()}.zip"
        os.replace(zip_tam, xong)                   # không bao giờ có file zip dở dang
    for cu in sorted(dich.glob("kho-????-??-??.zip"))[:-GIU]:
        cu.unlink(missing_ok=True)
    for rac in dich.glob(".tam-*"):                 # sót lại khi máy tắt giữa chừng
        if time.time() - rac.stat().st_mtime > 86400:
            shutil.rmtree(rac, ignore_errors=True)
    return xong


def chay_nen(db_path, dung: threading.Event):
    """Mỗi ngày một bản. Lỗi thì ghi log và thử lại ở nhịp sau."""
    while True:
        try:
            if not (thu_muc(db_path) / f"kho-{date.today()}.zip").exists():
                log.info("Đã sao lưu: %s", sao_luu(db_path))
        except Exception:
            log.exception("Sao lưu thất bại, sẽ thử lại sau %s giây", NHIP)
        if dung.wait(NHIP):
            return


if __name__ == "__main__":
    from app import DB
    print(sao_luu(DB))
