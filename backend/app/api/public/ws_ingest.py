"""
WS /ws/ingest - the phone's primary channel (report 3.4 option A: "sends fixes over WSS").

Why a WebSocket and not only POST: through ngrok, every POST is one HTTP request
and the free plan allows ~20,000 per month. One WebSocket = one request, however
many fixes travel inside it. POST /api/v1/ingest/* remains as the fallback.

Protocol (JSON text frames):
  phone -> {"type":"auth","nodeId":"NODE-01","nodeKey":"..."}       (first frame; key never in the URL)
  server-> {"type":"ready","nodeId":"NODE-01"}  or close 4401
  phone -> {"id":17,"kind":"location"|"heartbeat","body":{...PhoneFix|PhoneBeat...}}
  server-> {"ack":17,"result":"accepted"|"duplicate"|"out_of_order"}  or {"ack":17,"error":"..."}
The phone sends the next frame only after the ack, so per-node order is preserved.
"""
import asyncio
import hmac
import time
from collections import deque

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from ...config import get_settings
from ...db import session_scope
from ...models import Node
from ...runtime import adapter
from ...schemas import PhoneBeat, PhoneFix
from ...security import hash_node_secret
from ...services import audit
from ...services.tracking import Rejected

router = APIRouter()


def _check_credential(node_id: str, key: str) -> Node | None:
    with session_scope() as s:
        node = s.get(Node, node_id) if node_id else None
        if node and not node.revoked and node.credential_hash and \
                hmac.compare_digest(node.credential_hash, hash_node_secret(key or "")):
            s.expunge(node)
            return node
    return None


@router.websocket("/ws/ingest")
async def ws_ingest(ws: WebSocket):
    await ws.accept()
    ip = ws.headers.get("x-forwarded-for", ws.client.host if ws.client else "?").split(",")[0]
    try:
        hello = await asyncio.wait_for(ws.receive_json(), timeout=10)
    except Exception:
        await ws.close(code=4400, reason="expected auth frame")
        return
    node = await asyncio.to_thread(_check_credential, str(hello.get("nodeId", "")), str(hello.get("nodeKey", "")))
    if hello.get("type") != "auth" or node is None:
        audit.write(str(hello.get("nodeId", "unknown-node"))[:64], "ingest:ws", "denied", ip, "bad or revoked node credential")
        await ws.close(code=4401, reason="invalid node credential")
        return
    await ws.send_json({"type": "ready", "nodeId": node.id})

    per_min = get_settings().rate_ingest_per_min
    hits: deque[float] = deque()
    try:
        while True:
            frame = await ws.receive_json()
            ack = frame.get("id")
            now = time.monotonic()
            while hits and now - hits[0] > 60:
                hits.popleft()
            if len(hits) >= per_min:
                await ws.send_json({"ack": ack, "error": "rate limited", "code": 429})
                continue
            hits.append(now)
            try:
                if frame.get("kind") == "location":
                    result = await adapter.from_phone_fix(node, PhoneFix.model_validate(frame.get("body")))
                elif frame.get("kind") == "heartbeat":
                    result = await adapter.from_phone_beat(node, PhoneBeat.model_validate(frame.get("body")))
                else:
                    raise Rejected("kind must be location or heartbeat")
                await ws.send_json({"ack": ack, "result": result})
            except ValidationError as e:
                err = e.errors()[0]
                await ws.send_json({"ack": ack, "error": f"{'.'.join(map(str, err['loc']))}: {err['msg']}", "code": 400})
            except Rejected as e:
                code = 401 if "revoked" in str(e) else 400
                await ws.send_json({"ack": ack, "error": str(e), "code": code})
                if code == 401:
                    await ws.close(code=4401, reason="node revoked")
                    return
    except WebSocketDisconnect:
        pass
