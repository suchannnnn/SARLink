"""
Test setup: a throw-away SQLite database, MQTT off, fresh demo data per test.
Run from backend/:   python -m pytest -v
"""
import os
import tempfile

_tmp = tempfile.mkdtemp()
os.environ.update(DATABASE_URL=f"sqlite:///{_tmp}/test.db", MQTT_ENABLED="false",
                  JWT_SECRET="test-secret-0123456789abcdef0123456789abcdef", MONITOR_INTERVAL_S="3600")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db, ratelimit  # noqa: E402
from app.db import session_scope  # noqa: E402
from app.models import Node, Operation, Responder, User  # noqa: E402
from app.runtime import tracking  # noqa: E402
from app.security import hash_node_secret, hash_password  # noqa: E402
from app.services.tracking import Stats  # noqa: E402

PHONE_KEY = "abc123abc123abc123abc123"


@pytest.fixture(autouse=True)
def fresh_db():
    from app import models  # noqa: F401
    db.Base.metadata.drop_all(db.engine)
    db.create_all()
    with session_scope() as s:
        s.add_all([User(username="admin", password_hash=hash_password("adminpw"), role="Admin"),
                   User(username="op", password_hash=hash_password("oppw"), role="Operator")])
        s.add_all([Responder(id="RESP-001", name="Phone Person", team="Alpha"),
                   Responder(id="RESP-003", name="Bot Person", team="Alpha"),
                   Responder(id="RESP-004", name="Bot Two", team="Bravo")])
        s.flush()
        s.add_all([Node(id="NODE-01", responder_id="RESP-001", kind="real", credential_hash=hash_node_secret(PHONE_KEY)),
                   Node(id="NODE-03", responder_id="RESP-003", kind="simulated"),
                   Node(id="NODE-04", responder_id="RESP-004", kind="simulated")])
        s.add_all([Operation(id="OP-001", name="Live op", status="Live", created_by=1, heartbeat_timeout_s=30, stale_after_s=15),
                   Operation(id="OP-002", name="Draft op", status="Draft", created_by=1)])
    tracking.nodes.clear()
    tracking.ops.clear()
    tracking.stats = Stats()
    tracking._recent_ids.clear()
    tracking._recent_set.clear()
    ratelimit.reset()
    tracking.load()
    yield


@pytest.fixture
def public():
    from app.public import app
    with TestClient(app) as c:
        yield c


@pytest.fixture
def admin():
    from app.admin import app
    with TestClient(app) as c:
        yield c


def token(client, user="op", pw="oppw", path="/api/v1/auth/login"):
    r = client.post(path, json={"username": user, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['accessToken']}"}
