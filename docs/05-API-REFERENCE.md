# 05 · API, event and message reference (SIA artifacts)

Versioned under `/api/v1` (public) and `/admin/v1` (private). Every error has the same shape:
```json
{"error": {"code": "VALIDATION_ERROR", "message": "Input should be less than or equal to 90", "field": "coords.latitude"}}
```
Codes: `VALIDATION_ERROR` 400 · `UNAUTHORIZED` 401 · `FORBIDDEN` 403 · `NOT_FOUND` 404 · `STATE_CONFLICT` / `ALREADY_EXISTS` 409 · `RATE_LIMITED` 429.

## 1. Public API (FastAPI public app, 127.0.0.1:8000, through ngrok)

Auth: `Authorization: Bearer <accessToken>` unless noted.

| Method | Endpoint | Purpose | Codes | Roles |
|---|---|---|---|---|
| POST | `/api/v1/auth/login` | Sign in, get a JWT (rate limited 10/min) | 200, 401, 429 | anyone |
| GET | `/api/v1/auth/me` | Who am I | 200, 401 | Operator, Admin |
| GET | `/api/v1/operations` | List operations | 200 | Operator, Admin |
| POST | `/api/v1/operations` | Create (status Draft) | 201, 400 | Operator, Admin |
| GET | `/api/v1/operations/{id}` | Operation + config | 200, 404 | Operator, Admin |
| PATCH | `/api/v1/operations/{id}` | Status Draft→Live→Ended, name, timeout | 200, 403, 404, 409 | owner Operator, Admin |
| GET | `/api/v1/responders?team=&status=` | Filterable list merged with live state | 200 | Operator, Admin |
| POST | `/api/v1/responders` | Register a responder (+ optional node) | 201, 400, 409 | Operator, Admin |
| GET | `/api/v1/responders/{id}` | Details + live telemetry | 200, 404 | Operator, Admin |
| GET | `/api/v1/responders/{id}/track?page=&limit=&operationId=` | Paginated movement path | 200, 404 | Operator, Admin |
| GET | `/api/v1/operations/{id}/events?page=&limit=&kind=&nodeId=` | Logs: `all`, `connectivity`, `location` | 200, 400, 404 | Operator, Admin |
| GET | `/api/v1/operations/{id}/tracks?perNode=` | Recent path per node (playback) | 200, 404 | Operator, Admin |
| GET | `/api/v1/operations/{id}/export?format=csv` | CSV history export | 200, 400, 404 | Operator, Admin |
| GET | `/api/v1/nodes?operationId=` | Node Monitor data (state, stats, dashboards) | 200 | Operator, Admin |
| GET | `/api/v1/snapshot` | Full state for a reconnecting dashboard | 200 | Operator, Admin |
| POST | `/api/v1/ingest/location` | Phone fix (fallback channel) | 202, 400, 401, 429 | Node credential |
| POST | `/api/v1/ingest/heartbeat` | Phone heartbeat (fallback channel) | 202, 400, 401, 429 | Node credential |
| GET | `/api/v1/ingest/whoami` | Pairing check | 200, 401 | Node credential |
| WS | `/ws/live?token=` | Snapshot, then live updates | 101; close 4401 | Operator, Admin |
| WS | `/ws/ingest` | Phone channel (primary) | 101; close 4401 | Node credential (first frame) |
| GET | `/healthz` | Liveness for the admin health check | 200 | anyone |

Node credential = headers `X-Node-Id: NODE-01` and `X-Node-Key: <key>` (or the WS auth frame).

## 2. Private admin API (FastAPI admin app, Tailscale IP :8001, never tunneled)

Requires the **private network path and** the **Admin** role. Swagger UI at `/docs`.

| Method | Endpoint | Purpose | Codes |
|---|---|---|---|
| POST | `/admin/v1/auth/login` | Admin sign-in on the private listener | 200, 401 |
| POST | `/admin/v1/nodes/{id}/credential` | Issue/rotate a phone key (shown once) | 201, 403, 404 |
| POST | `/admin/v1/nodes/{id}/revoke` | Revoke a node immediately | 200, 403, 404 |
| GET | `/admin/v1/nodes` | Credential status of all nodes | 200, 403 |
| GET | `/admin/v1/audit?page=&limit=` | Logins, denials, credential changes | 200, 403 |
| GET | `/admin/v1/invalid-messages?page=&limit=` | Dead-letter log | 200, 403 |
| GET | `/admin/v1/health` | Database, broker, public app, tunnel (exactly one, to :8000) | 200, 403 |

## 3. Canonical event (report 5.2), schema version 1.0

