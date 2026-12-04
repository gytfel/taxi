from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from main import create_app

KEY="test-key-not-for-deploy"
HEADERS={"X-Demo-Key":KEY}
PASSWORD="testing-only-password-123"

def account(c,email="passenger@example.test",role="passenger"):
    r=c.post("/v1/auth/register",headers=HEADERS,json={"email":email,"password":PASSWORD,"name":"Test","role":role})
    assert r.status_code==201,r.text
    return {"Authorization":"Bearer "+r.json()["access_token"],**HEADERS}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(f"sqlite:///{tmp_path/'test.db'}",KEY)) as c:
        c.headers.update(account(c))
        yield c

def payload(**kw):
    return {"request_id":str(uuid4()),"from_id":0,"to_id":2,"tariff":0,"coin":"USDT",**kw}

def create(client, p=None):
    r=client.post("/v1/orders",json=p or payload(),headers=HEADERS)
    assert r.status_code==201,r.text
    return r.json()

def change(client,o,action="advance"):
    return client.post(f"/v1/orders/{o['id']}/transition",headers=HEADERS,
                       json={"action":action,"expected_step":o["step"]})

def test_auth_and_health(client):
    assert client.get("/health").json()["mode"]=="demo"
    assert client.get("/v1/orders",headers={"Authorization":""}).status_code==401
    assert client.get("/v1/catalog",headers=HEADERS).status_code==200

def test_prices(client):
    for a in range(5):
        for b in range(5):
            if a==b: continue
            for t in range(3):
                for coin,rate in [("USDT",90),("USDC",90),("TON",270)]:
                    r=client.post("/v1/quote",headers=HEADERS,json={"from_id":a,"to_id":b,"tariff":t,"coin":coin})
                    assert r.status_code==200
                    q=r.json()
                    assert q["rub"]==q["driver"]+q["fee"]
                    assert abs(float(q["crypto"])*rate-q["rub"])<=.014
    assert client.post("/v1/quote",headers=HEADERS,json=payload(to_id=0)).status_code==422

def test_order_idempotency(client):
    p=payload()
    a=create(client,p)
    assert create(client,p)["id"]==a["id"]
    assert client.post("/v1/orders",headers=HEADERS,json={**p,"tariff":1}).status_code==409
    assert len(client.get("/v1/orders",headers=HEADERS).json())==1

def test_transitions(client):
    o=create(client)
    assert o["status"]=="searching"
    a=change(client,o).json()
    assert a["status"]=="assigned"
    assert change(client,o).status_code==409
    b=change(client,a).json()
    assert b["status"]=="in_progress"
    assert change(client,b,"cancel").status_code==409
    c=change(client,b).json()
    assert c["status"]=="completed"
    assert c["payout_status"]=="simulated_completed"
    assert change(client,c).status_code==409
    assert client.get(f"/v1/orders/{o['id']}",headers=HEADERS).json()==c

def test_cancel(client):
    o=create(client)
    c=change(client,o,"cancel").json()
    assert c["status"]=="cancelled"
    assert c["payment_status"]=="simulated_void"
    assert change(client,o).status_code==409

def test_persistence(tmp_path):
    url=f"sqlite:///{tmp_path/'persist.db'}"
    with TestClient(create_app(url,KEY)) as c:
        auth=account(c)
        c.headers.update(auth)
        o=create(c)
    with TestClient(create_app(url,KEY)) as c:
        c.headers.update(auth)
        assert c.get(f"/v1/orders/{o['id']}",headers=HEADERS).json()==o

def test_accounts_and_isolation(client):
    own=client.headers.get("Authorization")
    o=create(client)
    other=account(client,"other@example.test")
    assert client.get("/v1/orders",headers=other).json()==[]
    assert client.get(f"/v1/orders/{o['id']}",headers=other).status_code==404
    assert client.post(f"/v1/orders/{o['id']}/transition",headers=other,json={"expected_step":0,"action":"advance"}).status_code==404
    driver=account(client,"driver@example.test","driver")
    assert client.get("/v1/auth/me",headers=driver).json()["role"]=="driver"
    assert client.post("/v1/orders",headers=driver,json=payload()).status_code==403
    assert client.get("/v1/orders",headers=driver).status_code==403
    assert client.get("/v1/auth/me").json()["email"]=="passenger@example.test"
    assert client.headers.get("Authorization")==own

