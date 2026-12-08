# 01 · Architecture: how SARLink is built, module by module

This document lets any of the five members explain any part of the code. Every module has
**one job**. If you can say that job in one sentence, you can defend the module.

---

## 1. The big picture in four sentences

1. **Nodes** (2 phones and 8 bots) are independent programs that only *send messages*; they share no memory with anything.
2. An **ingest adapter** turns both kinds of message (phone HTTPS/WSS and bot MQTT) into **one canonical event**.
3. The **tracking service** keeps the current state of every node, writes history to **MySQL**, detects silent nodes, and **broadcasts** every change.
4. **Dashboards** are replicas: each one receives the same broadcast over WSS and shows the same state.

Around that core sits the **access model**: only the public FastAPI app is tunneled through ngrok.
The broker, the database, and the admin app are reachable only on the host or over Tailscale.

---

## 2. Trace one message end to end (memorize this)

### A bot fix (private path)

```
nodes/bot.py                 builds {"messageId":"NODE-05-000318","eventType":"ResponderLocationUpdated",...}
   | MQTT publish, QoS 1, topic sarlink/OP-001/nodes/NODE-05/location
   | (username NODE-05: the broker ACL lets it write ONLY under nodes/NODE-05/)
   v
Mosquitto (private core)     checks password + ACL, delivers to the subscriber
   v
app/messaging/mqtt_subscriber.py    receives it, hands bytes to the adapter
   v
app/services/ingest.py  from_mqtt()  parse JSON -> validate (schemas.TelemetryEvent)
                                     -> topic node == payload node? -> set receivedAt, ingestPath="mqtt"
                                     invalid? -> dead_letter() -> invalid_messages table
   v
app/services/tracking.py handle()    1 unknown node / op not Live?      -> reject (dead-letter)
                                     2 messageId seen before?           -> "duplicate", stop
                                     3 mark alive; was Offline?         -> NodeReconnected event
                                     4 newer than current state?        -> move the marker (else history only)
                                     5 INSERT location_events (UNIQUE message_id = last duplicate guard)
                                     6 hub.publish({"type":"node.update",...})
   v
app/services/broadcaster.py  Hub     sends the same JSON to every connected dashboard
   v (WSS through ngrok)
frontend/js/store.js                 updates this dashboard's replica, notifies screens
   v
frontend/js/screens/live.js          moves marker 05, extends its trail
```

### A phone fix (public path)

```
frontend/phone.html + js/phone.js    browser Geolocation API -> {seq, timestamp, coords{...}, batteryLevel}
   | WSS /ws/ingest through ngrok (falls back to HTTPS POST /api/v1/ingest/location)
   | first frame = {"type":"auth","nodeId":"NODE-01","nodeKey":"..."}   per-phone credential
   v
app/api/public/ws_ingest.py          checks the credential, then for each frame:
   v
app/services/ingest.py  from_phone_fix()   MAPS the phone shape to the canonical event (Week 4 mapping)
   v
tracking.handle()  ... identical from here on. The rest of the system cannot tell a phone from a bot.
```

### A node goes silent

```
app/services/heartbeat.py            every 1 s: tracking.check_liveness()
   silence > staleAfterS (15 s)      -> Stale (yellow)
   silence > heartbeatTimeoutS (30s) -> Offline (red) + NodeWentOffline row + broadcast
next message from that node          -> tracking.handle() emits NodeReconnected with the downtime
```
Silence is measured with `receivedAt` on the **server clock**, so a phone with a wrong clock cannot cause false alarms.

---

## 3. Backend modules (`backend/app/`)

| File | One-sentence job | Course concept |
|---|---|---|
| `config.py` | Reads every setting (DB URL, broker address, timeouts, secrets) from `.env`, never from code. | Week 11 secrets |
| `db.py` | Creates the database connection and session; stores time as UTC. | Week 4 system of record |
| `models.py` | Defines the 8 MySQL tables. `location_events.message_id` is UNIQUE, so a duplicate can never be stored twice. Coordinates are DOUBLE (MySQL FLOAT would round longitudes by roughly 100 m). | Week 4, Week 10 idempotency |
| `schemas.py` | The contracts: the canonical `TelemetryEvent`, the phone payload shape, and request bodies. All validation lives here. | Week 6 validation, Week 10 schema |
| `errors.py` | Makes every error look the same: `{"error":{"code","message","field"}}`. | Week 6 error format |
| `security.py` | Password hashing (bcrypt), JWT tokens, `require_role()` RBAC check, per-phone credential check. Denials are audited. | Week 11 authN/authZ |
| `ratelimit.py` | Sliding-window limit per client (login 10/min, writes, ingest). Uses `X-Forwarded-For` because behind ngrok every request comes from 127.0.0.1. | Week 11 rate limiting |
| `runtime.py` | Creates the single shared `hub`, `tracking`, and `adapter` objects that every entry point uses. | - |
| `public.py` | **Entry point 1** (port 8000, tunneled). Serves the dashboard, `/api/v1`, `/ws/live`, `/ws/ingest`, and starts the MQTT subscriber and heartbeat monitor. Has **no admin routes**. | Week 9 gateway, 3.5 |
| `admin.py` | **Entry point 2** (Tailscale IP, port 8001, never tunneled). Credential issue/revoke, audit, dead-letter view, health. | 3.5 private core |
| `seed.py` | Creates tables, 2 users, 10 responders, 10 nodes, operation OP-001, and the 2 phone keys. | - |

