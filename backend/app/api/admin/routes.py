"""
/admin/v1/... - the PRIVATE admin API (served only by app/admin.py on the
Tailscale interface, port 8001; never tunneled).

Two locks on every route: the network (only tailnet devices can reach port
8001) AND the Admin role in the token.
"""
import socket

import httpx
from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ...config import get_settings
from ...db import get_db, iso, to_db, utcnow
from ...errors import ApiError
from ...models import AuditLog, InvalidMessage, Node
from ...ratelimit import limit
from ...schemas import LoginIn
from ...security import ADMIN, CurrentUser, client_ip, hash_node_secret, new_node_secret
from ...services import audit
from ...services.history import page_args
from ..public.auth import login_user

router = APIRouter(prefix="/admin/v1", tags=["admin"])


@router.post("/auth/login", dependencies=[Depends(limit("admin-login", 10))])
def admin_login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    return login_user(body, request, db, "admin")


@router.post("/nodes/{node_id}/credential", status_code=201)
def issue_credential(node_id: str, request: Request, db: Session = Depends(get_db),
                     user: CurrentUser = Depends(ADMIN)):
    """Issue or rotate a phone's credential. The secret is shown ONCE; only its hash is stored."""
    node = db.get(Node, node_id)
    if not node:
        raise ApiError(404, f"node {node_id} not found")
    secret = new_node_secret()
    node.credential_hash = hash_node_secret(secret)
    node.credential_issued_at = to_db(utcnow())
    node.revoked = False
    db.commit()
    audit.write(user.username, "credential:issue", "success", client_ip(request), node_id)
    return {"nodeId": node_id, "nodeKey": secret, "issuedAt": iso(node.credential_issued_at),
            "note": "Enter this key on the phone at pairing. It will not be shown again."}


@router.post("/nodes/{node_id}/revoke")
def revoke(node_id: str, request: Request, db: Session = Depends(get_db), user: CurrentUser = Depends(ADMIN)):
    node = db.get(Node, node_id)
    if not node:
        raise ApiError(404, f"node {node_id} not found")
    node.revoked = True
    node.credential_hash = None
    db.commit()
    audit.write(user.username, "credential:revoke", "success", client_ip(request), node_id)
    return {"nodeId": node_id, "revoked": True,
            "note": "Phone ingest is blocked immediately. For a bot, also remove it from the Mosquitto password file."}


@router.get("/nodes")
def list_nodes(db: Session = Depends(get_db), user: CurrentUser = Depends(ADMIN)):
    rows = db.execute(select(Node).order_by(Node.id)).scalars().all()
    return {"items": [{"nodeId": n.id, "responderId": n.responder_id, "kind": n.kind, "revoked": n.revoked,
                       "hasCredential": bool(n.credential_hash), "credentialIssuedAt": iso(n.credential_issued_at)}
                      for n in rows]}


@router.get("/audit")
def audit_trail(page: int = 1, limit: int = 50, db: Session = Depends(get_db), user: CurrentUser = Depends(ADMIN)):
    page, limit = page_args(page, limit)
    total = db.scalar(select(func.count()).select_from(AuditLog))
    rows = db.execute(select(AuditLog).order_by(AuditLog.id.desc()).offset((page - 1) * limit).limit(limit)).scalars()
    return {"items": [{"id": r.id, "at": iso(r.at), "actor": r.actor, "action": r.action, "outcome": r.outcome,
                       "ip": r.ip, "detail": r.detail} for r in rows], "page": page, "limit": limit, "total": total}


@router.get("/invalid-messages")
def dead_letters(page: int = 1, limit: int = 50, db: Session = Depends(get_db), user: CurrentUser = Depends(ADMIN)):
    page, limit = page_args(page, limit)
    total = db.scalar(select(func.count()).select_from(InvalidMessage))
    rows = db.execute(select(InvalidMessage).order_by(InvalidMessage.id.desc())
                      .offset((page - 1) * limit).limit(limit)).scalars()
    return {"items": [{"id": r.id, "receivedAt": iso(r.received_at), "ingestPath": r.ingest_path,
                       "nodeHint": r.node_hint, "reason": r.reason, "raw": r.raw} for r in rows],
            "page": page, "limit": limit, "total": total}


@router.get("/health")
async def health(db: Session = Depends(get_db), user: CurrentUser = Depends(ADMIN)):
    s = get_settings()
    out: dict = {"checkedAt": iso(utcnow())}
    try:
        db.execute(text("SELECT 1"))
        out["database"] = {"ok": True}
    except Exception as e:
        out["database"] = {"ok": False, "error": str(e)[:200]}
    try:
        with socket.create_connection((s.mqtt_host, s.mqtt_port), timeout=2):
            out["broker"] = {"ok": True, "address": f"{s.mqtt_host}:{s.mqtt_port}"}
    except OSError as e:
        out["broker"] = {"ok": False, "address": f"{s.mqtt_host}:{s.mqtt_port}", "error": str(e)}
    async with httpx.AsyncClient(timeout=2) as client:
        try:
            r = await client.get(f"{s.public_app_url}/healthz")
            out["publicApp"] = {"ok": r.status_code == 200, **r.json()}
        except Exception as e:
            out["publicApp"] = {"ok": False, "error": str(e)[:200]}
        try:
            r = await client.get(s.ngrok_api_url)
            tunnels = [{"publicUrl": t.get("public_url"), "forwardsTo": t.get("config", {}).get("addr")}
                       for t in r.json().get("tunnels", [])]
            only_8000 = all(str(t["forwardsTo"]).endswith(":8000") or str(t["forwardsTo"]) == "8000" for t in tunnels)
            out["tunnel"] = {"ok": bool(tunnels) and only_8000, "count": len(tunnels), "tunnels": tunnels,
                             "onlyPort8000": only_8000}
        except Exception as e:
            out["tunnel"] = {"ok": False, "error": f"ngrok agent API not reachable: {str(e)[:120]}"}
    return out