def test_login_logout(client):
    body={"email":"PASSENGER@example.test","password":PASSWORD}
    assert client.post("/v1/auth/login",json={**body,"password":"wrong"}).status_code==401
    r=client.post("/v1/auth/login",json=body)
    assert r.status_code==200
    auth={"Authorization":"Bearer "+r.json()["access_token"],**HEADERS}
    assert client.get("/v1/auth/me",headers=auth).status_code==200
    assert client.post("/v1/auth/logout",headers=auth).status_code==200
    assert client.get("/v1/auth/me",headers=auth).status_code==401
    assert client.post("/v1/auth/register",json={**body,"name":"Duplicate","role":"passenger"}).status_code==409
    assert client.post("/v1/auth/register",json={**body,"email":"new@example.test","name":"Test","role":"admin"}).status_code==422

def test_passwords_and_tokens_not_plaintext(tmp_path):
    import sqlite3
    path=tmp_path/"credentials.db"
    with TestClient(create_app(f"sqlite:///{path}",KEY)) as c:
        auth=account(c)
        with sqlite3.connect(path) as db:
            ph=db.execute("select password_hash from users").fetchone()[0]
            th=db.execute("select token_hash from auth_sessions").fetchone()[0]
            assert PASSWORD not in ph and len(ph)==97
            assert th!=auth["Authorization"].split(" ")[1] and len(th)==64
            db.execute("update auth_sessions set expires_at=0")
            db.commit()
        assert c.get("/v1/auth/me",headers=auth).status_code==401

def test_custom_points(client):
    p={"name":"Test street 10","latitude":50.11,"longitude":8.68}
    d={"name":"Test street 20","latitude":50.12,"longitude":8.69}
    body={"request_id":str(uuid4()),"pickup":p,"destination":d,"tariff":0,"coin":"USDT"}
    q=client.post("/v1/quote",json=body)
    assert q.status_code==200,q.text
    a=create(client,body)
    assert a["pickup"]==p and a["destination"]==d and a["from_id"] is None
    assert a["rub"]==q.json()["rub"]
    assert create(client,body)["id"]==a["id"]
    assert client.get(f"/v1/orders/{a['id']}").json()==a
    assert change(client,a).json()["pickup"]==p
    assert client.post("/v1/orders",json={**body,"pickup":{**p,"name":"different"}}).status_code==409
    for bad in [{**body,"pickup":{**p,"latitude":91}},{**body,"destination":p},{**body,"destination":{"name":"Far","latitude":0,"longitude":0}},{**body,"from_id":0}]:
        assert client.post("/v1/quote",json=bad).status_code==422
    old=create(client)
    assert old["pickup"]["name"]==old["from"] and old["from_id"]==0

def test_road_quote(tmp_path):
    def router(p,d):
        return 12.34,25,[{"latitude":p.latitude,"longitude":p.longitude},{"latitude":d.latitude,"longitude":d.longitude}]
    with TestClient(create_app(f"sqlite:///{tmp_path/'road.db'}",KEY,router=router)) as c:
        c.headers.update(account(c))
        body=payload()
        q=c.post("/v1/road-quote",json=body).json()
        assert q["km"]==12.3 and q["minutes"]==25 and q["source"]=="osrm"
        p={**body,"quote_id":q["quote_id"]}
        o=create(c,p)
        assert o["rub"]==q["rub"] and o["route"]["geometry"]==q["geometry"]
        assert create(c,p)["id"]==o["id"]
        assert c.post("/v1/orders",json={**p,"request_id":str(uuid4()),"tariff":1}).status_code==409
        other=account(c,"road-other@example.test")
        assert c.post("/v1/orders",headers=other,json={**p,"request_id":str(uuid4())}).status_code==409

