from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from main import create_app

KEY="test-key-not-for-deploy"
HEADERS={"X-Demo-Key":KEY}

@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(f"sqlite:///{tmp_path/'test.db'}",KEY)) as c:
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
    assert client.get("/v1/orders").status_code==401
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
        o=create(c)
    with TestClient(create_app(url,KEY)) as c:
        assert c.get(f"/v1/orders/{o['id']}",headers=HEADERS).json()==o
