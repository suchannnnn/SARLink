"""
/api/v1/responders - responder list, registration, details, and movement path.

The list merges the registry in MySQL with live state from the tracking
service, so it shows status, battery, last update, Real/Simulated badge, and
network path in one response.
"""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...db import get_db
from ...errors import ApiError
from ...models import Node, Responder
from ...ratelimit import limit
from ...runtime import tracking
from ...schemas import ResponderIn
from ...security import ANY_USER, CurrentUser
from ...services import history

router = APIRouter(prefix="/api/v1/responders", tags=["responders"])


def responder_view(r: Responder, nodes: list[Node]) -> dict:
    node = nodes[0] if nodes else None
    live = tracking.nodes.get(node.id).to_dict() if node and node.id in tracking.nodes else None
    return {"id": r.id, "name": r.name, "team": r.team, "position": r.position,
            "nodeId": node.id if node else None, "nodeKind": node.kind if node else None,
            "live": live}


@router.get("")
def list_responders(team: str | None = None, status: str | None = None, db: Session = Depends(get_db),
                    user: CurrentUser = Depends(ANY_USER)):
    """status filters on connectivity (Online/Stale/Offline/Waiting) or responder status (Tracking/SOS/...)."""
    q = select(Responder).order_by(Responder.id)
    if team:
        q = q.where(Responder.team == team)
    nodes_by_resp: dict[str, list[Node]] = {}
    for n in db.execute(select(Node)).scalars():
        nodes_by_resp.setdefault(n.responder_id, []).append(n)
    items = [responder_view(r, nodes_by_resp.get(r.id, [])) for r in db.execute(q).scalars()]
    if status:
        items = [i for i in items if i["live"] and status in (i["live"]["connectivity"], i["live"]["status"])]
    return {"items": items, "total": len(items)}


@router.post("", status_code=201, dependencies=[Depends(limit("write", get_settings().rate_write_per_min))])
def register_responder(body: ResponderIn, db: Session = Depends(get_db), user: CurrentUser = Depends(ANY_USER)):
    if db.get(Responder, body.id):
        raise ApiError(409, f"responder {body.id} already exists", code="ALREADY_EXISTS")
    if body.nodeId and db.get(Node, body.nodeId):
        raise ApiError(409, f"node {body.nodeId} already exists", code="ALREADY_EXISTS")
    r = Responder(id=body.id, name=body.name, team=body.team, position=body.position)
    db.add(r)
    db.flush()
    nodes = []
    if body.nodeId:
        n = Node(id=body.nodeId, responder_id=r.id, kind=body.nodeKind)
        db.add(n)
        nodes.append(n)
    db.commit()
    tracking.refresh()
    return responder_view(r, nodes)


@router.get("/{responder_id}")
def responder_details(responder_id: str, db: Session = Depends(get_db), user: CurrentUser = Depends(ANY_USER)):
    r = db.get(Responder, responder_id)
    if not r:
        raise ApiError(404, f"responder {responder_id} not found")
    nodes = db.execute(select(Node).where(Node.responder_id == r.id)).scalars().all()
    return responder_view(r, list(nodes))


@router.get("/{responder_id}/track")
def responder_track(responder_id: str, page: int = 1, limit: int = 100, operationId: str | None = None,
                    db: Session = Depends(get_db), user: CurrentUser = Depends(ANY_USER)):
    if not db.get(Responder, responder_id):
        raise ApiError(404, f"responder {responder_id} not found")
    return history.responder_track(db, responder_id, operationId, page, limit)