### Services (`backend/app/services/`)

| File | One-sentence job | Distributed-systems concept |
|---|---|---|
| `ingest.py` | **Ingest adapter**: converts bot MQTT and phone payloads into one canonical event; bad messages go to the dead-letter log. | Message passing, Week 7 transformation, DLQ |
| `tracking.py` | **Tracking service**: current state per node, ordering and duplicate rules, liveness, persistence, broadcast. | Concurrency, ordering, failure detection, recovery |
| `heartbeat.py` | Background task that calls the liveness check every second. | Failure detection |
| `broadcaster.py` | **WebSocket hub**: sends each state change to every connected dashboard; a dead client never blocks the others. | Replication, eventual consistency |
| `history.py` | Read side: paginated tracks, event log, playback tracks, CSV export. | Week 4 batch vs real time |
| `audit.py` | Append-only audit rows (logins, denials, credential changes). There is deliberately no update or delete function. | Week 11 audit |

### Messaging and API

| File | Job |
|---|---|
| `messaging/mqtt_subscriber.py` | Connects to the broker as `fastapi-service` (read-only ACL), subscribes to `sarlink/+/nodes/+/+`, retries with backoff if the broker is down, and reports broker status to the Node Monitor. |
| `api/public/auth.py` | `POST /api/v1/auth/login`, `GET /api/v1/auth/me` |
| `api/public/operations.py` | Create/read/update operations; Draft → Live → Ended; 409 on illegal transitions; Operators edit only their own. |
| `api/public/responders.py` | Responder list (filters), register, details, paginated track. |
| `api/public/history.py` | Event log, playback tracks, CSV export. |
| `api/public/nodes.py` | Node Monitor data and the REST snapshot used to resync. |
| `api/public/ingest.py` | Phone ingest over HTTPS POST (fallback channel) + `whoami` for pairing. |
| `api/public/ws_ingest.py` | Phone ingest over WSS (primary channel): auth frame, then acked frames, so order is kept. |
| `api/public/ws.py` | `/ws/live`: checks the token, sends a snapshot, then streams updates to the dashboard. |
| `api/admin/routes.py` | `/admin/v1/...`: Admin role **and** the private network path are both required. |

### Why is the state safe with 10 nodes writing at once? (concurrency)
All current state lives in one `TrackingService` object and is only changed from the asyncio
event loop, which runs on **one thread**. Between "is this newer?" and "update the marker" there is
no `await`, so two messages can never interleave inside that step. Slow work (MySQL writes) is pushed
to worker threads with `asyncio.to_thread`, so the loop never blocks.

### The ordering rule (out-of-order messages)
An event moves the marker only if `sequence > last sequence` **or** `occurredAt > last occurredAt`.
- A replayed (buffered) old fix: lower sequence **and** older time → history only, marked `applied_to_state = false`.
- A bot that restarted and lost its counter: lower sequence but newer time → accepted.
History always keeps every message.

---

## 4. Node modules (`nodes/`)

| File | Job |
|---|---|
| `bot.py` | One simulated responder: walks a route with 5-10 m jitter and varying speed, drains its battery, publishes location every 2 s and a heartbeat every 5 s, has random short dropouts and an optional scripted outage (`--drop-at/--drop-for`) or crash (`--fail-at`). |
| `store_forward.py` | `Outbox` buffers messages while offline and replays them **in order** with `buffered=true`; `SequenceStore` saves the sequence number to disk so restarts keep message IDs unique. |
| `routes.py` | Where bots walk. Generates spread-out loops, or uses `routes.json` if you trace real roads (see the installation guide). |
| `run_bots.py` | Starts each bot as a **separate OS process** and lets you type `stop NODE-05` / `start NODE-05` during the demo. |

