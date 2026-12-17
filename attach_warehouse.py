"""Gắn kho gốc cho tài khoản đã xác minh. Chạy trên máy chủ sau khi sao lưu."""
import argparse
import sqlite3
from pathlib import Path

from app import DB


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    parser.add_argument("name")
    args = parser.parse_args()
    with sqlite3.connect(DB + ".accounts.db") as c:
        owner = args.username.lower()
        if not c.execute("SELECT 1 FROM users WHERE name=?", (owner,)).fetchone():
            parser.error("Không tìm thấy tài khoản")
        if not args.name.strip():
            parser.error("Cần nhập tên kho")
        try:
            c.execute("INSERT INTO warehouses(owner,name,file) VALUES(?,?,?)",
                      (owner, args.name.strip(), Path(DB).name))
        except sqlite3.IntegrityError:
            parser.error("Kho đã được gắn hoặc tên kho bị trùng")


if __name__ == "__main__":
    main()
