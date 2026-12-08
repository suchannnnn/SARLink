# 04 · Presentation and live demo

Goal: in about 18 minutes, show that SARLink **works** (Distributed Systems) and that it is **well
reasoned** (SIA), then survive Q&A. The demo is scripted, so every member knows what to click and what to say.

---

## 1. Before demo day

| When | Task | Owner |
|---|---|---|
| 1 week before | Full rehearsal #1 with the real network setup (Install Parts C-E). Fix what breaks | All |
| 1 week before | **Record the outdoor GPS walk** (test G1) and a full demo run as **backup videos** | M4, M5 |
| 3 days before | Check ngrok and Tailscale plan usage (dashboard → Usage); confirm all 5 members can sign in to Tailscale | M5 |
| 2 days before | Full rehearsal #2 with a timer. Cut anything that runs over | All |
| 2 days before | Collect all evidence files (03-TESTING checklist) into `evidence/`; export the slide deck | M1 |
| Night before | Charge both phones and all laptops; load mobile data on both phones; pack chargers and a hotspot | All |
| Night before | `python -m app.seed --reset ...` for a clean database; re-pair the phones; write the new keys in the private notes | M2 |

**Ask the venue:** Is there power at the table? Does the venue Wi-Fi block outbound connections? (Plan to
use a phone hotspot for the host if unsure.) Can the phones go near a window or outside for GPS?

---

## 2. Demo day: 60 minutes before

Follow Install **Part G** start order, then tick every box:

- [ ] Host on power, sleep disabled, notifications muted, big font in terminals
- [ ] `tailscale status` shows host and both bot laptops
- [ ] `docker ps`: mysql and mosquitto **Up**
- [ ] Terminal 1 public app, terminal 2 admin app, terminal 3 `ngrok http 8000`
- [ ] Bot laptop A: `run_bots.py NODE-03..06`; bot laptop B: `NODE-07..10`
- [ ] Phones: `phone.html` → Start tracking → Channel shows **WebSocket (wss)**; screen stays on
- [ ] Admin Swagger `GET /admin/v1/health`: database, broker, publicApp, tunnel all **ok**
- [ ] Projector: dashboard signed in as `operator`, Live Tracking screen, zoomed to the area
- [ ] Second device on **mobile data** with the dashboard open (for the sync + public-access shot)
- [ ] Backup video files open in a player, paused at 0:00
- [ ] Browser tabs ready: (1) dashboard, (2) admin Swagger on Tailscale, (3) ngrok inspector `127.0.0.1:4040`, (4) the slide deck

---

## 3. Roles during the demo

| Member | During the demo |
|---|---|
| **M1 Project Lead** | Narrates; owns slides 1-4 and the SIA justification; moderates Q&A |
| **M2 Backend** | Drives the host terminals (restart test, scenario test run); answers API/concurrency questions |
| **M3 Frontend** | Drives the projected dashboard; switches screens on cue |
| **M4 Nodes/DB** | Controls `run_bots` (stop/start commands); handles a phone; answers schema/event questions |
| **M5 Network/Security** | Holds the mobile-data device and the second phone; runs the exposure test; shows admin Swagger; answers access-model questions |

---

## 4. Demo script (about 18 minutes)

> Lines in *italics* are suggested wording. Say them in your own words, but hit the point.

### 0:00 · Problem and goal (M1, 1 min) · *slide*
*"During search and rescue, commanders lose track of where responders are and whether they're still
connected. SARLink is a distributed tracking system: ten independent nodes report positions, one
service keeps the state, and every dashboard sees the same picture in real time, from anywhere, securely."*

### 1:00 · Architecture and access model (M1, 2 min) · *slide with the zone diagram*
- Point at the double line: *"Above it, the public edge: one FastAPI app, tunneled by ngrok on port 8000, HTTPS and WSS, every endpoint authenticated. Below it, the private core: the broker, MySQL and the admin app, reachable only on the host or over Tailscale."*
- *"We considered putting everything in a VPN. That fails the public-access requirement and makes the phones fragile, so the VPN covers only the bots and admin access (report 5.8)."*
- *"Style: client-server for dashboards, event-driven for telemetry, and a modular monolith inside, with two entry points over one service layer."*

### 3:00 · Public access, DNS + SSL (M5 + M3, 1 min)
- M5 holds up the phone **on mobile data**, opens the ngrok URL, and shows the padlock. M3 shows the same URL on the projector.
- *"This is a public DNS name with a valid certificate. The phone isn't on our network or our VPN."*

