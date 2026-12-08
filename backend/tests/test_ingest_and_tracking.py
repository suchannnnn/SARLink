"""
Integration rules from report sections 5.2 and 5.6:
duplicates, ordering, validation/dead-letter, mapping, failure detection, recovery.
"""
import asyncio
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.db import session_scope
from app.models import ConnectivityEvent, InvalidMessage, LocationEvent
from app.runtime import adapter, tracking
from app.schemas import PhoneCoords, PhoneFix
from app.models import Node


def bot_msg(seq, lat=7.85, lng=125.32, node="NODE-03", op="OP-001", when=None, **extra):
    when = when or datetime.now(timezone.utc)
    m = {"messageId": f"{node}-{seq:06d}", "eventType": "ResponderLocationUpdated", "occurredAt": when.isoformat(),
         "nodeId": node, "operationId": op, "latitude": lat, "longitude": lng, "accuracyM": 6,
         "battery": 80, "status": "Tracking", "sequence": seq, "brokerHost": "100.101.102.103"}
    m.update(extra)
    return m


def publish(msg, node="NODE-03", op="OP-001", kind="location"):
    return asyncio.run(adapter.from_mqtt(f"sarlink/{op}/nodes/{node}/{kind}", json.dumps(msg).encode()))


def count(model, **where):
    with session_scope() as s:
        q = select(func.count()).select_from(model)
        for k, v in where.items():
            q = q.where(getattr(model, k) == v)
        return s.scalar(q)


def test_valid_bot_message_updates_state_and_history():
    assert publish(bot_msg(1, lat=7.851)) == "accepted"
    st = tracking.nodes["NODE-03"]
    assert st.latitude == 7.851 and st.connectivity == "Online"
    assert st.ingest_path == "mqtt" and st.network == "Tailscale"   # 100.x address -> Tailscale
    assert count(LocationEvent, node_id="NODE-03") == 1


def test_duplicate_message_is_stored_once():
    m = bot_msg(5)
    assert publish(m) == "accepted"
    assert publish(m) == "duplicate"
    assert count(LocationEvent, message_id="NODE-03-000005") == 1
    assert tracking.stats.duplicates == 1


def test_out_of_order_message_does_not_move_marker_but_is_kept():
    now = datetime.now(timezone.utc)
    publish(bot_msg(10, lat=7.900, when=now))
    assert publish(bot_msg(9, lat=7.800, when=now - timedelta(seconds=20))) == "out_of_order"
    assert tracking.nodes["NODE-03"].latitude == 7.900          # current state unchanged
    assert count(LocationEvent, node_id="NODE-03") == 2           # history keeps both
    assert count(LocationEvent, message_id="NODE-03-000009", applied_to_state=False) == 1


def test_restarted_node_with_lower_sequence_but_newer_time_is_accepted():
    now = datetime.now(timezone.utc)
    publish(bot_msg(500, lat=7.9, when=now - timedelta(seconds=5)))
    assert publish(bot_msg(1, lat=7.95, when=now)) == "accepted"
    assert tracking.nodes["NODE-03"].latitude == 7.95


def test_invalid_messages_go_to_dead_letter_log():
    bad_lat = bot_msg(1, lat=999)
    missing = bot_msg(2); del missing["battery"]
    assert publish(bad_lat) == "invalid"
    assert publish(missing) == "invalid"
    assert asyncio.run(adapter.from_mqtt("sarlink/OP-001/nodes/NODE-03/location", b"{not json")) == "invalid"
    assert count(InvalidMessage) == 3
    assert count(LocationEvent) == 0
    assert tracking.stats.invalid == 3


def test_node_cannot_publish_as_another_node():
    spoof = bot_msg(1, node="NODE-04")                            # payload says NODE-04 ...
    assert publish(spoof, node="NODE-03") == "invalid"             # ... but topic is NODE-03


def test_messages_for_non_live_operation_are_rejected():
    assert publish(bot_msg(1, op="OP-002"), op="OP-002") == "invalid"
    assert publish(bot_msg(1, node="NODE-77"), node="NODE-77") == "invalid"   # unknown node


def test_server_owned_fields_are_overwritten():
    m = bot_msg(1, receivedAt="1999-01-01T00:00:00+00:00", ingestPath="https", source="gps")
    publish(m)
    with session_scope() as s:
        row = s.scalar(select(LocationEvent))
        assert row.ingest_path == "mqtt" and row.source == "simulated" and row.received_at.year >= 2025


def test_phone_payload_is_mapped_to_the_canonical_event():
    with session_scope() as s:
        node = s.get(Node, "NODE-01")
    fix = PhoneFix(operationId="OP-001", seq=42, timestamp=1_793_000_000_000,
                   coords=PhoneCoords(latitude=7.8562, longitude=125.3244, accuracy=72.4), batteryLevel=0.74)
    assert asyncio.run(adapter.from_phone_fix(node, fix)) == "accepted"
    with session_scope() as s:
        row = s.scalar(select(LocationEvent).where(LocationEvent.node_id == "NODE-01"))
    assert row.message_id == "NODE-01-000042" and row.battery == 74 and row.source == "gps"
    assert row.ingest_path == "https" and row.network == "Public tunnel"
    assert row.low_accuracy is True                                # 72.4 m > 50 m threshold
    assert abs(row.longitude - 125.3244) < 1e-9                    # full precision kept


def test_heartbeat_timeout_marks_offline_then_recovery():
    publish(bot_msg(1))
    st = tracking.nodes["NODE-03"]
    asyncio.run(tracking.check_liveness(st.last_seen + timedelta(seconds=16)))
    assert st.connectivity == "Stale"
    asyncio.run(tracking.check_liveness(st.last_seen + timedelta(seconds=31)))
    assert st.connectivity == "Offline"
    assert count(ConnectivityEvent, event_type="NodeWentOffline", node_id="NODE-03") == 1
    # unaffected node keeps operating
    publish(bot_msg(1, node="NODE-04"), node="NODE-04")
    assert tracking.nodes["NODE-04"].connectivity == "Online"
    # NODE-03 comes back (buffered replay) -> Reconnected
    publish(bot_msg(2, buffered=True))
    assert st.connectivity == "Online" and st.reconnects == 1
    assert count(ConnectivityEvent, event_type="NodeReconnected", node_id="NODE-03") == 1


def test_heartbeat_message_counts_as_alive():
    hb = bot_msg(3, eventType="NodeHeartbeatReceived")
    for k in ("latitude", "longitude", "accuracyM"):
        hb.pop(k)
    assert publish(hb, kind="heartbeat") == "accepted"
    assert tracking.nodes["NODE-03"].heartbeats == 1
    assert count(LocationEvent) == 0                               # heartbeats are not movement history
