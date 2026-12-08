"""
schemas.py - the contracts (Week 6 and Week 10).

  TelemetryEvent      the ONE canonical event every node message becomes
  PhoneFix/PhoneBeat  what the phone web client sends (browser Geolocation shape)
  *In / *Out models   REST request and response bodies

Validation happens here, so "never trust a node" is enforced in one file.
"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

SCHEMA_VERSION = "1.0"

EventType = Literal["ResponderLocationUpdated", "NodeHeartbeatReceived"]
ResponderStatus = Literal["Tracking", "Idle", "Returning", "SOS"]


class TelemetryEvent(BaseModel):
    """Canonical event (report section 5.2). Bots publish this shape directly over MQTT."""
    messageId: str = Field(min_length=3, max_length=64)
    eventType: EventType
    occurredAt: datetime
    nodeId: str = Field(pattern=r"^NODE-\d{2,4}$")
    operationId: str = Field(min_length=1, max_length=32)
    responderId: str | None = Field(default=None, max_length=32)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    accuracyM: float | None = Field(default=None, ge=0, le=100000)
    battery: int = Field(ge=0, le=100)
    status: ResponderStatus = "Tracking"
    sequence: int = Field(ge=0)
    buffered: bool = False            # True when replayed by store-and-forward
    schemaVersion: str = SCHEMA_VERSION
    # Set by the SERVER only (any value a node sends is overwritten):
    receivedAt: datetime | None = None
    ingestPath: Literal["https", "mqtt"] | None = None
    source: Literal["gps", "simulated"] | None = None

    @field_validator("occurredAt")
    @classmethod
    def must_have_timezone(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("occurredAt must include a timezone offset")
        return v

    def require_position(self) -> None:
        if self.eventType == "ResponderLocationUpdated" and (self.latitude is None or self.longitude is None):
            raise ValueError("latitude and longitude are required for ResponderLocationUpdated")


# --- Phone payloads (Week 4 mapping: phone shape -> canonical shape) ------
class PhoneCoords(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy: float | None = Field(default=None, ge=0)


class PhoneFix(BaseModel):
    operationId: str
    seq: int = Field(ge=0)
    timestamp: int = Field(description="epoch milliseconds from the browser")
    coords: PhoneCoords
    batteryLevel: float | None = Field(default=None, ge=0, le=1, description="0..1 from the Battery API")
    status: ResponderStatus = "Tracking"
    buffered: bool = False


class PhoneBeat(BaseModel):
    operationId: str
    seq: int = Field(ge=0)
    timestamp: int
    batteryLevel: float | None = Field(default=None, ge=0, le=1)
    buffered: bool = False


# --- REST bodies -----------------------------------------------------------
class LoginIn(BaseModel):
    username: str
    password: str


class TokenOut(BaseModel):
    accessToken: str
    tokenType: str = "bearer"
    role: str
    username: str
    expiresInMinutes: int


class OperationIn(BaseModel):
    name: str = Field(min_length=3, max_length=128)
    area: str = ""
    description: str = ""
    heartbeatTimeoutS: int = Field(default=30, ge=5, le=600)
    staleAfterS: int = Field(default=15, ge=2, le=600)
    lowAccuracyM: float = Field(default=50, ge=1, le=1000)
    centerLat: float = Field(default=7.8562, ge=-90, le=90)
    centerLng: float = Field(default=125.3244, ge=-180, le=180)


class OperationPatch(BaseModel):
    status: Literal["Draft", "Live", "Ended"] | None = None
    name: str | None = None
    description: str | None = None
    heartbeatTimeoutS: int | None = Field(default=None, ge=5, le=600)


class ResponderIn(BaseModel):
    id: str = Field(pattern=r"^RESP-\d{3,4}$")
    name: str = Field(min_length=2)
    team: str = "Alpha"
    position: str = "Responder"
    nodeId: str | None = Field(default=None, pattern=r"^NODE-\d{2,4}$")
    nodeKind: Literal["real", "simulated"] = "simulated"
