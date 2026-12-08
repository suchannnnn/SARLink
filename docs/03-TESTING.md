# 03 · Testing and evidence

Testing has three layers. Run them in this order; each layer assumes the one before it passed.

| Layer | Tool | Needs | Proves |
|---|---|---|---|
| 1. Automated unit/integration | `pytest` | Only Python | The rules in the code (duplicates, ordering, RBAC, isolation, failure detection) |
| 2. Live scripted scenarios | `scripts/scenario_tests.py`, `load_test.py`, `exposure_test.py` | The running deployment | The same rules hold on the real broker, MySQL and network |
| 3. Manual demo tests | You, a stopwatch, screen recording | Full deployment, phones outdoors | What the panel will see |

Every script writes a timestamped Markdown file into `evidence/`. Screenshots and recordings go
there too (see the naming rule at the end). `evidence/EXAMPLE-*.md` are sample outputs from a
single-machine development run.

---

## Layer 1 · Automated tests (any laptop, 30 seconds)

```bash
cd backend
source .venv/bin/activate              # Windows: .venv\Scripts\activate
python -m pytest -v
```
Expected: **21 passed**. Uses a temporary SQLite database with MQTT off, so it never touches real data.

| Test file | What it covers |
|---|---|
| `test_ingest_and_tracking.py` | Valid bot message → state + history + "Tailscale" path label · duplicate stored once · out-of-order kept in history but does not move the marker · restarted node accepted · invalid JSON / out-of-range / missing field → dead-letter · node cannot publish as another node · non-Live operation and unknown node rejected · server-owned fields overwritten · phone payload mapped to the canonical event (battery 0.74 → 74, low-accuracy flag, full DOUBLE precision) · Stale → Offline → Reconnected while another node stays Online · heartbeats count as alive |
| `test_api_and_security.py` | 401/403/200 + audit row on denial · one error format · login rate limit (429) · **admin routes return 404 on the public app** and Swagger is off there · operation lifecycle and 409 conflicts · Operator cannot edit an Admin's operation · phone credential, revoke, re-issue · history pagination and CSV · WebSocket rejects bad token and sends snapshot · phone WebSocket ingest: auth, acks, duplicate, validation |

Run this before every commit and before every rehearsal.

---

## Layer 2 · Live scripted scenarios (on the running system)

Activate the backend venv (it has `httpx`) and install the MQTT client once:
`pip install paho-mqtt`. Run from the `sarlink` folder.

### 2a. Integration rules on the real broker and MySQL

```bash
python scripts/scenario_tests.py --bot-password '<broker bot pw>' \
       --user operator --password '<operator pw>' --node NODE-10 --other-node NODE-09
```
In `run_bots`, type `stop NODE-10` first so the test node is quiet.

| # | Test (report 6.5) | Expected |
|---|---|---|
| 1 | Duplicate message | Same `messageId` published twice → **1** history row |
| 2 | Out-of-order message | Older fix after a newer one → both in history; older has `appliedToState=false` |
| 3 | Invalid message | Bad latitude, missing field, broken JSON → dead-letter count +3 |
| 4 | Spoofed node | Payload `nodeId` differs from topic → rejected |
| 5 | Broker ACL | `NODE-10` publishing on `NODE-09`'s topic → dropped by Mosquitto |
| 6-7 | Broker auth inside the VPN | No credential / wrong password → "Not authorized" |
| 8-10 | Access control | No token 401 · Operator 200 · Operator editing Admin's operation 403 |
| 11 | Rate limiting | 10 bad logins, then 429 (your IP is locked out for 60 s afterwards) |

Run it **again from a bot laptop over Tailscale** with `--mqtt-host sarlink-host --api https://<ngrok domain>`
for the "Broker auth inside the VPN" evidence.

### 2b. Concurrency

```bash
python scripts/load_test.py --bot-password '<broker bot pw>' --password '<operator pw>' --count 200 --rate 20
```
8 clients publish 1,600 messages at once. Expected: every node stores **exactly** what it sent, and the
duplicate and invalid counters do not change. Reference result from development: 1,200 messages in 8 s, 11/11 passed.

### 2c. Exposure test (the private core really is private)

From a laptop **outside** the team network (tethered to a phone on mobile data) with **Tailscale off**:
```bash
python scripts/exposure_test.py --public https://<name>.ngrok-free.app \
       --host-ip <host Tailscale IP> --host-ip <host LAN IP>
```
Expected: dashboard 200 over https · `/admin/v1/health` through the tunnel **404** · `/api/v1/nodes` without
token **401** · `/docs` **404** · every TCP probe to 1883, 3306, 8001, 8000 **closed/filtered**.

Then from a **tailnet** laptop (Tailscale on):
```bash
python scripts/exposure_test.py --public https://<name>.ngrok-free.app \
       --admin http://sarlink-host:8001 --admin-user admin --admin-password '<admin pw>'
```
Expected: admin health **200**, exactly **1 tunnel → :8000**.

---

## Layer 3 · Manual test plan (record each one)

Use the Node Monitor as your witness for almost everything. Record the screen (phone screen recorder,
OBS, or the Windows Game Bar) and note the clock time of each action.

### Core distributed-systems tests