### 4:00 · Live dashboard and replication (M3, 2 min) · **Live Tracking**
- Ten markers: *"Circles are the two real Android phones using GPS; diamonds are eight Python bots running as separate processes on two laptops."*
- Header: *"3 dashboards"*. M5 shows the phone dashboard next to the projector: *"Same state on both. Every dashboard is a replica fed by the same WebSocket broadcast."*

### 6:00 · Node Monitor, the distributed evidence (M3, 1.5 min) · **Node Monitor**
- Path column: *"Phones arrive through the public tunnel over HTTPS; bots through MQTT over Tailscale. Two different networks, one canonical event; the ingest adapter hides the difference."*
- Latency column: *"Phones on mobile data are slower and noisier than bots, which is what real distributed links look like."*
- Counters: accepted, duplicates dropped, out-of-order, invalid (dead-letter), broker status.

### 7:30 · Partial failure and recovery (M4 + M3, 2.5 min) · **Live + Node Monitor**
- M4 types `stop NODE-05`. M1 starts a visible timer.
- *"The node is gone: no message, no goodbye. The server notices only the silence."* At ~15 s it turns **yellow (Stale)**, and at ~30 s **red (Offline)** with a toast.
- *"The other nine keep moving. That's partial failure: one node failing doesn't take down the system."*
- M4 types `start NODE-05` → **Reconnected** toast. Switch to **History** and show the `NodeWentOffline` / `NodeReconnected` rows with downtime.

### 10:00 · Store-and-forward on a real phone (M5, 2 min)
- M5 puts phone 2 in **airplane mode**. The phone page shows **BUFFERING** and the buffered count rising.
- After ~35 s the dashboard marks NODE-02 Offline. Airplane mode off: the queue drains, **Reconnected**, and the gap in the trail fills in.
- *"While disconnected the phone kept every fix with its sequence number, then replayed them in order. History is complete; the marker only moved forward."* (Responder Details: rows tagged **buffered**.)

### 12:00 · Integration rules and security (M2 + M5, 3 min)
- M2 runs `python scripts/scenario_tests.py ...` on the host (prepared command, NODE-10 stopped beforehand). Read 3-4 lines aloud:
  *"Duplicate: published twice, stored once. Out-of-order: kept in history, didn't move the marker. Invalid: rejected to the dead-letter log. A bot publishing on another node's topic: dropped by the broker ACL."*
- M5, in the browser: `https://<ngrok>/admin/v1/health` → **404**. *"Admin functions don't exist on the public app, so no misconfiguration of the tunnel can expose them."*
- M5, admin Swagger over Tailscale → `GET /admin/v1/health` → **200**, one tunnel to 8000. *"Same request, private path, Admin role: allowed. Two locks: the network and the role."*
- Show the exposure-test evidence file from outside: 1883, 3306, 8001 all closed.

### 15:00 · History and logs (M3, 1 min) · **History & Logs**
- Drag the playback slider; press Play at 120×. Click **Export CSV**: *"Live is real-time; export is the batch view. MySQL is the system of record."*

### 16:00 · Why it is built this way (M1, 2 min) · *slides*
- Week 3 selection questions → modular monolith (*"one team, ten nodes, seven screens; microservices would add cost with no benefit"*); natural split points if it grew: ingestion, tracking, history.
- Trade-off table (report 5.8): VPN-only vs public-only vs **edge + core**.
- **Limitations, said plainly:** broker, server, host Tailscale link and ngrok are single points of failure. *"In production: clustered broker, several API instances behind a load balancer, a managed database, a cloud gateway instead of a tunnel."*

### 18:00 · Q&A

---

## 5. Concept → what to point at

| Concept (DS / SIA week) | Point at |
|---|---|
| Independent processes, no shared memory | `run_bots` terminal (separate PIDs), two laptops + two phones |
| Message passing | MQTT topics, WSS frames, Node Monitor message counts |
| Concurrency | Load test evidence: 1,600 messages from 8 nodes, none lost or doubled |
| Replication / eventual consistency (W10) | 3 dashboards; a reconnecting dashboard resyncs from the snapshot |
| Failure detection | Heartbeat timeout on the server clock; Stale → Offline |
| Fault tolerance / recovery | Stop one bot; others continue; Reconnected with downtime |
| Ordering / idempotency (W10) | `appliedToState=false` rows; UNIQUE `message_id` |
| Middleware, pub/sub, DLQ (W7) | Mosquitto as hub, ingest adapter, `invalid_messages` |
| Data mapping (W4) | `ingest.py _map_phone()`: phone shape → canonical event |
| REST, status codes, errors (W5-6) | 201/202/400/401/403/404/409/429 and the single error JSON |
| Security, RBAC, audit (W11) | 401/403 captures, broker ACL, per-phone keys, audit trail |
| Hybrid cloud, observability (W12) | ngrok + Tailscale pattern; Node Monitor; admin health |

