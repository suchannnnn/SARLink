"""
phone_sim.py - pretend to be a phone node over HTTPS (for testing WITHOUT a phone).

Sends exactly what phone.html sends, to the public ingest endpoint:
    python scripts/phone_sim.py --url http://127.0.0.1:8000 --node NODE-01 --key <key>
    python scripts/phone_sim.py --url https://<your>.ngrok-free.app --node NODE-02 --key <key>

Use the real phones for the demo; use this during development and to rehearse.
"""
import argparse
import math
import random
import time

import httpx


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--node", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--operation", default="OP-001")
    ap.add_argument("--lat", type=float, default=7.8562)
    ap.add_argument("--lng", type=float, default=125.3244)
    ap.add_argument("--seconds", type=float, default=0, help="stop after N seconds (0 = forever)")
    ap.add_argument("--start-seq", type=int, default=int(time.time()) % 1_000_000)
    a = ap.parse_args()

    h = {"X-Node-Id": a.node, "X-Node-Key": a.key}
    seq, t0, angle, level = a.start_seq, time.time(), random.uniform(0, 6.28), 0.9
    with httpx.Client(base_url=a.url, headers=h, timeout=10) as c:
        print("whoami:", c.get("/api/v1/ingest/whoami").json())
        while not a.seconds or time.time() - t0 < a.seconds:
            angle += 0.03
            r = 0.0025 + 0.0005 * math.sin(angle * 3)
            seq += 1
            fix = {"operationId": a.operation, "seq": seq, "timestamp": int(time.time() * 1000),
                   "coords": {"latitude": a.lat + r * math.sin(angle), "longitude": a.lng + r * math.cos(angle),
                              "accuracy": random.choice([6, 8, 9, 12, 15, 65])},
                   "batteryLevel": round(level, 2), "status": "Tracking"}
            resp = c.post("/api/v1/ingest/location", json=fix)
            print(a.node, seq, resp.status_code, resp.json())
            if seq % 2 == 0:
                seq += 1
                c.post("/api/v1/ingest/heartbeat", json={"operationId": a.operation, "seq": seq,
                                                         "timestamp": int(time.time() * 1000), "batteryLevel": level})
            level = max(0.05, level - 0.0005)
            time.sleep(3)


if __name__ == "__main__":
    main()