def test_dispatch_and_tracking(client):
    passenger=dict(client.headers)
    near=account(client,"near@example.test","driver")
    far=account(client,"far@example.test","driver")
    assert client.post("/v1/driver/position",headers=near,json={"latitude":55.754,"longitude":37.621}).status_code==200
    assert client.post("/v1/driver/position",headers=far,json={"latitude":55.78,"longitude":37.65}).status_code==200
    o=create(client,payload(dispatch=True))
    assert o["dispatch"] and o["status"]=="searching"
    assert client.post("/v1/driver/match",headers=far).json() is None
    r=client.post("/v1/driver/match",headers=near)
    assert r.status_code==200,r.text
    assigned=r.json()
    assert assigned["id"]==o["id"] and assigned["status"]=="assigned"
    assert client.post("/v1/driver/match",headers=near).json()["id"]==o["id"]
    assert client.get(f"/v1/orders/{o['id']}").json()["driver_position"]["latitude"]==55.754
    assert change(client,assigned).status_code==403
    path=f"/v1/driver/orders/{o['id']}/transition"
    assert client.post(path,headers=far,json={"expected_step":1,"action":"advance"}).status_code==404
    assert client.post(path,headers=near,json={"expected_step":1,"action":"advance"}).json()["status"]=="in_progress"
    assert client.post(path,headers=near,json={"expected_step":2,"action":"advance"}).json()["status"]=="completed"
    assert client.get("/v1/driver/current",headers=near).json() is None
    assert client.get("/v1/driver/history",headers=near).json()[0]["id"]==o["id"]
    assert client.get(f"/v1/orders/{o['id']}").json()["driver_position"] is None

def test_dispatch_cancellation_and_offline(client):
    d=account(client,"offline@example.test","driver")
    assert client.post("/v1/driver/match",headers=d).status_code==409
    client.post("/v1/driver/position",headers=d,json={"latitude":55.754,"longitude":37.621})
    o=create(client,payload(dispatch=True))
    a=client.post("/v1/driver/match",headers=d).json()
    assert a["id"]==o["id"]
    client.post("/v1/driver/offline",headers=d)
    assert client.get(f"/v1/orders/{o['id']}").json()["driver_position"] is None
    assert change(client,a,"cancel").json()["status"]=="cancelled"
    assert client.get("/v1/driver/current",headers=d).json() is None
    assert client.get("/v1/driver/history",headers=d).json()==[]

def test_admin(client,monkeypatch):
    monkeypatch.delenv("ADMIN_API_KEY",raising=False)
    assert client.get("/v1/admin/overview").status_code==503
    secret="test-admin-key-not-for-real-deployment-123"
    monkeypatch.setenv("ADMIN_API_KEY",secret)
    assert client.get("/v1/admin/overview").status_code==401
    o=create(client)
    for _ in range(3):
        o=change(client,o).json()
    r=client.get("/v1/admin/overview",headers={"Authorization":"Bearer "+secret})
    assert r.status_code==200,r.text
    data=r.json()
    assert data["passengers"]==1 and data["status_counts"]=={"completed":1}
    assert data["demo_turnover_rub"]==o["rub"] and data["demo_fee_rub"]==o["fee"]
    assert "pickup" not in data["orders"][0] and "owner_id" not in data["orders"][0]
    assert client.get("/admin").status_code==200

def test_expired_driver_position(client):
    import time
    from unittest.mock import patch
    d=account(client,"stale@example.test","driver")
    client.post("/v1/driver/position",headers=d,json={"latitude":55.754,"longitude":37.621})
    o=create(client,payload(dispatch=True))
    with patch("main.time.time",return_value=time.time()+46):
        assert client.post("/v1/driver/match",headers=d).status_code==409
        assert client.get(f"/v1/orders/{o['id']}").json()["status"]=="searching"

def test_postgres_concurrent_dispatch():
    import os
    from concurrent.futures import ThreadPoolExecutor
    url=os.getenv("TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Set TEST_POSTGRES_URL to a disposable empty test database")
    with TestClient(create_app(url,KEY)) as c:
        c.headers.update(account(c,"pg-passenger@example.test"))
        driver=account(c,"pg-driver@example.test","driver")
        c.post("/v1/driver/position",headers=driver,json={"latitude":55.754,"longitude":37.621})
        first=create(c,payload(dispatch=True))
        second=create(c,payload(dispatch=True))
        def match():
            return c.post("/v1/driver/match",headers=driver)
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses=list(pool.map(lambda _:match(),range(2)))
        assert all(r.status_code==200 for r in responses)
        current=c.get("/v1/driver/current",headers=driver).json()
        assert current and current["id"] in (first["id"],second["id"])
        orders=c.get("/v1/orders").json()
        assert sum(o["status"]=="assigned" for o in orders)==1
        assert sum(o["status"]=="searching" for o in orders)==1
