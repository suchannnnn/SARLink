"""
services/tracking.py - the Tracking Service: current state of every node.

This is the heart of the server. For every canonical event it:
  1. rejects it if the node or operation is unknown / not Live   (validation)
  2. drops it if the messageId was already seen                  (idempotency)
  3. marks the node alive; emits NodeReconnected if it was Offline (recovery)
  4. updates current state ONLY if the event is newer             (ordering)
  5. appends it to history in MySQL                               (system of record)
  6. broadcasts the change to every dashboard                     (replication)

Concurrency model: all state lives in this object and is only touched from the
asyncio event loop (one thread), so two nodes updating at once cannot corrupt
it. Database writes run in a worker thread so they never block the loop.
"""
import asyncio
import ipaddress
import logging
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..db import from_db, iso, session_scope, to_db, utcnow
from ..models import ConnectivityEvent, LocationEvent, Node, Operation, Responder
from ..schemas import TelemetryEvent
from .broadcaster import Hub

log = logging.getLogger("sarlink.tracking")


class Rejected(Exception):
    """Raised for messages that must go to the dead-letter log."""


@dataclass
class NodeState:
    node_id: str
    responder_id: str
    responder_name: str
    team: str
    kind: str                       # real | simulated
    operation_id: str | None = None
    connectivity: str = "Waiting"   # Waiting | Online | Stale | Offline
    latitude: float | None = None
    longitude: float | None = None
    accuracy_m: float | None = None
    low_accuracy: bool = False
    battery: int | None = None
    status: str | None = None
    sequence: int = -1
    occurred_at: datetime | None = None
    last_seen: datetime | None = None          # receivedAt, SERVER clock
    offline_since: datetime | None = None
    ingest_path: str | None = None
    network: str | None = None                 # Public tunnel | Tailscale | LAN | Local
    latency_ms: float | None = None
    latency_avg_ms: float | None = None
    messages: int = 0
    heartbeats: int = 0
    reconnects: int = 0
    revoked: bool = False

    def to_dict(self) -> dict:
        return {
            "nodeId": self.node_id, "responderId": self.responder_id, "responderName": self.responder_name,
            "team": self.team, "kind": self.kind, "operationId": self.operation_id,
            "connectivity": self.connectivity, "latitude": self.latitude, "longitude": self.longitude,
            "accuracyM": self.accuracy_m, "lowAccuracy": self.low_accuracy, "battery": self.battery,
            "status": self.status, "sequence": self.sequence, "occurredAt": iso(self.occurred_at),
            "lastSeen": iso(self.last_seen), "ingestPath": self.ingest_path, "network": self.network,
            "latencyMs": round(self.latency_ms, 1) if self.latency_ms is not None else None,
            "latencyAvgMs": round(self.latency_avg_ms, 1) if self.latency_avg_ms is not None else None,
            "messages": self.messages, "heartbeats": self.heartbeats, "reconnects": self.reconnects,
            "revoked": self.revoked,
        }


@dataclass
class OpConfig:
    id: str
    status: str
    heartbeat_timeout_s: int
    stale_after_s: int
    low_accuracy_m: float


@dataclass
class Stats:
    accepted: int = 0
    duplicates: int = 0
    out_of_order: int = 0
    invalid: int = 0
    by_path: dict = field(default_factory=lambda: {"mqtt": 0, "https": 0})
    broker_connected: bool = False
    broker_last_message: datetime | None = None

    def to_dict(self) -> dict:
        return {"accepted": self.accepted, "duplicates": self.duplicates, "outOfOrder": self.out_of_order,
                "invalid": self.invalid, "byPath": self.by_path, "brokerConnected": self.broker_connected,
                "brokerLastMessage": iso(self.broker_last_message)}


def classify_network(ingest_path: str, broker_host: str | None) -> str:
    """Server-side label for the Node Monitor 'path' column."""
    if ingest_path == "https":
        return "Public tunnel"
    host = (broker_host or "").strip().lower()
    if not host:
        return "MQTT"
    if host in ("localhost",) or host.startswith("127."):
        return "Local"
    if host.endswith(".ts.net") or "." not in host:   # MagicDNS name, e.g. "sarlink-host"
        return "Tailscale"
    try:
        ip = ipaddress.ip_address(host)
        if ip in ipaddress.ip_network("100.64.0.0/10"):   # Tailscale's CGNAT range
            return "Tailscale"
        if ip.is_private:
            return "LAN"
    except ValueError:
        pass
    return "MQTT"


