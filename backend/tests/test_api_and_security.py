"""
REST/WebSocket contract and security (report sections 3.5, 5.3, 5.4, 6.5).
"""
from tests.conftest import PHONE_KEY, token


# ---------------------------------------------------------------- access control
def test_no_token_401_wrong_role_403_valid_200(public, admin):
    assert public.get("/api/v1/nodes").status_code == 401
    op = token(public)
    assert public.get("/api/v1/nodes", headers=op).status_code == 200
    # Operator token on the admin API -> 403 (and an audit row is written)
    assert admin.get("/admin/v1/health", headers=op).status_code == 403
    adm = token(admin, "admin", "adminpw", "/admin/v1/auth/login")
    audit = admin.get("/admin/v1/audit", headers=adm).json()["items"]
    assert any(a["outcome"] == "denied" for a in audit)


def test_error_format_is_consistent(public):
    r = public.post("/api/v1/operations", json={"name": "x"}, headers=token(public))
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "VALIDATION_ERROR" and r.json()["error"]["field"] == "name"
    r = public.post("/api/v1/auth/login", json={"username": "op", "password": "nope"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "UNAUTHORIZED"


def test_login_is_rate_limited(public):
    codes = [public.post("/api/v1/auth/login", json={"username": "op", "password": "bad"}).status_code for _ in range(12)]
    assert codes[:10] == [401] * 10 and codes[-1] == 429


# ------------------------------------------------------------- public vs private
def test_admin_routes_do_not_exist_on_the_public_app(public, admin):
    assert public.get("/admin/v1/health").status_code == 404
    assert public.post("/admin/v1/nodes/NODE-01/revoke").status_code in (404, 405)
    assert public.get("/docs").status_code == 404                 # Swagger off on the public edge
    adm = token(admin, "admin", "adminpw", "/admin/v1/auth/login")
    assert admin.get("/admin/v1/health", headers=adm).status_code == 200


# -------------------------------------------------------------------- operations
def test_operation_lifecycle_and_conflicts(public):
    op = token(public)
    created = public.post("/api/v1/operations", json={"name": "Flood search", "heartbeatTimeoutS": 40}, headers=op)
    assert created.status_code == 201
    oid = created.json()["id"]
    assert public.patch(f"/api/v1/operations/{oid}", json={"status": "Live"}, headers=op).status_code == 200
    assert public.patch(f"/api/v1/operations/{oid}", json={"status": "Draft"}, headers=op).status_code == 409
    assert public.patch(f"/api/v1/operations/{oid}", json={"status": "Ended"}, headers=op).status_code == 200
    assert public.patch(f"/api/v1/operations/{oid}", json={"status": "Live"}, headers=op).status_code == 409
    # an Operator cannot edit an operation created by someone else (OP-001 belongs to admin)
    assert public.patch("/api/v1/operations/OP-001", json={"name": "x"}, headers=op).status_code == 403
    assert public.get("/api/v1/operations/OP-999", headers=op).status_code == 404


# ------------------------------------------------------------------ phone ingest
def _fix(seq):
    return {"operationId": "OP-001", "seq": seq, "timestamp": 1_793_000_000_000 + seq * 1000,
            "coords": {"latitude": 7.85, "longitude": 125.32, "accuracy": 8}, "batteryLevel": 0.5}


def test_phone_ingest_requires_its_own_credential(public, admin):
    assert public.post("/api/v1/ingest/location", json=_fix(1)).status_code == 401
    bad = {"X-Node-Id": "NODE-01", "X-Node-Key": "wrong"}
    assert public.post("/api/v1/ingest/location", json=_fix(1), headers=bad).status_code == 401
    good = {"X-Node-Id": "NODE-01", "X-Node-Key": PHONE_KEY}
    r = public.post("/api/v1/ingest/location", json=_fix(1), headers=good)
    assert r.status_code == 202 and r.json()["result"] == "accepted"
    # Admin revokes the phone -> blocked immediately
    adm = token(admin, "admin", "adminpw", "/admin/v1/auth/login")
    assert admin.post("/admin/v1/nodes/NODE-01/revoke", headers=adm).status_code == 200
    assert public.post("/api/v1/ingest/location", json=_fix(2), headers=good).status_code == 401
    # Re-issue -> new key works, old key does not
    new_key = admin.post("/admin/v1/nodes/NODE-01/credential", headers=adm).json()["nodeKey"]
    assert public.post("/api/v1/ingest/location", json=_fix(3),
                       headers={"X-Node-Id": "NODE-01", "X-Node-Key": new_key}).status_code == 202


def test_phone_bad_payload_is_400(public):
    good = {"X-Node-Id": "NODE-01", "X-Node-Key": PHONE_KEY}
    bad = _fix(1); bad["coords"]["latitude"] = 123
    r = public.post("/api/v1/ingest/location", json=bad, headers=good)
    assert r.status_code == 400 and r.json()["error"]["field"] == "coords.latitude"


# --------------------------------------------------------------- history & export
def test_history_pagination_and_csv(public):
    good = {"X-Node-Id": "NODE-01", "X-Node-Key": PHONE_KEY}
    for i in range(1, 8):
        public.post("/api/v1/ingest/location", json=_fix(i), headers=good)
    op = token(public)
    page = public.get("/api/v1/responders/RESP-001/track?page=2&limit=3", headers=op).json()
    assert page["total"] == 7 and len(page["items"]) == 3 and page["page"] == 2
    csv = public.get("/api/v1/operations/OP-001/export?format=csv", headers=op)
    assert csv.status_code == 200 and csv.text.count("ResponderLocationUpdated") == 7


# ---------------------------------------------------------------------- websocket
def test_websocket_rejects_bad_token_and_sends_snapshot(public):
    import pytest
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with public.websocket_connect("/ws/live?token=nope") as ws:
            ws.receive_json()
    tok = token(public)["Authorization"][7:]
    with public.websocket_connect(f"/ws/live?token={tok}") as ws:
        first = ws.receive_json()
        assert first["type"] == "snapshot" and {n["nodeId"] for n in first["nodes"]} >= {"NODE-01", "NODE-03"}
        public.post("/api/v1/ingest/location", json=_fix(1), headers={"X-Node-Id": "NODE-01", "X-Node-Key": PHONE_KEY})
        msgs = [ws.receive_json() for _ in range(2)]
        assert any(m["type"] == "node.update" and m["node"]["nodeId"] == "NODE-01" for m in msgs)


# ---------------------------------------------------------- phone over WebSocket
def test_phone_websocket_ingest_acks_in_order_and_rejects_bad_key(public):
    import pytest
    from starlette.websockets import WebSocketDisconnect
    with public.websocket_connect("/ws/ingest") as ws:
        ws.send_json({"type": "auth", "nodeId": "NODE-01", "nodeKey": "wrong"})
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 4401
    with public.websocket_connect("/ws/ingest") as ws:
        ws.send_json({"type": "auth", "nodeId": "NODE-01", "nodeKey": PHONE_KEY})
        assert ws.receive_json() == {"type": "ready", "nodeId": "NODE-01"}
        ws.send_json({"id": 1, "kind": "location", "body": _fix(1)})
        assert ws.receive_json() == {"ack": 1, "result": "accepted"}
        ws.send_json({"id": 2, "kind": "location", "body": _fix(1)})          # same seq again
        assert ws.receive_json() == {"ack": 2, "result": "duplicate"}
        bad = _fix(3); bad["coords"]["longitude"] = 500
        reply = ws.send_json({"id": 3, "kind": "location", "body": bad}) or ws.receive_json()
        assert reply["ack"] == 3 and reply["code"] == 400 and "longitude" in reply["error"]
        hb = {"operationId": "OP-001", "seq": 4, "timestamp": 1_793_000_009_000, "batteryLevel": 0.4}
        ws.send_json({"id": 4, "kind": "heartbeat", "body": hb})
        assert ws.receive_json() == {"ack": 4, "result": "accepted"}
