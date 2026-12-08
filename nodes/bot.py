"""
bot.py - ONE simulated responder node (an independent OS process).

    python bot.py --node NODE-03                    (settings from nodes/bots.env)
    python bot.py --node NODE-05 --drop-at 60 --drop-for 45   (scripted outage)
    python bot.py --node NODE-06 --fail-at 90                  (crash after 90 s)

What it does (report section 3.4 "bot realism rules"):
  * walks its route at a varying walking speed, with 5-10 m GPS-like jitter
  * drains its battery slowly; status becomes "Returning" when low
  * publishes ResponderLocationUpdated every LOCATION_INTERVAL_S and
    NodeHeartbeatReceived every HEARTBEAT_INTERVAL_S over MQTT (QoS 1)
  * random short radio dropouts + optional scripted long outage
  * store-and-forward: while offline it buffers, then replays in order
  * auto-reconnects to the broker with backoff (paho handles the retries)

It shares NO memory with the server or other bots: the only link is MQTT.
"""
import argparse
import json
import math
import os
import random
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import paho.mqtt.client as mqtt

from routes import haversine_m, meters_to_deg, route_for
from store_forward import Outbox, SequenceStore


def load_env(path: Path) -> None:
    """Tiny .env reader (KEY=VALUE lines) so bots only need paho-mqtt."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.split(" #")[0].strip())


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="milliseconds")


class Bot:
    def __init__(self, a: argparse.Namespace) -> None:
        self.a = a
        self.node, self.op = a.node, a.operation
        self.rng = random.Random(a.seed if a.seed is not None else hash(a.node))
        self.route = route_for(self.node)
        self.leg, self.pos = 0, self.route[0]
        self.speed = self.rng.uniform(1.2, 1.8) * a.speed       # m/s, scaled for a visible demo
        n = int(self.node.split("-")[1])
        self.battery = 100.0 - (n * 7) % 35
        self.seq = SequenceStore(self.node)
        self.outbox = Outbox()
        self.connected = False
        self.radio_off_until = 0.0
        self.t0 = time.monotonic()
        self.scripted_drop_done = False
        self.base = f"sarlink/{self.op}/nodes/{self.node}"

        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"sarlink-{self.node}",
                                  clean_session=False)
        self.client.username_pw_set(self.node, a.password)       # username = node ID (broker ACL uses it)
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client.on_connect = self.on_connect
        self.client.on_disconnect = self.on_disconnect

    # ---------------------------------------------------------------- MQTT
    def on_connect(self, client, userdata, flags, reason_code, properties=None):
        if reason_code == 0:
            self.connected = True
            self.log(f"connected to broker {self.a.host}:{self.a.port}")
            self.flush()
        else:
            self.log(f"broker refused connection: {reason_code}")

    def on_disconnect(self, client, userdata, flags, reason_code, properties=None):
        self.connected = False
        self.log(f"disconnected from broker ({reason_code}); buffering")

    def online(self) -> bool:
        return self.connected and time.monotonic() >= self.radio_off_until

    def send(self, kind: str, msg: dict) -> None:
        topic = f"{self.base}/{kind}"
        if self.online():
            self.client.publish(topic, json.dumps(msg), qos=1)
        else:
            self.outbox.put(topic, msg)

    def flush(self) -> None:
        if len(self.outbox) and self.online():
            n = len(self.outbox)
            for topic, msg in self.outbox.drain():
                self.client.publish(topic, json.dumps(msg), qos=1)
            self.log(f"store-and-forward: replayed {n} buffered messages in order")

    # ------------------------------------------------------------ messages
    def envelope(self, event_type: str) -> dict:
        s = self.seq.next()
        return {"messageId": f"{self.node}-{s:06d}", "eventType": event_type, "occurredAt": now_iso(),
                "nodeId": self.node, "operationId": self.op, "battery": int(self.battery),
                "status": "Returning" if self.battery < 20 else "Tracking", "sequence": s,
                "schemaVersion": "1.0", "brokerHost": self.a.host}

    def location(self) -> dict:
        m = self.envelope("ResponderLocationUpdated")
        jitter, ang = self.rng.uniform(5, 10), self.rng.uniform(0, 2 * math.pi)   # 5-10 m GPS noise
        dn, de = meters_to_deg(self.pos[0], jitter * math.cos(ang), jitter * math.sin(ang))
        m.update(latitude=round(self.pos[0] + dn, 7), longitude=round(self.pos[1] + de, 7),
                 accuracyM=round(self.rng.uniform(4, 12), 1))
        return m

    # ------------------------------------------------------------ movement
    def walk(self, dt: float) -> None:
        if self.rng.random() < 0.05:                       # vary speed now and then
            self.speed = self.rng.uniform(0.6, 2.0) * self.a.speed
        remaining = self.speed * dt
        while remaining > 0:
            target = self.route[(self.leg + 1) % len(self.route)]
            d = haversine_m(self.pos, target)
            if d <= remaining:
                self.pos, remaining = target, remaining - d
                self.leg = (self.leg + 1) % len(self.route)
            else:
                f = remaining / d
                self.pos = (self.pos[0] + (target[0] - self.pos[0]) * f, self.pos[1] + (target[1] - self.pos[1]) * f)
                remaining = 0
        self.battery = max(1.0, self.battery - self.a.drain * dt)

    # ------------------------------------------------------------ failures
    def maybe_drop(self, elapsed: float) -> None:
        now = time.monotonic()
        if self.a.drop_at and not self.scripted_drop_done and elapsed >= self.a.drop_at:
            self.scripted_drop_done = True
            self.radio_off_until = now + self.a.drop_for
            self.log(f"SCRIPTED OUTAGE: radio off for {self.a.drop_for:.0f}s")
        elif now >= self.radio_off_until and self.rng.random() < self.a.dropout_rate / 60 * self.a.tick:
            secs = self.rng.uniform(3, 10)                   # short blip, below the stale threshold
            self.radio_off_until = now + secs
            self.log(f"random dropout for {secs:.0f}s")
        if self.a.fail_at and elapsed >= self.a.fail_at:
            self.log("SCRIPTED FAILURE: node process exits now")
            os._exit(3)

    # ---------------------------------------------------------------- loop
    def log(self, text: str) -> None:
        print(f"[{datetime.now():%H:%M:%S}] {self.node}: {text}", flush=True)

    def run(self) -> None:
        self.log(f"route has {len(self.route)} waypoints; speed {self.speed:.1f} m/s; seq starts at {self.seq.value}")
        self.client.connect_async(self.a.host, self.a.port, keepalive=15)
        self.client.loop_start()
        next_loc = next_hb = time.monotonic()
        was_online = False
        while True:
            t = time.monotonic()
            self.walk(self.a.tick)
            self.maybe_drop(t - self.t0)
            if t >= next_loc:
                self.send("location", self.location())
                next_loc = t + self.a.interval * self.rng.uniform(0.9, 1.1)
            if t >= next_hb:
                self.send("heartbeat", self.envelope("NodeHeartbeatReceived"))
                next_hb = t + self.a.heartbeat
            on = self.online()
            if on and not was_online:
                self.flush()
            was_online = on
            time.sleep(self.a.tick)


def parse_args() -> argparse.Namespace:
    load_env(Path(__file__).with_name("bots.env"))
    e = os.environ.get
    ap = argparse.ArgumentParser(description="SARLink simulated responder node")
    ap.add_argument("--node", default=e("NODE_ID", "NODE-03"))
    ap.add_argument("--operation", default=e("OPERATION_ID", "OP-001"))
    ap.add_argument("--host", default=e("MQTT_HOST", "127.0.0.1"), help="broker: Tailscale MagicDNS name/IP, or LAN IP")
    ap.add_argument("--port", type=int, default=int(e("MQTT_PORT", "1883")))
    ap.add_argument("--password", default=None, help="defaults to NODE_xx_PASSWORD or BOT_PASSWORD in bots.env")
    ap.add_argument("--interval", type=float, default=float(e("LOCATION_INTERVAL_S", "2")))
    ap.add_argument("--heartbeat", type=float, default=float(e("HEARTBEAT_INTERVAL_S", "5")))
    ap.add_argument("--speed", type=float, default=float(e("SPEED_SCALE", "3")), help="multiplier for a visible demo")
    ap.add_argument("--drain", type=float, default=float(e("BATTERY_DRAIN_PER_S", "0.01")))
    ap.add_argument("--dropout-rate", type=float, default=float(e("DROPOUTS_PER_MIN", "0.3")))
    ap.add_argument("--drop-at", type=float, default=0, help="seconds after start: begin a scripted outage")
    ap.add_argument("--drop-for", type=float, default=45, help="length of the scripted outage")
    ap.add_argument("--fail-at", type=float, default=0, help="seconds after start: the process crashes")
    ap.add_argument("--tick", type=float, default=0.5)
    ap.add_argument("--seed", type=int, default=None)
    a = ap.parse_args()
    if a.password is None:
        a.password = e(f"{a.node.replace('-', '_')}_PASSWORD", e("BOT_PASSWORD", ""))
    return a


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        Bot(parse_args()).run()
    except KeyboardInterrupt:
        pass
