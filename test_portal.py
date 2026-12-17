"""Kiểm thử độc lập với dữ liệu tạm. Chạy python test_portal.py."""
import os
import tempfile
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
    assert client.get(base+"items").json() == before
    assert client.post("/logout").is_success
    assert client.get(base+"items").status_code == 401
    assert client.post("/signup", json={**credentials,"username":"other"}).is_success
    assert client.get(base+"items").status_code == 404
    assert client.get("/warehouses").json()["list"] == []
    assert client.post("/login", json=credentials).is_success
    assert client.get(base+"items").json() == before
    print("OK — tài khoản, phân quyền, giao hàng, chế 3 mã và hoàn phiếu")

    from fastapi import FastAPI
    from accounts import portal

    def demo_client(path):
        stock = FastAPI()

        @stock.get("/items")
        def items():
            return app.items()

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
        assert len(stores) == 1 and stores[0]["name"] == "Kho mẫu ETHT"
        assert len(guest.get("/w/1/items").json()) == len(items)
        assert guest.post("/logout").is_success
        assert guest.get("/w/1/items").status_code == 401
        guest = demo_client(path)
        assert guest.post("/login", json=login).is_success
        assert guest.get("/warehouses").json()["list"] == stores
    print("OK — tài khoản mẫu trên hai máy chủ tạm, đăng xuất và đăng nhập lại")
