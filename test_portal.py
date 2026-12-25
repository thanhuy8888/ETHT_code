"""Kiểm thử độc lập với dữ liệu tạm. Chạy python test_portal.py."""
import os
import tempfile
from pathlib import Path
from fastapi.testclient import TestClient

with tempfile.TemporaryDirectory() as tmp:
    os.environ["KHO_DB"] = os.path.join(tmp, "kho.db")
    import app

    client = TestClient(app.app)
    credentials = dict(username="staff", password="test-only")
    assert client.get("/w/1/items").status_code == 401
    assert client.post("/signup", json=credentials).status_code == 200
    assert client.post("/signup", json=credentials).status_code == 409
    assert client.post("/warehouses", json=dict(name="A", demo=True)).status_code == 200
    assert client.post("/warehouses", json=dict(name="B")).status_code == 200
    assert client.get("/w/2/items").json() == []
    base = "/w/1/"
    items = client.get(base+"items").json()
    products = [i["code"] for i in items if i["co_bom"]]
    for i in items:
        assert client.post(base+"nhap", json=dict(item=i["code"], sl=1000, don_hang="DH1")).is_success
    doc = client.get(base+"phieu").json()[0]
    assert doc["don_hang"] == "DH1"
    url = base+"phieu/"+str(doc["id"])+"/delivery"
    assert client.put(url, params=dict(status="Đã giao")).is_success
    assert client.get(base+"phieu").json()[0]["delivery"] == "Đã giao"
    before = client.get(base+"items").json()
    payload = dict(goc=products[0], sl_goc=2, dich=products[1], sl_dich=3,
                   them=[dict(ma=m, sl=2) for m in products[2:4]])
    assert client.post(base+"che-doi", json=payload).is_success
    assert client.get(base+"items").json() == before
    result = client.post(base+"che-doi?ap_dung=true", json=payload).json()
    after = client.get(base+"items").json()
    delta = {a["code"]:a["ton"]-b["ton"] for a,b in zip(after,before)}
    assert [delta[m] for m in products[:4]] == [-2,3,2,2]
    assert client.post(base+f"phieu/{result['doc_id']}/huy").is_success
    nhieu = dict(goc=products[0], sl_goc=1, dich=products[1], sl_dich=1,
                 them=[dict(ma=m, sl=1) for m in products[2:6]])          # 5 thành phẩm, trước chỉ cho 4
    assert len(nhieu["them"]) == 4 and client.post(base+"che-doi", json=nhieu).is_success
    assert client.get(base+"items").json() == before
    assert client.post("/logout").is_success
    assert client.get(base+"items").status_code == 401
    assert client.post("/signup", json={**credentials,"username":"other"}).is_success
    assert client.get(base+"items").status_code == 404
    assert client.get("/warehouses").json()["list"] == []
    assert client.post("/login", json=credentials).is_success
    assert client.get(base+"items").json() == before
    print("OK — tài khoản, phân quyền, giao hàng, chế 3 mã và hoàn phiếu")

    # người dùng & vai trò: chủ kho thêm nhân viên, nhân viên chỉ xem không ghi được
    m = "/warehouses/1/members"
    assert client.post(m, json=dict(username="nv1", role="xem")).status_code == 400   # chưa có tài khoản, thiếu mật khẩu
    assert client.post(m, json=dict(username="nv1", password="nv1-pass1", role="xem")).is_success
    assert client.post(m, json=dict(username="other", role="thu_kho")).is_success     # tài khoản đã có
    assert [x["user"] for x in client.get(m).json()] == ["staff", "nv1", "other"]
    assert client.post("/login", json=dict(username="nv1", password="nv1-pass1")).is_success
    w = client.get("/warehouses").json()["list"]
    assert [(x["id"], x["role"]) for x in w] == [(1, "xem")]
    assert client.get(base+"toi").json()["role"] == "xem"
    assert client.get(base+"items").json() == before
    assert client.post(base+"nhap", json=dict(item=items[0]["code"], sl=1)).status_code == 403
    assert client.post(base+"che-doi", json=payload).is_success                    # tính thử vẫn được
    assert client.post(base+"che-doi?ap_dung=true", json=payload).status_code == 403
    r = client.post(m, json=dict(username="xx1", password="12345678", role="xem")); assert r.status_code == 403, r.text
    assert client.get("/w/2/items").status_code == 404                              # kho B không được mời
    assert client.post("/password", json=dict(old="sai-mat-khau", new="nv1-pass2")).status_code == 400
    assert client.post("/password", json=dict(old="nv1-pass1", new="nv1-pass2")).is_success
    assert client.post("/login", json=dict(username="nv1", password="nv1-pass2")).is_success
    assert client.post("/login", json={**credentials, "username": "other"}).is_success
    d = client.post(base+"nhap", json=dict(item=items[0]["code"], sl=1)).json()["doc_id"]
    assert client.get(base+f"phieu/{d}").json()["nguoi"] == "other"                 # người lập = tài khoản
    assert client.put(m+"/nv1", json=dict(role="thu_kho")).status_code == 403       # thủ kho không quản lý người
    assert client.post(base+f"phieu/{d}/huy").status_code == 403                    # hoàn phiếu: cần quản lý
    assert client.put(base+"items/"+items[0]["code"], json=dict(min_ton=1)).status_code == 403
    assert client.post(base+"kiem-ke?ap_dung=true", json=[]).status_code == 403
    assert client.put("/warehouses/1", json=dict(name="X")).status_code == 403
    assert client.delete("/warehouses/1").status_code == 403
    assert client.post("/login", json=credentials).is_success
    assert client.put(m+"/nv1", json=dict(role="quan_ly")).is_success
    assert client.delete(m+"/other").is_success
    assert client.post("/login", json={**credentials, "username": "other"}).is_success
    assert client.get(base+"items").status_code == 404
    assert client.post("/login", json=credentials).is_success
    print("OK — người dùng, vai trò, chỉ xem, đổi mật khẩu, người lập phiếu")

    # chuyển kho: kho A (1) -> kho B (2), hai phiếu đối ứng ghi cùng lúc
    code = items[0]["code"]
    ton = lambda w: next((i["ton"] for i in client.get(f"/w/{w}/items").json() if i["code"] == code), None)
    t1 = ton(1)
    kho = client.get(base+"cac-kho").json()
    assert [(k["id"], k["hien_tai"]) for k in kho] == [(1, True), (2, False)] and "file" not in kho[0]
    r = client.post(base+"dieu-chuyen", json=dict(den=2, item=code, sl=5, note="cấp công trình")).json()
    assert ton(1) == t1 - 5 and ton(2) == 5
    den = client.get("/w/2/phieu").json()[0]
    assert (den["nhan"], den["khach"], den["ck_phieu"]) == ("Chuyển kho đến", "A", r["doc_id"])
    assert client.get(base+"dieu-chuyen").json()[0]["ck_phieu"] == r["doc_den"]
    assert client.post("/w/2/dieu-chuyen", json=dict(den=1, item=code, sl=2)).is_success   # chuyển ngược
    assert ton(1) == t1 - 3 and ton(2) == 3
    assert client.post(base+"dieu-chuyen", json=dict(den=2, item=code, sl=10**9)).status_code == 409
    assert client.post(base+"dieu-chuyen", json=dict(den=1, item=code, sl=1)).status_code == 400
    assert client.post(base+"dieu-chuyen", json=dict(den=99, item=code, sl=1)).status_code == 404
    assert client.post(base+f"phieu/{r['doc_id']}/huy").status_code == 409                 # không hoàn một phía
    assert [(k["id"], k["ton"]) for k in client.get(base+f"ton-cac-kho/{code}").json()] == [(1, t1 - 3), (2, 3)]
    assert client.post("/login", json=dict(username="nv1", password="nv1-pass2")).is_success
    assert client.post(base+"dieu-chuyen", json=dict(den=2, item=code, sl=1)).status_code == 404  # không vào được kho B
    assert client.post("/login", json=credentials).is_success
    assert client.post("/warehouses/2/members", json=dict(username="nv1", role="xem")).is_success
    assert client.post("/login", json=dict(username="nv1", password="nv1-pass2")).is_success
    assert client.post(base+"dieu-chuyen", json=dict(den=2, item=code, sl=1)).status_code == 403  # chỉ xem kho B
    assert client.post("/login", json=credentials).is_success
    # đổi tên / xóa kho
    assert client.put("/warehouses/1", json=dict(name="B")).status_code == 409          # trùng tên kho khác
    assert client.put("/warehouses/1", json=dict(name="A mới")).is_success
    assert client.get("/warehouses").json()["list"][0]["name"] == "A mới"
    assert client.put("/warehouses/1", json=dict(name="A")).is_success
    wc = client.post("/warehouses", json=dict(name="C")).json()["id"]
    assert client.post("/warehouses/%d/members" % wc, json=dict(username="nv1", role="quan_ly")).is_success
    assert client.post("/login", json=dict(username="nv1", password="nv1-pass2")).is_success
    assert client.put("/warehouses/%d" % wc, json=dict(name="C2")).is_success         # quản lý đổi tên được
    assert client.delete("/warehouses/%d" % wc).status_code == 403                    # nhưng không xóa được
    assert client.post("/login", json=credentials).is_success
    n_file = len(list(Path(tmp).glob("*.db")))
    assert client.delete("/warehouses/%d" % wc).is_success
    assert len(list(Path(tmp).glob("*.db"))) == n_file - 1
    assert client.get("/w/%d/items" % wc).status_code == 404
    assert [w["name"] for w in client.get("/warehouses").json()["list"]] == ["A", "B"]
    print("OK — chuyển kho giữa hai kho, tồn các kho, phân quyền kho nhận, đổi tên / xóa kho")

    # quản trị viên: không tự đăng ký / bị thêm qua web được; tạo bằng tao_admin.py thì thấy và ghi được mọi kho
    import subprocess
    import sys
    admin = dict(username="admin", password="quan-tri-123")
    assert client.post("/signup", json=admin).status_code == 403
    assert client.post("/warehouses/1/members", json=dict(username="admin", password="x-12345678", role="xem")).status_code == 403
    env = {k: v for k, v in os.environ.items() if not k.startswith("TURSO_")}
    subprocess.run([sys.executable, "tao_admin.py"], env={**env, "MAT_KHAU": admin["password"]}, check=True,
                   cwd=Path(__file__).parent, capture_output=True)
    assert client.post("/login", json=admin).is_success
    tat_ca = client.get("/warehouses").json()["list"]
    assert len(tat_ca) == 2 and all(w["role"] == "chu" for w in tat_ca), tat_ca
    assert client.get(base+"toi").json()["role"] == "chu"
    assert client.post(base+"nhap", json=dict(item=items[0]["code"], sl=1)).is_success
    assert client.get("/warehouses/1/members").is_success
    print("OK — tài khoản quản trị thấy và thao tác được mọi kho")

    # hồ sơ, avatar, ảnh bìa: đúng người đúng quyền, chỉ nhận ảnh thật, xoá kho thì dọn ảnh
    jpg, svg = b"\xff\xd8\xff" + b"0" * 500, b"<svg onload=alert(1)>"
    nguoi = {}
    for u in ("lan", "minh"):
        nguoi[u] = TestClient(app.app)
        assert nguoi[u].post("/signup", json=dict(username=u, password="12345678")).is_success
    lan, minh = nguoi["lan"], nguoi["minh"]
    wid = lan.post("/warehouses", json=dict(name="Kho ảnh")).json()["id"]
    k = lan.get(f"/w/{wid}/tong-quan").json()["chi_so"]
    assert None not in k.values(), k                                                   # kho trống không được ra null
    assert lan.put("/ho-so", json=dict(ten=" Chị Lan ", ava="m3")).json() == dict(ten="Chị Lan", ava="m3", bia="")
    assert lan.put("/ho-so", json=dict(ava="up:abc")).status_code == 422
    assert lan.put("/ho-so", json=dict(bia="../kho.db")).status_code == 422
    assert lan.put("/anh/ava", content=svg).status_code == 400
    assert lan.put("/anh/ava", content=b"\xff\xd8\xff" + b"0" * 400_000).status_code in (400, 413)
    assert lan.put("/anh/ava", content=jpg).json()["ava"].startswith("up:")
    anh = minh.get("/anh/ava/u-lan")
    assert anh.content == jpg and anh.headers["content-type"] == "image/jpeg" and "private" in anh.headers["cache-control"]
    assert TestClient(app.app).get("/anh/ava/u-lan").status_code == 401
    assert lan.put(f"/anh/bia?wid={wid}", content=jpg).is_success and lan.get(f"/anh/bia/w-{wid}").content == jpg
    assert minh.get(f"/anh/bia/w-{wid}").status_code == 404 and minh.put(f"/anh/bia?wid={wid}", content=jpg).status_code == 404
    assert lan.post(f"/warehouses/{wid}/members", json=dict(username="minh", role="thu_kho")).is_success
    assert minh.get(f"/anh/bia/w-{wid}").content == jpg
    assert minh.put(f"/warehouses/{wid}/bia", json=dict(bia="tu-msb.jpg")).status_code == 403
    assert [x["ten"] for x in minh.get(f"/warehouses/{wid}/members").json()] == ["Chị Lan", ""]
    w = minh.get("/warehouses").json()["list"][0]
    assert (w["so_ma"], w["thieu"], w["cuoi"]) == (0, 0, None) and w["bia"].startswith("up:")
    assert lan.put("/ho-so", json=dict(ava="")).json()["ten"] == "Chị Lan" and minh.get("/anh/ava/u-lan").status_code == 404
    assert lan.delete(f"/warehouses/{wid}").is_success
    lai = lan.post("/warehouses", json=dict(name="Kho mới")).json()["id"]
    assert lan.get(f"/anh/bia/w-{lai}").status_code == 404 and lan.get("/warehouses").json()["list"][0]["bia"] == ""
    assert "max-age" in lan.get("/img/logo.png").headers["cache-control"] and lan.get("/warehouses").headers["cache-control"] == "no-store"
    print("OK — hồ sơ, avatar, ảnh bìa, phân quyền ảnh, lưu đệm")

    # nhập sai quá 5 lần thì khoá, kể cả mật khẩu đúng; máy khác và tài khoản khác không bị ảnh hưởng
    import sqlite3
    import accounts
    sai = dict(username="nv1", password="sai-mat-khau")
    dung = dict(username="nv1", password="nv1-pass2")
    for _ in range(4):
        assert client.post("/login", json=sai).status_code == 401
    assert client.post("/login", json=dung).is_success                                # đăng nhập đúng thì đếm lại
    assert [client.post("/login", json=sai).status_code for _ in range(6)] == [401]*5 + [429]
    r = client.post("/login", json=dung)
    assert r.status_code == 429 and 0 < int(r.headers["retry-after"]) <= accounts.SAI_CUA_SO, r.text
    assert client.post("/password", json=dict(old="nv1-pass2", new="nv1-pass3")).status_code == 429
    assert client.post("/login", json=credentials).is_success

    def tu_may(ip):
        async def asgi(scope, receive, send):
            await app.app({**scope, "client": (ip, 1)}, receive, send)
        return TestClient(asgi)

    may_khac = tu_may("10.0.0.9")
    assert may_khac.post("/login", json=dung).is_success
    ma = [may_khac.post("/login", json=dict(username=f"do{i}", password="12345678")).status_code for i in range(31)]
    assert ma == [401]*30 + [429]                                                     # dò nhiều tài khoản từ một máy
    from concurrent.futures import ThreadPoolExecutor
    may_ba = tu_may("10.0.0.10")
    with ThreadPoolExecutor(12) as ex:                                               # gửi song song không lách được
        ma = list(ex.map(lambda _: may_ba.post("/login", json=sai).status_code, range(12)))
    assert sorted(ma) == [401]*5 + [429]*7, ma
    os.environ["VERCEL"] = "1"                                                       # Vercel: phân biệt máy theo x-real-ip
    ma = [may_ba.post("/login", json=sai, headers={"x-real-ip": ip}).status_code for ip in ["7.7.7.7"]*6 + ["8.8.8.8"]]
    del os.environ["VERCEL"]
    assert ma == [401]*5 + [429, 401], ma
    with sqlite3.connect(os.environ["KHO_DB"] + ".accounts.db") as c:
        c.execute("UPDATE login_fails SET ts=ts-?", (accounts.SAI_CUA_SO,))
    assert client.post("/login", json=dung).is_success                                # hết 15 phút tự mở
    assert client.post("/login", json=credentials).is_success
    assert [client.post("/login", json=sai).status_code for _ in range(6)] == [401]*5 + [429]
    assert client.post("/login", json=admin).is_success
    assert client.put("/users/nv1/password", json=dict(new="nv1-pass2")).is_success   # quản trị đặt lại thì mở khoá luôn
    assert client.post("/login", json=dung).is_success
    assert client.post("/login", json=credentials).is_success
    print("OK — giới hạn nhập sai mật khẩu theo tài khoản, theo máy, gửi song song, tự mở lại")

    # sao lưu tự chạy khi máy chủ khởi động; giải nén ra thư mục mới là dùng được
    import json
    import time
    import zipfile
    import backup
    bk = Path(tmp) / "backup"
    bk.mkdir()
    for i in range(1, 32):
        (bk / f"kho-2020-01-{i:02}.zip").touch()
    (bk / "ghi-chu.zip").touch()
    assert lan.put("/anh/ava", content=jpg).is_success                                # ảnh tải lên cũng phải có trong bản sao lưu
    with TestClient(app.app):
        het = time.time() + 20
        while not list(bk.glob("kho-202[1-9]*")) and time.time() < het:
            time.sleep(.05)
    ban = sorted(bk.glob("kho-*.zip"))
    zip_moi = backup.sao_luu(os.environ["KHO_DB"])                                    # chạy lại trong ngày: thay bản cũ
    assert zip_moi == ban[-1].resolve() and not list(bk.glob(".tam-*"))
    con = sorted(bk.glob("kho-*.zip"))
    assert len(con) == backup.GIU and con[0].name == "kho-2020-01-03.zip" and (bk / "ghi-chu.zip").exists()
    moi = Path(tmp) / "phuc-hoi"
    zipfile.ZipFile(zip_moi).extractall(moi)
    ma = ("import sys,json,app;from fastapi.testclient import TestClient as T;c=T(app.app);"
          "assert c.post('/login',json=json.loads(sys.argv[1])).is_success;"
          "print(json.dumps([c.get(f'/w/{w}/items').json() for w in (1,2)]))")
    out = subprocess.run([sys.executable, "-c", ma, json.dumps(credentials)], capture_output=True, text=True,
                         env={**os.environ, "KHO_DB": str(moi / "kho.db"), "PYTHONIOENCODING": "utf-8"})
    assert out.returncode == 0, out.stderr
    with accounts.closing(sqlite3.connect(moi / "anh.db")) as c:
        assert c.execute("SELECT data FROM anh WHERE khoa='ava-u-lan'").fetchone()[0] == jpg
    assert json.loads(out.stdout) == [client.get(f"/w/{w}/items").json() for w in (1, 2)]
    # kho đang bị ghi: sao lưu nhường, không để lại bản dở, bản cũ còn nguyên
    truoc = zip_moi.read_bytes()
    with accounts.closing(sqlite3.connect(os.environ["KHO_DB"] + ".accounts.db", isolation_level=None)) as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            backup.sao_luu(os.environ["KHO_DB"])
            raise AssertionError("phải báo khoá")
        except sqlite3.OperationalError:
            pass
    assert zip_moi.read_bytes() == truoc and not list(bk.glob(".tam-*"))
    assert client.post(base+"nhap", json=dict(item=code, sl=1)).is_success            # khoá đã nhả
    print("OK — sao lưu tự động, giữ 30 bản, phục hồi, nhường khi kho bận")

    from fastapi import FastAPI
    from accounts import portal

    def demo_client(path):
        stock = FastAPI()

        @stock.get("/items")
        def items():
            return app.items()
        stock.get("/don")(app.ds_don)
        stock.get("/dieu-chuyen")(app.ds_dieu_chuyen)

        return TestClient(portal(stock, path, app.init, app.db, demo=True),
                          base_url="https://testserver")

    assert client.get("/warehouses").json()["demo"] is False
    for instance in ("one", "two"):
        path = os.path.join(tmp, instance+".db")
        guest = demo_client(path)
        login = guest.get("/warehouses").json()["demo"]
        assert guest.post("/signup", json=credentials).status_code == 403
        assert guest.post("/login", json=credentials).status_code == 401
        assert guest.post("/login", json=login).is_success
        stores = guest.get("/warehouses").json()["list"]
        assert [(w["id"], w["name"]) for w in stores] == [(2, "Kho công trình Quang Minh"), (1, "Kho mẫu ETHT")]
        assert len(guest.get("/w/1/don").json()) == 11 and len(guest.get("/w/2/dieu-chuyen").json()) == 3
        assert len(guest.get("/w/1/items").json()) == len(items)
        assert guest.post("/logout").is_success
        assert guest.get("/w/1/items").status_code == 401
        guest = demo_client(path)
        assert guest.post("/login", json=login).is_success
        assert guest.get("/warehouses").json()["list"] == stores
    print("OK — tài khoản mẫu trên hai máy chủ tạm, đăng xuất và đăng nhập lại")

    # điện thoại: trang công khai, giữ đăng nhập 30 ngày, quét tem khi chưa đăng nhập
    client.post("/logout")
    for duong, kieu in (("/huong-dan", "text/html"), ("/sw.js", "text/javascript"),
                        ("/.well-known/assetlinks.json", "application/json"),
                        ("/kho-etht.apk", "application/vnd.android.package-archive")):
        r = client.get(duong)
        assert r.status_code == 200 and r.headers["content-type"].startswith(kieu), duong
    html = {"accept": "text/html"}
    assert client.get("/w/1/", headers=html, follow_redirects=False).headers["location"] == "/?ve=/w/1/"
    assert client.get("/w/1/items", headers=html, follow_redirects=False).headers["location"] == "/"
    assert "Max-Age=43200" in client.post("/login", json=credentials).headers["set-cookie"]
    assert "Max-Age=2592000" in client.post("/login", json={**credentials, "nho": True}).headers["set-cookie"]
    print("OK — trang công khai, giữ đăng nhập, quét tem khi chưa đăng nhập")

    # quản trị viên đặt lại mật khẩu; chủ kho thì không
    moi = dict(new="mat-khau-moi")
    assert client.put("/users/nv1/password", json=moi).status_code == 403
    import hashlib, sqlite3
    with sqlite3.connect(os.environ["KHO_DB"] + ".accounts.db") as c:
        c.execute("INSERT OR REPLACE INTO users VALUES('admin',?,?)",
                  (b"s", hashlib.pbkdf2_hmac("sha256", b"quan-tri-1", b"s", 600000)))
    c.close()
    ad, nv = TestClient(app.app), TestClient(app.app)
    assert ad.post("/login", json=dict(username="admin", password="quan-tri-1")).is_success
    assert ad.put("/users/admin/password", json=moi).status_code == 403
    assert ad.put("/users/khong-co/password", json=moi).status_code == 404
    assert ad.put("/users/other/password", json=dict(new="ngan")).status_code == 422
    assert ad.put("/users/other/password", json=moi).is_success
    assert nv.post("/login", json={**credentials, "username": "other"}).status_code == 401
    assert nv.post("/login", json=dict(username="other", password=moi["new"])).is_success
    print("OK — quản trị viên đặt lại mật khẩu")
