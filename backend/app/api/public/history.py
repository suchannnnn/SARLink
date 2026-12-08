"""
/api/v1/operations/{id}/events | /tracks | /export - tracking history and logs.
"""
from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from ...db import get_db
from ...errors import ApiError
from ...models import Operation
from ...security import ANY_USER, CurrentUser
from ...services import history

router = APIRouter(prefix="/api/v1/operations", tags=["history"])


def _op(db: Session, op_id: str) -> Operation:
    op = db.get(Operation, op_id)
    if not op:
        raise ApiError(404, f"operation {op_id} not found")
    return op


@router.get("/{op_id}/events")
def events(op_id: str, page: int = 1, limit: int = 50, kind: str = "all", nodeId: str | None = None,
           db: Session = Depends(get_db), user: CurrentUser = Depends(ANY_USER)):
    _op(db, op_id)
    if kind not in ("all", "connectivity", "location"):
        raise ApiError(400, "kind must be all, connectivity or location", field="kind")
    return history.operation_events(db, op_id, kind, page, limit, nodeId)


@router.get("/{op_id}/tracks")
def tracks(op_id: str, perNode: int = 300, db: Session = Depends(get_db), user: CurrentUser = Depends(ANY_USER)):
    _op(db, op_id)
    return {"operationId": op_id, "tracks": history.operation_tracks(db, op_id, max(1, min(perNode, 2000)))}


@router.get("/{op_id}/export")
def export(op_id: str, format: str = "csv", db: Session = Depends(get_db), user: CurrentUser = Depends(ANY_USER)):
    _op(db, op_id)
    if format != "csv":
        raise ApiError(400, "only format=csv is supported", field="format")
    return PlainTextResponse(history.export_csv(db, op_id), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{op_id}-history.csv"'})
