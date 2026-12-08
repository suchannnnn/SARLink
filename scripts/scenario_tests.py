"""
scenario_tests.py - run the report's section 6.5 integration tests against the
RUNNING system and save a timestamped evidence file in evidence/.

Run it on the HOST or a bot machine (it needs the broker):
    python scripts/scenario_tests.py --api http://127.0.0.1:8000 --mqtt-host 127.0.0.1 \
        --bot-password <BOT_PASSWORD> --user operator --password <operator password>

Tip: first type "stop NODE-10" in run_bots so the test node is quiet.

Tests: duplicate message, out-of-order message, invalid messages, spoofed topic,
broker auth (no/wrong credential, another node's topic), access control
(401/403/200), and login rate limiting (run last; it locks your IP for 60 s).
"""
import argparse
import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import paho.mqtt.client as mqtt

ROOT = Path(__file__).resolve().parent.parent
results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def mqtt_client(a, user, pw):
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"scenario-{uuid.uuid4().hex[:6]}")
    if user:
        c.username_pw_set(user, pw)
    rc = {}
    c.on_connect = lambda cl, ud, fl, reason, props=None: rc.setdefault("rc", reason)
    try:
        c.connect(a.mqtt_host, a.mqtt_port, 10)
    except OSError as e:
        return None, str(e)
    c.loop_start()
    for _ in range(50):
        if "rc" in rc:
            break
        time.sleep(0.1)
    return c, rc.get("rc")