| ID | Test | Steps | Expected | Evidence |
|---|---|---|---|---|
| M1 | Independent nodes | Bots on laptop A and B, phones on mobile data | 10 nodes Online, paths Tailscale ×8, Public tunnel ×2 | Node Monitor screenshot |
| M2 | Multi-client sync | Open the dashboard on 3 devices (one on mobile data) side by side | Same markers within ~1 s; "3 dashboards" in the header | Side-by-side recording |
| M3 | Offline detection | `stop NODE-05` in run_bots, start a stopwatch | Stale at ~15 s, **Offline at ~30 s**, toast; other nodes keep moving | Recording + History row `NodeWentOffline` |
| M4 | Recovery | `start NODE-05` | Online again; History shows `NodeReconnected` with downtime | History screenshot |
| M5 | Store-and-forward | On a bot laptop: `python bot.py --node NODE-06 --drop-at 10 --drop-for 45` (stop NODE-06 in run_bots first) | Offline, then Reconnected; bot log says "replayed N buffered messages in order"; Details screen rows tagged **buffered** | Bot log + Details screenshot |
| M6 | Server restart | Ctrl+C the public app, start it again | Dashboards show "reconnecting", then resync from the snapshot; markers return | Recording |
| M7 | Public access | Phone on mobile data opens the ngrok URL | Login over **https** (padlock); live data | Phone screenshot showing the URL |

### Real GPS node tests

| ID | Test | Steps | Expected | Evidence |
|---|---|---|---|---|
| G1 | Real GPS walk | Two members walk ~300 m outdoors with the phones | Circles follow the real route; History playback matches | Recording + playback screenshot |
| G2 | Phone on mobile data | Wi-Fi off on the phones | Still Online; latency visible in Node Monitor (higher than bots) | Screenshot |
| G3 | Phone offline and recovery | Airplane mode for **45 s**, then off | Offline after 30 s → Reconnected; phone page shows BUFFERING, then queue drains; rows tagged buffered | Phone + dashboard recording |
| G4 | Network switch | Phone moves Wi-Fi → mobile data | Brief gap, reconnect, **no duplicate rows** | History rows |
| G5 | Scale and mixed failure | All 10 running; `stop NODE-07`, `stop NODE-08`, airplane mode on one phone | 3 Offline, 7 Online, the 7 unaffected | Node Monitor screenshot |
| G6 | Real vs simulated display | Look at Responder List and the map | Real GPS / Simulated badges; bots show 5-10 m jitter; phones show GPS accuracy | Screenshot |
| G7 | Poor GPS indoors | Walk indoors | Accuracy > 50 m shows the **low** tag; position kept, not dropped | Screenshot |

### Access-model (VPN) tests

| ID | Test | Steps | Expected | Evidence |
|---|---|---|---|---|
| V1 | Bots over Tailscale | Bots on laptop A with `MQTT_HOST=sarlink-host` | Path column **Tailscale**; latency recorded | Node Monitor |
| V2 | Private core not public | Exposure test 2c from outside | All closed / 404 / 401 | `evidence/exposure-test-*.md` |
| V3 | Single tunnel | ngrok inspector http://127.0.0.1:4040 or admin health | One tunnel, to 8000 | Screenshot |
| V4 | Non-member device | A laptop not in the tailnet runs the socket test from Install D6 | Connection fails | Terminal screenshot |
| V5 | VPN drop and recovery | Disconnect Tailscale on laptop A for ~45 s | Its 4 bots go Offline **together** (correlated failure), buffer, then Reconnect; phones and laptop B unaffected | Recording + History |
| V6 | Timeout margin | Install step D7 | Normal reconnect is well under 30 s, so no false Offline | Measurement note |
| V7 | LAN fallback | Install Part F | Path column **LAN**; same behaviour | Recording |
| V8 | Credential revoke | Admin Swagger: revoke NODE-02 while it tracks | Phone shows "credential was revoked"; node goes Offline; audit row | Phone screenshot + `GET /admin/v1/audit` |

### Useful SQL for evidence (via the SSH tunnel in Install D8)

```sql
-- Duplicates: should return no rows
SELECT message_id, COUNT(*) FROM location_events GROUP BY message_id HAVING COUNT(*) > 1;
-- Out-of-order rows kept in history but not applied
SELECT node_id, sequence, occurred_at FROM location_events WHERE applied_to_state = 0;
-- Connectivity log
SELECT at, node_id, event_type, downtime_s, detail FROM connectivity_events ORDER BY at DESC LIMIT 20;
-- Dead-letter log
SELECT received_at, ingest_path, node_hint, reason FROM invalid_messages ORDER BY id DESC LIMIT 20;
-- Clock difference phone vs server (real GPS nodes)
SELECT node_id, AVG(TIMESTAMPDIFF(MICROSECOND, occurred_at, received_at))/1000 AS avg_ms
FROM location_events WHERE buffered = 0 GROUP BY node_id;
```

---

## Evidence pack

Name files `<ID>_<short-name>_<YYYYMMDD-HHMM>.<ext>` inside `evidence/`, e.g. `M3_offline-detection_20261120-1430.mp4`.

**Checklist before submission** (report 6.7 "Definition of done"):

- [ ] `pytest` 21 passed (screenshot of the terminal)
- [ ] `scenario-tests-*.md` all PASS (once on the host, once from a bot laptop over Tailscale)
- [ ] `load-test-*.md` all PASS
- [ ] `exposure-test-*.md` from outside (all closed) and from the tailnet (admin 200, 1 tunnel)
- [ ] M1-M7, G1-G7, V1-V8 recorded
- [ ] Backup recording of a full demo run (in case the venue network fails)
- [ ] Test data deleted after the final demo (Install Part G)
