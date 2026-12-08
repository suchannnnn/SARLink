"""
WS /ws/live?token=... - live state and connectivity events (WSS through ngrok).

1. check the user token (close with 4401 if invalid)
2. send a full snapshot so the dashboard starts from the current state
3. stream node.update / connectivity / broker messages until the client leaves
"""
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ...errors import ApiError
from ...runtime import hub, tracking
from ...security import decode_token

router = APIRouter()


@router.websocket("/ws/live")
async def live(ws: WebSocket, token: str = ""):
    try:
        claims = decode_token(token)
    except ApiError:
        await ws.close(code=4401, reason="invalid token")
        return
    await ws.accept()
    await hub.connect(ws, claims["sub"])
    try:
        await ws.send_json(tracking.snapshot())
        await hub.publish({"type": "dashboards", "count": hub.count})
        while True:
            msg = await ws.receive_text()  # clients send "ping" every 20s to keep ngrok happy
            if msg == "ping":
                await ws.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        hub.disconnect(ws)
        await hub.publish({"type": "dashboards", "count": hub.count})