def msg(node, seq, lat, when, op):
    return {"messageId": f"{node}-T{seq:08d}", "eventType": "ResponderLocationUpdated", "occurredAt": when.isoformat(),
            "nodeId": node, "operationId": op, "latitude": lat, "longitude": 125.3244, "accuracyM": 5,
            "battery": 77, "status": "Tracking", "sequence": seq}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--mqtt-host", default="127.0.0.1")
    ap.add_argument("--mqtt-port", type=int, default=1883)
    ap.add_argument("--bot-password", required=True)
    ap.add_argument("--node", default="NODE-10")
    ap.add_argument("--other-node", default="NODE-09")
    ap.add_argument("--operation", default="OP-001")
    ap.add_argument("--user", default="operator")
    ap.add_argument("--password", required=True)
    ap.add_argument("--skip-rate-limit", action="store_true")
    a = ap.parse_args()

    api = httpx.Client(base_url=a.api, timeout=10)
    tok = api.post("/api/v1/auth/login", json={"username": a.user, "password": a.password}).json()["accessToken"]
    H = {"Authorization": f"Bearer {tok}"}
    rid = next(r["id"] for r in api.get("/api/v1/responders", headers=H).json()["items"] if r["nodeId"] == a.node)

    def track_ids():
        return {f["messageId"]: f for f in api.get(f"/api/v1/responders/{rid}/track?limit=200", headers=H).json()["items"]}

    def stats():
        return api.get("/api/v1/nodes", headers=H).json()["stats"]

    bot, rc = mqtt_client(a, a.node, a.bot_password)
    if bot is None or rc != 0:
        raise SystemExit(f"cannot connect to the broker as {a.node}: {rc}")
    topic = f"sarlink/{a.operation}/nodes/{a.node}/location"
    base = int(time.time())
    now = datetime.now(timezone.utc)

    # 1. Duplicate ------------------------------------------------------------
    m = msg(a.node, base, 7.8601, now, a.operation)
    for _ in range(2):
        bot.publish(topic, json.dumps(m), qos=1).wait_for_publish()
    time.sleep(1.5)
    n = sum(1 for k in track_ids() if k == m["messageId"])
    record("Duplicate message (same messageId twice)", n == 1, f"{m['messageId']} stored {n} time(s)")

    # 2. Out of order ------------------------------------------------------------
    newer = msg(a.node, base + 10, 7.8655, now + timedelta(seconds=2), a.operation)
    older = msg(a.node, base + 5, 7.8500, now - timedelta(seconds=30), a.operation)
    bot.publish(topic, json.dumps(newer), qos=1).wait_for_publish()
    time.sleep(0.5)
    bot.publish(topic, json.dumps(older), qos=1).wait_for_publish()
    time.sleep(1.5)
    ids = track_ids()
    kept = older["messageId"] in ids and newer["messageId"] in ids
    not_applied = ids.get(older["messageId"], {}).get("appliedToState") is False
    record("Out-of-order message", kept and not_applied,
           f"history keeps both: {kept}; older one appliedToState=false: {not_applied}")

    # 3. Invalid messages -> dead-letter --------------------------------------------
    before = stats()["invalid"]
    bad1 = msg(a.node, base + 20, 999, now, a.operation)                 # latitude out of range
    bad2 = msg(a.node, base + 21, 7.86, now, a.operation); del bad2["battery"]   # missing field
    for b in (bad1, bad2):
        bot.publish(topic, json.dumps(b), qos=1).wait_for_publish()
    bot.publish(topic, b"{this is not json", qos=1).wait_for_publish()
    time.sleep(1.5)
    after = stats()["invalid"]
    record("Invalid messages rejected and logged", after - before == 3, f"dead-letter count {before} -> {after}")

    # 4. Spoof: payload claims another node ---------------------------------------
    before = stats()["invalid"]
    spoof = msg(a.other_node, base + 30, 7.86, now, a.operation)
    bot.publish(topic, json.dumps(spoof), qos=1).wait_for_publish()
    time.sleep(1.5)
    record("Payload nodeId must match topic", stats()["invalid"] - before == 1, "spoofed nodeId rejected")

    # 5. Broker ACL: publish on ANOTHER node's topic -------------------------------
    other_topic = f"sarlink/{a.operation}/nodes/{a.other_node}/location"
    probe = msg(a.other_node, base + 40, 7.87, now, a.operation)
    bot.publish(other_topic, json.dumps(probe), qos=1).wait_for_publish()
    time.sleep(1.5)
    other_rid = next(r["id"] for r in api.get("/api/v1/responders", headers=H).json()["items"] if r["nodeId"] == a.other_node)
    got = any(f["messageId"] == probe["messageId"] for f in
              api.get(f"/api/v1/responders/{other_rid}/track?limit=200", headers=H).json()["items"])
    record("Broker ACL: node cannot write another node's topic", not got,
           f"message on {a.other_node}'s topic {'ARRIVED (ACL broken!)' if got else 'was dropped by the broker'}")
    bot.loop_stop(); bot.disconnect()

    # 6. Broker auth: no credential / wrong credential -------------------------------
    c, rc = mqtt_client(a, None, None)
    record("Broker refuses anonymous client", rc not in (0, None) or c is None, f"reason code: {rc}")
    c, rc = mqtt_client(a, a.node, "wrong-password")
    record("Broker refuses wrong password", rc not in (0, None) or c is None, f"reason code: {rc}")

    # 7. Access control 401 / 403 / 200 ------------------------------------------
    r401 = api.get("/api/v1/nodes").status_code
    r200 = api.get("/api/v1/nodes", headers=H).status_code
    r403 = api.patch(f"/api/v1/operations/{a.operation}", json={"name": "renamed by test"}, headers=H).status_code
    record("No token -> 401", r401 == 401, f"GET /api/v1/nodes without token: {r401}")
    record("Valid role -> 200", r200 == 200, f"GET /api/v1/nodes as {a.user}: {r200}")
    record("Wrong role/owner -> 403", r403 == 403,
           f"{a.user} PATCH {a.operation} (created by admin): {r403} (expect 403 when run as an Operator)")

    # 8. Rate limiting ---------------------------------------------------------
    if not a.skip_rate_limit:
        codes = [api.post("/api/v1/auth/login", json={"username": "nobody", "password": "x"}).status_code for _ in range(12)]
        record("Login rate limit", 429 in codes, f"status codes: {codes}")

    write_evidence("scenario-tests", a)


def write_evidence(name: str, a) -> None:
    out = ROOT / "evidence"
    out.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = out / f"{name}-{stamp}.md"
    lines = [f"# SARLink {name} - {datetime.now():%Y-%m-%d %H:%M:%S}", "", f"API: `{a.api}`", "",
             "| Result | Test | Detail |", "|---|---|---|"]
    lines += [f"| {'PASS' if ok else '**FAIL**'} | {n} | {d} |" for n, ok, d in results]
    passed = sum(ok for _, ok, _ in results)
    lines += ["", f"**{passed}/{len(results)} passed**"]
    path.write_text("\n".join(lines))
    print(f"\n{passed}/{len(results)} passed - evidence saved to {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