---

## 6. Likely panel questions

**"Isn't this just client-server?"**
The dashboards are client-server, but the core is event-driven: ten autonomous nodes on different machines
and networks, communicating only by messages, with independent failure. We detect failures by silence, survive
partial failure, replicate state to several dashboards, and handle duplicates and reordering. The Node Monitor
and the stop/start test show it live.

**"Why MQTT for bots but HTTPS/WebSocket for phones?"**
The ngrok HTTP tunnel can't carry raw MQTT, and we chose not to put phones on the VPN (background VPN services
die on Android, Wi-Fi/mobile switching causes reconnect gaps, and geolocation needs the HTTPS origin). The ingest
adapter turns both into one canonical event, so the rest of the system doesn't care.

**"Why a WebSocket for phone ingest instead of plain POST?"**
One WebSocket is one request through ngrok, however many fixes it carries; the free plan limits monthly requests.
Each frame is acknowledged before the next is sent, so order is preserved. POST remains the fallback.

**"What happens if two updates for the same node arrive at once?"**
All state is changed on a single event-loop thread, with no `await` between the "is it newer?" check and the update,
so they can't interleave. Database writes run in worker threads.

**"How do you prevent duplicates?"**
At-least-once delivery (MQTT QoS 1, retries, store-and-forward) means duplicates are expected. A recent-ID cache drops
them fast, and a UNIQUE constraint on `message_id` in MySQL is the final guard. Shown in the scenario test.

**"Phone clocks are wrong. Doesn't that break the timeout?"**
No. Liveness uses `receivedAt` on the server clock. Node time (`occurredAt`) is used only for ordering within one node,
together with the sequence number.

**"What if a phone is stolen?"**
Each phone has its own key, stored only as a hash. The admin revokes it from the private admin app and the phone is cut
off immediately, without affecting the other phone.

**"Why not microservices?"**
Week 9: one team, ten nodes, seven screens. Separate services would add deployment and network complexity with no benefit
at this scale. The code is already split into modules, so the natural split points (ingestion, tracking, history) are clear.

**"Why is the admin app a separate process instead of an IP filter?"**
Behind ngrok every public request arrives from localhost, so an IP filter inside the public app would think everyone is local.
A separate listener bound to the Tailscale IP means the routes simply don't exist on the tunneled port.

**"Is the VPN your security?"**
No, it's one layer. Inside the tailnet, nodes still need broker passwords and are limited by topic ACLs, users need tokens and roles,
and every input is validated (report 5.4, defense in depth).

**"What are the single points of failure?"**
The broker, the FastAPI process, the host's Tailscale connection, and the tunnel. We show the effect live: when the host's Tailscale
drops, bots go Offline but phones stay Online through ngrok. Production would use a clustered broker, several API instances, a
managed database, and a cloud gateway.

**"How did you test it?"**
21 automated tests, live scenario and load scripts against the real broker and database, an exposure test from outside the network,
and recorded manual tests. All are in the evidence pack.

---

## 7. Plan B (decide before the demo who calls it)

| Failure | Switch to |
|---|---|
| Venue internet down → ngrok fails | Host hotspot from a phone. If that fails too: open `http://127.0.0.1:8000` on the projector and show the recorded public-access clip |
| Tailscale won't connect on a bot laptop | LAN fallback (Install Part F), or run those bots on the host with `MQTT_HOST=127.0.0.1` |
| No GPS indoors | Phones by the window; or play the recorded GPS walk; keep the phones for the airplane-mode test (works without a fix because heartbeats continue) |
| Phone battery / data dies | `python scripts/phone_sim.py --node NODE-02 --key ...` on a laptop and say so plainly |
| Everything fails | Play the backup demo video and narrate it with the same script |

---

## 8. Suggested slide outline (10 slides)

1. Title, team, roles
2. Problem and objectives (6 specific objectives)
3. Logical architecture with the public edge / private core line
4. Physical architecture: which machine runs what, network path per node group
5. Event contract (canonical JSON) + the two ingest paths
6. *(live demo)*
7. Access model trade-off table (VPN-only / public-only / edge + core / LAN fallback)
8. Defense in depth table + RBAC matrix
9. Test results summary (counts from the evidence files)
10. Limitations, production path, conclusion
