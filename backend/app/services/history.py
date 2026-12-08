"""
services/history.py - read side of the system of record.

Paginated movement paths, connectivity/event logs, track bundles for map
playback, and CSV export (the batch side of Week 4; the WebSocket is real time).
"""
import csv
import io

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import iso
from ..models import ConnectivityEvent, LocationEvent


def page_args(page: int, limit: int) -> tuple[int, int]:
    page = max(1, page)
    limit = max(1, min(limit, 500))
    return page, limit


def loc_dict(e: LocationEvent) -> dict:
    return {"messageId": e.message_id, "nodeId": e.node_id, "responderId": e.responder_id,
            "operationId": e.operation_id, "occurredAt": iso(e.occurred_at), "receivedAt": iso(e.received_at),
            "latitude": e.latitude, "longitude": e.longitude, "accuracyM": e.accuracy_m, "battery": e.battery,
            "status": e.status, "sequence": e.sequence, "source": e.source, "ingestPath": e.ingest_path,
            "network": e.network, "lowAccuracy": e.low_accuracy, "buffered": e.buffered,
            "appliedToState": e.applied_to_state}


def conn_dict(e: ConnectivityEvent) -> dict:
    return {"id": e.id, "eventType": e.event_type, "nodeId": e.node_id, "operationId": e.operation_id,
            "at": iso(e.at), "downtimeS": e.downtime_s, "detail": e.detail}


def responder_track(db: Session, responder_id: str, operation_id: str | None, page: int, limit: int) -> dict:
    page, limit = page_args(page, limit)
    q = select(LocationEvent).where(LocationEvent.responder_id == responder_id)
    if operation_id:
        q = q.where(LocationEvent.operation_id == operation_id)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.execute(q.order_by(LocationEvent.occurred_at.desc(), LocationEvent.sequence.desc())
                      .offset((page - 1) * limit).limit(limit)).scalars().all()
    return {"items": [loc_dict(r) for r in rows], "page": page, "limit": limit, "total": total}


def operation_events(db: Session, operation_id: str, kind: str, page: int, limit: int, node_id: str | None) -> dict:
    """kind = connectivity | location | all (merged, newest first)."""
    page, limit = page_args(page, limit)
    need = page * limit
    items, total = [], 0
    if kind in ("connectivity", "all"):
        q = select(ConnectivityEvent).where(ConnectivityEvent.operation_id == operation_id)
        if node_id:
            q = q.where(ConnectivityEvent.node_id == node_id)
        total += db.scalar(select(func.count()).select_from(q.subquery()))
        for r in db.execute(q.order_by(ConnectivityEvent.at.desc()).limit(need)).scalars():
            items.append({"kind": "connectivity", "time": iso(r.at), **conn_dict(r)})
    if kind in ("location", "all"):
        q = select(LocationEvent).where(LocationEvent.operation_id == operation_id)
        if node_id:
            q = q.where(LocationEvent.node_id == node_id)
        total += db.scalar(select(func.count()).select_from(q.subquery()))
        for r in db.execute(q.order_by(LocationEvent.received_at.desc()).limit(need)).scalars():
            items.append({"kind": "location", "time": iso(r.received_at),
                          "eventType": "ResponderLocationUpdated", **loc_dict(r)})
    items.sort(key=lambda x: x["time"], reverse=True)
    return {"items": items[(page - 1) * limit: page * limit], "page": page, "limit": limit, "total": total}


def operation_tracks(db: Session, operation_id: str, per_node: int = 300) -> dict:
    """Recent path per node, oldest first - used to draw trails and for playback."""
    rows = db.execute(select(LocationEvent).where(LocationEvent.operation_id == operation_id)
                      .order_by(LocationEvent.occurred_at.desc()).limit(per_node * 12)).scalars().all()
    tracks: dict[str, list] = {}
    for r in rows:
        t = tracks.setdefault(r.node_id, [])
        if len(t) < per_node:
            t.append({"lat": r.latitude, "lng": r.longitude, "at": iso(r.occurred_at), "battery": r.battery,
                      "status": r.status, "lowAccuracy": r.low_accuracy})
    for t in tracks.values():
        t.reverse()
    return tracks


def export_csv(db: Session, operation_id: str) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["record", "time_utc", "node_id", "responder_id", "event", "latitude", "longitude",
                "accuracy_m", "battery", "status", "sequence", "source", "ingest_path", "network",
                "buffered", "applied_to_state", "message_id", "downtime_s", "detail"])
    for r in db.execute(select(LocationEvent).where(LocationEvent.operation_id == operation_id)
                        .order_by(LocationEvent.occurred_at)).scalars():
        w.writerow(["location", iso(r.occurred_at), r.node_id, r.responder_id, "ResponderLocationUpdated",
                    r.latitude, r.longitude, r.accuracy_m, r.battery, r.status, r.sequence, r.source,
                    r.ingest_path, r.network, r.buffered, r.applied_to_state, r.message_id, "", ""])
    for r in db.execute(select(ConnectivityEvent).where(ConnectivityEvent.operation_id == operation_id)
                        .order_by(ConnectivityEvent.at)).scalars():
        w.writerow(["connectivity", iso(r.at), r.node_id, "", r.event_type, "", "", "", "", "", "", "",
                    "", "", "", "", "", r.downtime_s, r.detail])
    return buf.getvalue()
