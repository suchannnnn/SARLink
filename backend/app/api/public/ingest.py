"""
POST /api/v1/ingest/location and /heartbeat - the phone node endpoint.

Phones cannot speak raw MQTT through the ngrok HTTP tunnel, so they POST JSON
over HTTPS here. Each phone authenticates with its own credential
(X-Node-Id + X-Node-Key headers). Returns 202 Accepted because processing is
asynchronous from the phone's point of view.
"""
from fastapi import APIRouter, Depends

from ...config import get_settings
from ...errors import ApiError
from ...models import Node
from ...ratelimit import limit
from ...runtime import adapter
from ...schemas import PhoneBeat, PhoneFix
from ...security import current_node
from ...services.tracking import Rejected

router = APIRouter(prefix="/api/v1/ingest", tags=["ingest"])
ingest_limit = Depends(limit("ingest", get_settings().rate_ingest_per_min, by_node=True))


@router.post("/location", status_code=202, dependencies=[ingest_limit])
async def ingest_location(fix: PhoneFix, node: Node = Depends(current_node)):
    try:
        result = await adapter.from_phone_fix(node, fix)
    except Rejected as e:
        raise ApiError(400, str(e))
    return {"result": result, "messageId": f"{node.id}-{fix.seq:06d}"}


@router.post("/heartbeat", status_code=202, dependencies=[ingest_limit])
async def ingest_heartbeat(beat: PhoneBeat, node: Node = Depends(current_node)):
    try:
        result = await adapter.from_phone_beat(node, beat)
    except Rejected as e:
        raise ApiError(400, str(e))
    return {"result": result}


@router.get("/whoami")
def whoami(node: Node = Depends(current_node)):
    """Lets the phone page check its credential at pairing time."""
    return {"nodeId": node.id, "responderId": node.responder_id, "kind": node.kind}