```json
{
  "messageId": "NODE-05-000318",            "eventType": "ResponderLocationUpdated",
  "occurredAt": "2026-10-22T10:43:02+08:00", "receivedAt": "2026-10-22T02:43:02.148+00:00",
  "nodeId": "NODE-05", "operationId": "OP-001", "responderId": "RESP-005",
  "source": "simulated", "ingestPath": "mqtt",
  "latitude": 7.8562, "longitude": 125.3244, "accuracyM": 8,
  "battery": 74, "status": "Tracking", "sequence": 318, "buffered": false, "schemaVersion": "1.0"
}
```

| Field | Set by | Rule |
|---|---|---|
| `messageId` | node | Unique; UNIQUE in MySQL. Format `NODE-xx-<seq>` |
| `eventType` | node | `ResponderLocationUpdated` or `NodeHeartbeatReceived` (must match the topic) |
| `occurredAt` | node | ISO-8601 **with offset**; node clock; used for ordering within a node |
| `receivedAt` | **server** | Server clock; used for latency and the heartbeat timeout |
| `ingestPath` | **server** | `mqtt` (bots) or `https` (phones, WSS or POST) |
| `source` | **server** | `simulated` or `gps`, from the node registry |
| `latitude/longitude` | node | Required for location events; −90..90 / −180..180 |
| `accuracyM` | node | > operation `lowAccuracyM` (default 50) → flagged `lowAccuracy`, not dropped |
| `battery` | node | 0..100 |
| `status` | node | `Tracking`, `Idle`, `Returning`, `SOS` |
| `sequence` | node | Per-node counter, persisted across restarts |
| `buffered` | node | `true` when replayed by store-and-forward (excluded from latency) |

Events produced by the tracking service: `NodeWentOffline`, `NodeReconnected` (with `downtimeS`).

## 4. MQTT (private broker)

| Topic | Publisher | Payload |
|---|---|---|
| `sarlink/{operationId}/nodes/{nodeId}/location` | bot `{nodeId}` | canonical event, `ResponderLocationUpdated` |
| `sarlink/{operationId}/nodes/{nodeId}/heartbeat` | bot `{nodeId}` | canonical event, `NodeHeartbeatReceived` (no position) |

QoS 1 (at-least-once). Broker ACL: user `NODE-xx` may **write only** `sarlink/+/nodes/NODE-xx/#`;
user `fastapi-service` may **read** `sarlink/#`. Anonymous clients are refused.

## 5. Phone payload → canonical mapping (Week 4)

| Phone field (`phone.js`) | Canonical field |
|---|---|
| credential `X-Node-Id` | `nodeId` |
| `seq` | `sequence`, and `messageId = NODE-xx-%06d` |
| `timestamp` (epoch ms) | `occurredAt` (UTC ISO-8601) |
| `coords.latitude`, `coords.longitude` | `latitude`, `longitude` |
| `coords.accuracy` | `accuracyM` |
| `batteryLevel` (0..1) | `battery` (0..100) |
| — | `source = gps`, `ingestPath = https`, `receivedAt = now` (server) |

## 6. WebSocket messages to dashboards (`/ws/live`)

| `type` | When | Content |
|---|---|---|
| `snapshot` | On connect | `nodes[]`, `stats`, `dashboards`, `serverTime` |
| `node.update` | Every accepted message or Stale change | `node` (full state), optional `fix {lat,lng,at,applied,buffered}` |
| `connectivity` | Offline / Reconnected | `event {eventType,nodeId,at,downtimeS,detail}`, `node` |
| `broker` | Subscriber connects/disconnects | `connected` |
| `dashboards` | A dashboard joins/leaves | `count` |

## 7. RBAC matrix (report 5.4)

| Role | Operations | Live tracking | Responders | Node monitor | History / export | Admin API (private) |
|---|---|---|---|---|---|---|
| Operator | Create; edit own | Read | Read, register | Read | Read, export | No (403) |
| Admin | Full | Read | Full | Read | Read, export | Full, only over Tailscale |
| Node (service identity) | — | — | — | Publish own topics / own ingest only | — | No |

## 8. Ports and bind addresses (Appendix A.1)

| Port | Service | Bind | Reachable from |
|---|---|---|---|
| 8000 | FastAPI public app | 127.0.0.1 | ngrok agent → internet |
| 8001 | FastAPI admin app | Tailscale IP | Tailnet devices allowed by ACL |
| 1883 | Mosquitto | 127.0.0.1 + Tailscale IP (+ LAN only for fallback) | Host, `tag:bot` |
| 3306 | MySQL | 127.0.0.1 | Host only (SSH tunnel for admins) |
