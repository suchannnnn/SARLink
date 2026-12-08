"""
services/ingest.py - the Ingest Adapter (Week 4 mapping + Week 7 middleware).

Two very different producers feed SARLink:
  * bots   -> MQTT over Tailscale/LAN, already in the canonical JSON shape
  * phones -> HTTPS through ngrok, in the browser Geolocation shape

This module turns BOTH into one TelemetryEvent, sets the server-owned fields
(receivedAt, ingestPath, source), and sends anything invalid to the dead-letter
log. After this point the rest of the system cannot tell a phone from a bot.
Adding a third node type later = one new function here.
"""
import json
import logging
from datetime import datetime, timezone

from pydantic import ValidationError

from ..db import session_scope, utcnow
from ..models import InvalidMessage, Node
from ..schemas import PhoneBeat, PhoneFix, TelemetryEvent
from .tracking import Rejected, TrackingService

log = logging.getLogger("sarlink.ingest")

TOPIC_KIND = {"location": "ResponderLocationUpdated", "heartbeat": "NodeHeartbeatReceived"}


class IngestAdapter:
    def __init__(self, tracking: TrackingService) -> None:
        self.tracking = tracking

    # ------------------------------------------------------------ MQTT path
    async def from_mqtt(self, topic: str, payload: bytes) -> str:
        """Topic: sarlink/{operationId}/nodes/{nodeId}/{location|heartbeat}"""
        raw = payload.decode("utf-8", errors="replace")
        parts = topic.split("/")
        hint = parts[3] if len(parts) == 5 else topic
        try:
            if len(parts) != 5 or parts[0] != "sarlink" or parts[2] != "nodes" or parts[4] not in TOPIC_KIND:
                raise Rejected(f"bad topic {topic}")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise Rejected("payload is not a JSON object")
            broker_host = data.pop("brokerHost", None)
            for k in ("receivedAt", "ingestPath", "source"):   # server-owned: ignore what the node says
                data.pop(k, None)
            ev = TelemetryEvent.model_validate(data)
            if ev.nodeId != parts[3] or ev.operationId != parts[1]:
                raise Rejected("nodeId/operationId in payload do not match the topic")
            if ev.eventType != TOPIC_KIND[parts[4]]:
                raise Rejected(f"eventType {ev.eventType} sent on /{parts[4]} topic")
            ev.receivedAt, ev.ingestPath = utcnow(), "mqtt"
            return await self.tracking.handle(ev, broker_host=broker_host)
        except json.JSONDecodeError as e:
            return self.dead_letter("mqtt", hint, f"invalid JSON: {e}", raw)
        except ValidationError as e:
            return self.dead_letter("mqtt", hint, _first_error(e), raw)
        except Rejected as e:
            return self.dead_letter("mqtt", hint, str(e), raw)

    # ----------------------------------------------------------- phone path
    async def from_phone_fix(self, node: Node, fix: PhoneFix) -> str:
        ev = self._map_phone(node, fix.operationId, fix.seq, fix.timestamp, fix.batteryLevel, fix.buffered,
                             "ResponderLocationUpdated", fix.coords.latitude, fix.coords.longitude,
                             fix.coords.accuracy, fix.status)
        return await self._handle_phone(ev, fix.model_dump_json())

    async def from_phone_beat(self, node: Node, beat: PhoneBeat) -> str:
        ev = self._map_phone(node, beat.operationId, beat.seq, beat.timestamp, beat.batteryLevel, beat.buffered,
                             "NodeHeartbeatReceived", None, None, None, "Tracking")
        return await self._handle_phone(ev, beat.model_dump_json())

    def _map_phone(self, node, op_id, seq, ts_ms, level, buffered, kind, lat, lng, acc, status) -> TelemetryEvent:
        """The Week 4 mapping table, in code:
             phone field            -> canonical field
             (credential) node.id   -> nodeId
             seq                    -> sequence, messageId = NODE-xx-000123
             timestamp (epoch ms)   -> occurredAt (UTC ISO-8601)
             coords.latitude/...    -> latitude / longitude
             coords.accuracy        -> accuracyM
             batteryLevel (0..1)    -> battery (0..100)
        """
        last = self.tracking.nodes.get(node.id)
        battery = round(level * 100) if level is not None else (last.battery if last and last.battery is not None else 100)
        return TelemetryEvent(
            messageId=f"{node.id}-{seq:06d}", eventType=kind,
            occurredAt=datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc),
            nodeId=node.id, operationId=op_id, latitude=lat, longitude=lng,
            accuracyM=round(acc, 1) if acc is not None else None, battery=battery, status=status,
            sequence=seq, buffered=buffered, receivedAt=utcnow(), ingestPath="https")

    async def _handle_phone(self, ev: TelemetryEvent, raw: str) -> str:
        try:
            return await self.tracking.handle(ev)
        except Rejected as e:
            self.dead_letter("https", ev.nodeId, str(e), raw)
            raise

    # -------------------------------------------------------- dead letters
    def dead_letter(self, path: str, hint: str, reason: str, raw: str) -> str:
        self.tracking.stats.invalid += 1
        log.warning("REJECTED (%s) %s: %s", path, hint, reason)
        try:
            with session_scope() as s:
                s.add(InvalidMessage(ingest_path=path, node_hint=hint[:64], reason=reason, raw=raw[:4000]))
        except Exception:
            log.exception("could not write dead letter")
        return "invalid"


def _first_error(e: ValidationError) -> str:
    err = e.errors()[0]
    field = ".".join(str(p) for p in err.get("loc", []))
    return f"{field}: {err.get('msg')}"
