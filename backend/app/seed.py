"""
seed.py - create the tables and the demo data.

    python -m app.seed            create tables + demo data (safe to re-run)
    python -m app.seed --reset    DROP everything first (deletes all history!)

Creates: 2 users (admin, operator), 10 responders, 10 nodes
(NODE-01/02 = real phones, NODE-03..10 = bots), operation OP-001 set to Live,
and phone credentials for NODE-01 and NODE-02 (printed once).
"""
import argparse
import os

from sqlalchemy import select

from . import db
from .db import session_scope, to_db, utcnow
from .models import Node, Operation, Responder, User
from .security import hash_node_secret, hash_password, new_node_secret

RESPONDERS = [
    ("RESP-001", "M. Dela Cruz", "Alpha", "Team Leader"),
    ("RESP-002", "A. Santos", "Alpha", "Medic"),
    ("RESP-003", "J. Reyes", "Alpha", "Rescuer"),
    ("RESP-004", "K. Bautista", "Alpha", "Rescuer"),
    ("RESP-005", "R. Garcia", "Alpha", "Rescuer"),
    ("RESP-006", "L. Mendoza", "Bravo", "Team Leader"),
    ("RESP-007", "P. Ramos", "Bravo", "Medic"),
    ("RESP-008", "C. Villanueva", "Bravo", "Rescuer"),
    ("RESP-009", "D. Castillo", "Bravo", "Rescuer"),
    ("RESP-010", "E. Flores", "Bravo", "Rescuer"),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="drop all tables first")
    ap.add_argument("--admin-password", default=os.getenv("SEED_ADMIN_PASSWORD", "Admin#2026"))
    ap.add_argument("--operator-password", default=os.getenv("SEED_OPERATOR_PASSWORD", "Operator#2026"))
    args = ap.parse_args()

    from . import models  # noqa: F401
    if args.reset:
        db.Base.metadata.drop_all(db.engine)
        print("dropped all tables")
    db.create_all()

    phone_keys = {}
    with session_scope() as s:
        for username, pw, role, name in (("admin", args.admin_password, "Admin", "SARLink Admin"),
                                         ("operator", args.operator_password, "Operator", "Incident Operator")):
            if not s.scalar(select(User).where(User.username == username)):
                s.add(User(username=username, full_name=name, password_hash=hash_password(pw), role=role))
                print(f"user {username:9s} role {role:8s} password {pw}")
        for i, (rid, name, team, pos) in enumerate(RESPONDERS, start=1):
            if not s.get(Responder, rid):
                s.add(Responder(id=rid, name=name, team=team, position=pos))
            nid = f"NODE-{i:02d}"
            if not s.get(Node, nid):
                kind = "real" if i <= 2 else "simulated"
                node = Node(id=nid, responder_id=rid, kind=kind,
                            label="Android phone (GPS)" if kind == "real" else "Python bot")
                if kind == "real":
                    key = new_node_secret()
                    node.credential_hash = hash_node_secret(key)
                    node.credential_issued_at = to_db(utcnow())
                    phone_keys[nid] = key
                s.add(node)
        s.flush()
        if not s.get(Operation, "OP-001"):
            s.add(Operation(id="OP-001", name="Demo SAR Operation", area="Bukidnon (demo area)",
                            description="Defense demo: 2 real GPS phones + 8 simulated bots",
                            status="Live", started_at=to_db(utcnow()), created_by=1))
            print("operation OP-001 created and set to Live")

    if phone_keys:
        print("\nPHONE CREDENTIALS (shown once; enter them on the phone page at pairing):")
        for nid, key in phone_keys.items():
            print(f"  {nid}  key: {key}")
        print("Lost one? Rotate it from the admin app: POST /admin/v1/nodes/NODE-01/credential")
    print("\nseed complete")


if __name__ == "__main__":
    main()
