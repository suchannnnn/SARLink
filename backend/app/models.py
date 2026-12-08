"""
models.py - the MySQL tables (system of record).

  users                 people who log in (Operator / Admin)
  operations            a search-and-rescue operation (Draft -> Live -> Ended)
  responders            the people being tracked
  nodes                 the devices that report for a responder (real phone or bot)
  location_events       append-only movement history (one row per accepted fix)
  connectivity_events   NodeWentOffline / NodeReconnected log
  invalid_messages      the dead-letter log for rejected messages (Week 7)
  audit_log             logins, permission denials, credential changes (Week 11)

Coordinates use DOUBLE: MySQL FLOAT is single precision and rounds
longitudes like 125.32441 to 125.324 (about 100 m of error).
"""
from datetime import datetime

from sqlalchemy import (Boolean, DateTime, Double, ForeignKey, Integer, String, Text,
                        UniqueConstraint, Index)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, to_db, utcnow


def _now():
    return to_db(utcnow())


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    full_name: Mapped[str] = mapped_column(String(128), default="")
    password_hash: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(16))  # "Operator" | "Admin"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), default=_now)


class Operation(Base):
    __tablename__ = "operations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # e.g. OP-001
    name: Mapped[str] = mapped_column(String(128))
    area: Mapped[str] = mapped_column(String(128), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="Draft")  # Draft | Live | Ended
    heartbeat_timeout_s: Mapped[int] = mapped_column(Integer, default=30)
    stale_after_s: Mapped[int] = mapped_column(Integer, default=15)
    low_accuracy_m: Mapped[float] = mapped_column(Double, default=50.0)
    center_lat: Mapped[float] = mapped_column(Double, default=7.8562)
    center_lng: Mapped[float] = mapped_column(Double, default=125.3244)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), default=_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)


class Responder(Base):
    __tablename__ = "responders"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # e.g. RESP-001
    name: Mapped[str] = mapped_column(String(128))
    team: Mapped[str] = mapped_column(String(64), default="Alpha")
    position: Mapped[str] = mapped_column(String(64), default="Responder")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), default=_now)


class Node(Base):
    __tablename__ = "nodes"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # e.g. NODE-01
    responder_id: Mapped[str] = mapped_column(ForeignKey("responders.id"))
    kind: Mapped[str] = mapped_column(String(16))  # "real" | "simulated"
    label: Mapped[str] = mapped_column(String(64), default="")
    # Phone nodes authenticate to the HTTPS ingest endpoint with this credential.
    credential_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    credential_issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class LocationEvent(Base):
    """ResponderLocationUpdated, append-only. message_id is UNIQUE -> duplicates are impossible."""
    __tablename__ = "location_events"
    __table_args__ = (
        UniqueConstraint("message_id", name="uq_location_message_id"),
        Index("ix_loc_node_time", "node_id", "occurred_at"),
        Index("ix_loc_op_time", "operation_id", "received_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[str] = mapped_column(String(64))
    operation_id: Mapped[str] = mapped_column(String(32))
    node_id: Mapped[str] = mapped_column(String(32))
    responder_id: Mapped[str] = mapped_column(String(32))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=False))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=False))
    latitude: Mapped[float] = mapped_column(Double)
    longitude: Mapped[float] = mapped_column(Double)
    accuracy_m: Mapped[float | None] = mapped_column(Double, nullable=True)
    battery: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))
    sequence: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(16))        # gps | simulated
    ingest_path: Mapped[str] = mapped_column(String(16))   # https | mqtt
    network: Mapped[str] = mapped_column(String(16), default="")  # Public tunnel | Tailscale | LAN | Local
    low_accuracy: Mapped[bool] = mapped_column(Boolean, default=False)
    buffered: Mapped[bool] = mapped_column(Boolean, default=False)
    applied_to_state: Mapped[bool] = mapped_column(Boolean, default=True)


class ConnectivityEvent(Base):
    __tablename__ = "connectivity_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    operation_id: Mapped[str] = mapped_column(String(32), index=True)
    node_id: Mapped[str] = mapped_column(String(32))
    event_type: Mapped[str] = mapped_column(String(32))  # NodeWentOffline | NodeReconnected
    at: Mapped[datetime] = mapped_column(DateTime(timezone=False), default=_now)
    downtime_s: Mapped[float | None] = mapped_column(Double, nullable=True)
    detail: Mapped[str] = mapped_column(Text, default="")


class InvalidMessage(Base):
    """Dead-letter log: anything rejected by validation lands here with the reason."""
    __tablename__ = "invalid_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), default=_now)
    ingest_path: Mapped[str] = mapped_column(String(16))
    node_hint: Mapped[str] = mapped_column(String(64), default="")
    reason: Mapped[str] = mapped_column(Text)
    raw: Mapped[str] = mapped_column(Text)


class AuditLog(Base):
    """Append-only audit trail. Nothing in the code updates or deletes rows here."""
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=False), default=_now)
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(16))  # success | denied | failed
    ip: Mapped[str] = mapped_column(String(64), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