## 5. Frontend modules (`frontend/`)

| File | Job |
|---|---|
| `js/api.js` | The only place that calls REST: adds the token, parses errors, redirects to login on 401. |
| `js/store.js` | This dashboard's **replica**: REST snapshot first, then WSS updates; reconnects with backoff and resyncs. |
| `js/app.js` | Hash router + shell (operation picker, socket status, dashboard count, toasts). |
| `js/ui.js` | Shared formatting, badges, map setup, marker icons (circle = real phone, diamond = bot; colour = connectivity). |
| `js/screens/login.js` | Wireframe 1: Secure Login |
| `js/screens/operations.js` | Wireframe 2: Operation Setup |
| `js/screens/live.js` | Wireframe 3: Live Tracking Dashboard |
| `js/screens/responders.js` | Wireframe 4: Responder List (Real/Simulated badge, network path, GPS accuracy) |
| `js/screens/details.js` | Wireframe 5: Responder Tracking Details |
| `js/screens/monitor.js` | Wireframe 6: Distributed Node Monitor (the "evidence screen") |
| `js/screens/history.js` | Wireframe 7: Tracking History and Logs (playback + CSV) |
| `phone.html`, `js/phone.js` | The real GPS node: pairing, `watchPosition`, WSS with acks, localStorage outbox, wake lock. |
| `vendor/leaflet/` | Leaflet 1.9.4 served locally, so the dashboard does not depend on a CDN on demo day. |

---

## 6. Data model (MySQL)

```
users(id, username, password_hash[bcrypt], role)
operations(id 'OP-001', name, status Draft|Live|Ended, heartbeat_timeout_s, stale_after_s, low_accuracy_m, ...)
responders(id 'RESP-001', name, team, position)
nodes(id 'NODE-01', responder_id -> responders, kind real|simulated, credential_hash, revoked)
location_events(message_id UNIQUE, operation_id, node_id, occurred_at, received_at, lat, lng DOUBLE,
                accuracy_m, battery, status, sequence, source, ingest_path, network,
                low_accuracy, buffered, applied_to_state)          <- append-only history
connectivity_events(node_id, event_type NodeWentOffline|NodeReconnected, at, downtime_s, detail)
invalid_messages(received_at, ingest_path, node_hint, reason, raw)  <- dead-letter log
audit_log(at, actor, action, outcome success|denied|failed, ip, detail)  <- append-only
```

---

## 7. Where each requirement lives

| Requirement (report) | Where in the code |
|---|---|
| ≥4 independent nodes (we run 10) | `nodes/bot.py` ×8 processes on 2+ machines, `frontend/js/phone.js` ×2 phones |
| Async central service, MQTT + WebSocket | `public.py` lifespan, `mqtt_subscriber.py`, `ws.py`, `ws_ingest.py` |
| Validation, current state | `schemas.py`, `ingest.py`, `tracking.py` |
| Synchronized dashboards | `broadcaster.py` + `frontend/js/store.js` |
| Live + historical tracking | `live.js`, `details.js`, `history.py`, `history.js` |
| Offline after timeout, Online on resume | `heartbeat.py`, `tracking.check_liveness`, `tracking._mark_alive` |
| Store-and-forward | `nodes/store_forward.py`, phone outbox in `phone.js` |
| Duplicates / ordering / DLQ | `tracking.handle` steps 2 and 4, UNIQUE constraint, `ingest.dead_letter` |
| RBAC, tokens, node credentials, rate limits, audit | `security.py`, `ratelimit.py`, `audit.py` |
| Public edge / private core | `public.py` vs `admin.py`, bind addresses in `docs/02`, `deploy/` |
| Broker ACL (node writes only its own topics) | `deploy/mosquitto/acl` |
| Tailscale ACLs | `deploy/tailscale/policy.hujson` |

## 8. Honest limitations (say these before the panel does)

- **Single points of failure:** the broker, the FastAPI process, the host's Tailscale connection, and the ngrok tunnel. Production fix: clustered broker, several API instances behind a load balancer, a managed database, and a cloud gateway instead of a tunnel.
- **In-memory rate limiting and duplicate cache** work for one process. With several instances they would move to Redis.
- **Network path label for bots** ("Tailscale", "LAN") is classified by the server from the broker address the bot reports it dialed. MQTT does not give the server the publisher's IP.
- **Phone latency** includes clock skew between phone and server. That is why the timeout uses `receivedAt`.
- **Browser GPS** can be throttled when the screen locks; the page holds a wake lock and the Node Monitor shows Stale/Offline honestly.
