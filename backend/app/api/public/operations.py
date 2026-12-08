"""
/api/v1/operations - create and manage tracking operations.

Lifecycle: Draft -> Live -> Ended. Any other transition returns 409.
Only Live operations accept telemetry. Operators may edit their own operations;
Admins may edit any.
"""
from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...db import get_db, iso, to_db, utcnow
from ...errors import ApiError
from ...models import Operation
from ...ratelimit import limit
from ...runtime import tracking
from ...schemas import OperationIn, OperationPatch
from ...security import ANY_USER, CurrentUser

router = APIRouter(prefix="/api/v1/operations", tags=["operations"])
write_limit = Depends(limit("write", get_settings().rate_write_per_min))

ALLOWED = {("Draft", "Live"), ("Live", "Ended"), ("Draft", "Ended")}


def op_dict(o: Operation) -> dict:
    return {"id": o.id, "name": o.name, "area": o.area, "description": o.description, "status": o.status,
            "config": {"heartbeatTimeoutS": o.heartbeat_timeout_s, "staleAfterS": o.stale_after_s,
                       "lowAccuracyM": o.low_accuracy_m, "centerLat": o.center_lat, "centerLng": o.center_lng},
            "createdBy": o.created_by, "createdAt": iso(o.created_at), "startedAt": iso(o.started_at),
            "endedAt": iso(o.ended_at)}


@router.get("")
def list_operations(db: Session = Depends(get_db), user: CurrentUser = Depends(ANY_USER)):
    rows = db.execute(select(Operation).order_by(Operation.created_at.desc())).scalars().all()
    return {"items": [op_dict(o) for o in rows]}


@router.post("", status_code=201, dependencies=[write_limit])
def create_operation(body: OperationIn, db: Session = Depends(get_db), user: CurrentUser = Depends(ANY_USER)):
    if body.staleAfterS >= body.heartbeatTimeoutS:
        raise ApiError(400, "staleAfterS must be smaller than heartbeatTimeoutS", field="staleAfterS")
    n = (db.scalar(select(func.count()).select_from(Operation)) or 0) + 1
    while db.get(Operation, f"OP-{n:03d}"):
        n += 1
    op = Operation(id=f"OP-{n:03d}", name=body.name, area=body.area, description=body.description,
                   heartbeat_timeout_s=body.heartbeatTimeoutS, stale_after_s=body.staleAfterS,
                   low_accuracy_m=body.lowAccuracyM, center_lat=body.centerLat, center_lng=body.centerLng,
                   created_by=user.id)
    db.add(op)
    db.commit()
    tracking.refresh()
    return op_dict(op)


@router.get("/{op_id}")
def get_operation(op_id: str, db: Session = Depends(get_db), user: CurrentUser = Depends(ANY_USER)):
    op = db.get(Operation, op_id)
    if not op:
        raise ApiError(404, f"operation {op_id} not found")
    return op_dict(op)


@router.patch("/{op_id}", dependencies=[write_limit])
def patch_operation(op_id: str, body: OperationPatch, db: Session = Depends(get_db),
                    user: CurrentUser = Depends(ANY_USER)):
    op = db.get(Operation, op_id)
    if not op:
        raise ApiError(404, f"operation {op_id} not found")
    if user.role != "Admin" and op.created_by != user.id:
        raise ApiError(403, "operators can only edit their own operations")
    if op.status == "Ended":
        raise ApiError(409, "operation has ended and cannot be changed")
    if body.status and body.status != op.status:
        if (op.status, body.status) not in ALLOWED:
            raise ApiError(409, f"cannot change status from {op.status} to {body.status}")
        op.status = body.status
        if body.status == "Live":
            op.started_at = to_db(utcnow())
        if body.status == "Ended":
            op.ended_at = to_db(utcnow())
    elif body.status == op.status:
        raise ApiError(409, f"operation is already {op.status}")
    if body.name is not None:
        op.name = body.name
    if body.description is not None:
        op.description = body.description
    if body.heartbeatTimeoutS is not None:
        op.heartbeat_timeout_s = body.heartbeatTimeoutS
    db.commit()
    tracking.refresh()
    return op_dict(op)
