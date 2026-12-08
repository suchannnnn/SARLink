"""
load_test.py - concurrency evidence (report 6.5 "Concurrency").

8 MQTT clients (one per bot identity) publish at the same time, as fast as the
chosen rate allows. Afterwards every node must have EXACTLY the number of rows
it sent (none lost, none doubled) and the duplicate/invalid counters must not move.

    python scripts/load_test.py --bot-password <BOT_PASSWORD> --password <operator pw> \
        --count 200 --rate 20          # 8 nodes x 200 msgs at 20 msg/s each = 160 msg/s total

Run it with the regular bots stopped (type "quit" in run_bots) so the numbers are clean.
"""
import argparse
import json
import threading
import time
import uuid
from datetime import datetime, timezone

import httpx
import paho.mqtt.client as mqtt

from scenario_tests import record, results, write_evidence  # same evidence format


def publisher(a, node: str, run: str, done: list) -> None:
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"load-{node}-{run}")
    c.username_pw_set(node, a.bot_password)
    c.connect(a.mqtt_host, a.mqtt_port, 30)
    c.loop_start()
    base = int(time.time() * 1000) % 10**9
    for i in range(a.count):
        m = {"messageId": f"{node}-L{run}-{i:05d}", "eventType": "ResponderLocationUpdated",
             "occurredAt": datetime.now(timezone.utc).isoformat(), "nodeId": node, "operationId": a.operation,
             "latitude": 7.8562 + i * 1e-5, "longitude": 125.3244, "accuracyM": 5, "battery": 90,
             "status": "Tracking", "sequence": base + i}
        c.publish(f"sarlink/{a.operation}/nodes/{node}/location", json.dumps(m), qos=1)
        time.sleep(1 / a.rate)
    time.sleep(1)
    c.loop_stop()
    c.disconnect()
    done.append(node)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--mqtt-host", default="127.0.0.1")
    ap.add_argument("--mqtt-port", type=int, default=1883)
    ap.add_argument("--bot-password", required=True)
    ap.add_argument("--user", default="operator")
    ap.add_argument("--password", required=True)
    ap.add_argument("--operation", default="OP-001")
    ap.add_argument("--count", type=int, default=200, help="messages per node")
    ap.add_argument("--rate", type=float, default=20, help="messages per second per node")
    a = ap.parse_args()
    a.api = a.api.rstrip("/")

    api = httpx.Client(base_url=a.api, timeout=20)
    H = {"Authorization": "Bearer " + api.post("/api/v1/auth/login", json={"username": a.user, "password": a.password}).json()["accessToken"]}
    nodes = [f"NODE-{i:02d}" for i in range(3, 11)]
    before = api.get("/api/v1/nodes", headers=H).json()["stats"]
    run = uuid.uuid4().hex[:5]

    t0 = time.time()
    done: list = []
    threads = [threading.Thread(target=publisher, args=(a, n, run, done)) for n in nodes]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.time() - t0
    time.sleep(3)                                     # let the server drain its queue

    after = api.get("/api/v1/nodes", headers=H).json()["stats"]
    responders = {r["nodeId"]: r["id"] for r in api.get("/api/v1/responders", headers=H).json()["items"]}
    total_ok = True
    for n in nodes:
        got, page = 0, 1
        while True:
            d = api.get(f"/api/v1/responders/{responders[n]}/track?limit=500&page={page}&operationId={a.operation}", headers=H).json()
            got += sum(1 for f in d["items"] if f["messageId"].startswith(f"{n}-L{run}-"))
            if page * 500 >= d["total"] or page >= 10:
                break
            page += 1
        ok = got == a.count
        total_ok &= ok
        record(f"{n}: rows stored = rows sent", ok, f"sent {a.count}, stored {got}")
    sent = a.count * len(nodes)
    record("No duplicates created under load", after["duplicates"] == before["duplicates"],
           f"duplicates {before['duplicates']} -> {after['duplicates']}")
    record("No invalid messages under load", after["invalid"] == before["invalid"],
           f"invalid {before['invalid']} -> {after['invalid']}")
    record("Throughput", total_ok, f"{sent} messages from {len(nodes)} concurrent nodes in {elapsed:.1f}s "
                                   f"(~{sent / elapsed:.0f} msg/s)")
    write_evidence("load-test", a)


if __name__ == "__main__":
    main()
