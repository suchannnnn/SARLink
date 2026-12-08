"""GET /api/v1/nodes - Distributed Node Monitor data (read only)."""
from fastapi import APIRouter, Depends

from ...runtime import hub, tracking
from ...security import ANY_USER, CurrentUser

router = APIRouter(prefix="/api/v1", tags=["nodes"])


@router.get("/nodes")
def node_monitor(operationId: str | None = None, user: CurrentUser = Depends(ANY_USER)):
    snap = tracking.snapshot(operationId)
    snap["dashboardUsers"] = hub.clients()
    return snap


@router.get("/snapshot")
def snapshot(operationId: str | None = None, user: CurrentUser = Depends(ANY_USER)):
    """Same data as the first WebSocket message. A reconnecting dashboard uses it to resync."""
    return tracking.snapshot(operationId)