class TrackingService:
    def __init__(self, hub: Hub) -> None:
        self.hub = hub
        self.nodes: dict[str, NodeState] = {}
        self.ops: dict[str, OpConfig] = {}
        self.stats = Stats()
        self._recent_ids: deque[str] = deque(maxlen=20000)
        self._recent_set: set[str] = set()

    # ---------------------------------------------------------------- loading
    def load(self) -> None:
        """Read the registry (nodes, responders, operations) and last positions from MySQL."""
        with session_scope() as s:
            self._load_registry(s)
            self._load_ops(s)
            # Restore last known position per node so a restarted server can serve a snapshot.
            sub = (select(LocationEvent.node_id, func.max(LocationEvent.id).label("mid"))
                   .where(LocationEvent.applied_to_state.is_(True)).group_by(LocationEvent.node_id).subquery())
            rows = s.execute(select(LocationEvent).join(sub, LocationEvent.id == sub.c.mid)).scalars().all()
            now = utcnow()
            for ev in rows:
                st = self.nodes.get(ev.node_id)
                if not st:
                    continue
                st.operation_id, st.latitude, st.longitude = ev.operation_id, ev.latitude, ev.longitude
                st.accuracy_m, st.low_accuracy, st.battery, st.status = ev.accuracy_m, ev.low_accuracy, ev.battery, ev.status
                st.sequence, st.occurred_at, st.last_seen = ev.sequence, from_db(ev.occurred_at), from_db(ev.received_at)
                st.ingest_path, st.network = ev.ingest_path, ev.network
                op = self.ops.get(ev.operation_id)
                timeout = op.heartbeat_timeout_s if op else 30
                if (now - st.last_seen).total_seconds() > timeout:
                    st.connectivity, st.offline_since = "Offline", st.last_seen
        log.info("loaded %d nodes, %d operations", len(self.nodes), len(self.ops))

    def _load_registry(self, s) -> None:
        rows = s.execute(select(Node, Responder).join(Responder, Node.responder_id == Responder.id)).all()
        for node, resp in rows:
            st = self.nodes.get(node.id)
            if st is None:
                self.nodes[node.id] = NodeState(node.id, resp.id, resp.name, resp.team, node.kind, revoked=node.revoked)
            else:
                st.responder_id, st.responder_name, st.team = resp.id, resp.name, resp.team
                st.kind, st.revoked = node.kind, node.revoked

    def _load_ops(self, s) -> None:
        self.ops = {o.id: OpConfig(o.id, o.status, o.heartbeat_timeout_s, o.stale_after_s, o.low_accuracy_m)
                    for o in s.execute(select(Operation)).scalars()}

    def refresh(self) -> None:
        """Call after operations / responders / nodes change through the API."""
        with session_scope() as s:
            self._load_registry(s)
            self._load_ops(s)

    # --------------------------------------------------------------- handling
    def _seen(self, message_id: str) -> bool:
        if message_id in self._recent_set:
            return True
        if len(self._recent_ids) == self._recent_ids.maxlen:
            self._recent_set.discard(self._recent_ids[0])
        self._recent_ids.append(message_id)
        self._recent_set.add(message_id)
        return False

    async def handle(self, ev: TelemetryEvent, broker_host: str | None = None) -> str:
        """Process one canonical event. Returns accepted | duplicate | out_of_order."""
        st = self.nodes.get(ev.nodeId)
        if st is None:
            await asyncio.to_thread(self.refresh)         # maybe registered a moment ago
            st = self.nodes.get(ev.nodeId)
        if st is None:
            raise Rejected(f"unknown node {ev.nodeId}")
        if st.revoked:
            raise Rejected(f"node {ev.nodeId} is revoked")
        if ev.responderId and ev.responderId != st.responder_id:
            raise Rejected(f"responderId {ev.responderId} is not assigned to {ev.nodeId}")
        op = self.ops.get(ev.operationId)
        if op is None:
            await asyncio.to_thread(self.refresh)
            op = self.ops.get(ev.operationId)
        if op is None or op.status != "Live":
            raise Rejected(f"operation {ev.operationId} is not Live")
        try:
            ev.require_position()
        except ValueError as e:
            raise Rejected(str(e))

        # Server-owned fields (never trusted from the node)
        now = utcnow()
        ev.receivedAt = ev.receivedAt or now
        ev.source = "gps" if st.kind == "real" else "simulated"
        ev.responderId = st.responder_id

        # (2) idempotency: at-least-once delivery means duplicates are normal
        if self._seen(ev.messageId):
            self.stats.duplicates += 1
            return "duplicate"

        # (3) liveness - any message proves the node is alive (server clock!)
        await self._mark_alive(st, ev, now, broker_host)

        if ev.eventType == "NodeHeartbeatReceived":
            st.heartbeats += 1
            st.battery = ev.battery
            self.stats.accepted += 1
            await self.hub.publish({"type": "node.update", "node": st.to_dict()})
            return "accepted"

        # (4) ordering: only a newer event moves the marker; history keeps everything
        newer = ev.sequence > st.sequence or (st.occurred_at is not None and ev.occurredAt > st.occurred_at)
        if st.occurred_at is None:
            newer = True
        low_acc = ev.accuracyM is not None and ev.accuracyM > op.low_accuracy_m
        if newer:
            st.latitude, st.longitude, st.accuracy_m = ev.latitude, ev.longitude, ev.accuracyM
            st.low_accuracy, st.battery, st.status = low_acc, ev.battery, ev.status
            st.sequence, st.occurred_at = ev.sequence, ev.occurredAt
        else:
            self.stats.out_of_order += 1

        # (5) persist (in a worker thread). UNIQUE(message_id) is the final duplicate guard.
        try:
            await asyncio.to_thread(self._insert_location, ev, low_acc, newer, st.network or "")
        except IntegrityError:
            self.stats.duplicates += 1
            return "duplicate"

        self.stats.accepted += 1
        # (6) replicate
        await self.hub.publish({"type": "node.update", "node": st.to_dict(),
                                "fix": {"lat": ev.latitude, "lng": ev.longitude, "at": iso(ev.occurredAt),
                                        "applied": newer, "buffered": ev.buffered}})
        return "accepted" if newer else "out_of_order"

    async def _mark_alive(self, st: NodeState, ev: TelemetryEvent, now: datetime, broker_host: str | None) -> None:
        st.messages += 1
        st.operation_id = ev.operationId
        st.ingest_path = ev.ingestPath
        st.network = classify_network(ev.ingestPath or "", broker_host)
        self.stats.by_path[ev.ingestPath or "mqtt"] = self.stats.by_path.get(ev.ingestPath or "mqtt", 0) + 1
        if not ev.buffered:  # replayed messages would distort latency
            lat = (ev.receivedAt - ev.occurredAt).total_seconds() * 1000
            st.latency_ms = lat
            st.latency_avg_ms = lat if st.latency_avg_ms is None else 0.8 * st.latency_avg_ms + 0.2 * lat
        was = st.connectivity
        st.last_seen = now
        st.connectivity = "Online"
        if was == "Offline":
            downtime = (now - st.offline_since).total_seconds() if st.offline_since else None
            st.offline_since = None
            st.reconnects += 1
            detail = f"back on {st.network}" + (f" after {downtime:.1f}s" if downtime else "")
            await self._connectivity(st, "NodeReconnected", now, downtime, detail)

    async def _connectivity(self, st: NodeState, kind: str, at: datetime, downtime: float | None, detail: str) -> None:
        op_id = st.operation_id or "-"
        await asyncio.to_thread(self._insert_connectivity, op_id, st.node_id, kind, at, downtime, detail)
        log.warning("%s %s %s", kind, st.node_id, detail)
        await self.hub.publish({"type": "connectivity", "event": {
            "eventType": kind, "nodeId": st.node_id, "responderName": st.responder_name,
            "operationId": op_id, "at": iso(at), "downtimeS": downtime, "detail": detail},
            "node": st.to_dict()})

    # -------------------------------------------------- called by the monitor
    async def check_liveness(self, now: datetime | None = None) -> None:
        now = now or utcnow()
        for st in self.nodes.values():
            if st.last_seen is None or st.connectivity == "Offline":
                continue
            op = self.ops.get(st.operation_id or "")
            timeout = op.heartbeat_timeout_s if op else 30
            stale = op.stale_after_s if op else 15
            age = (now - st.last_seen).total_seconds()
            if age > timeout:
                st.connectivity, st.offline_since = "Offline", st.last_seen
                await self._connectivity(st, "NodeWentOffline", now, None, f"no message for {age:.0f}s (timeout {timeout}s)")
            elif age > stale and st.connectivity == "Online":
                st.connectivity = "Stale"
                await self.hub.publish({"type": "node.update", "node": st.to_dict()})

    # ---------------------------------------------------------------- views
    def snapshot(self, operation_id: str | None = None) -> dict:
        nodes = [n.to_dict() for n in sorted(self.nodes.values(), key=lambda n: n.node_id)
                 if operation_id is None or n.operation_id in (None, operation_id)]
        return {"type": "snapshot", "nodes": nodes, "stats": self.stats.to_dict(),
                "dashboards": self.hub.count, "serverTime": iso(utcnow())}

    # ---------------------------------------------------------- DB helpers
    @staticmethod
    def _insert_location(ev: TelemetryEvent, low_acc: bool, applied: bool, network: str) -> None:
        with session_scope() as s:
            s.add(LocationEvent(
                message_id=ev.messageId, operation_id=ev.operationId, node_id=ev.nodeId,
                responder_id=ev.responderId, occurred_at=to_db(ev.occurredAt), received_at=to_db(ev.receivedAt),
                latitude=ev.latitude, longitude=ev.longitude, accuracy_m=ev.accuracyM, battery=ev.battery,
                status=ev.status, sequence=ev.sequence, source=ev.source, ingest_path=ev.ingestPath,
                network=network, low_accuracy=low_acc, buffered=ev.buffered, applied_to_state=applied))

    @staticmethod
    def _insert_connectivity(op_id, node_id, kind, at, downtime, detail) -> None:
        with session_scope() as s:
            s.add(ConnectivityEvent(operation_id=op_id, node_id=node_id, event_type=kind,
                                    at=to_db(at), downtime_s=downtime, detail=detail))
