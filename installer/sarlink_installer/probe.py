"""probe.py - run INSIDE a SARLink virtual environment by the installer/launcher.

  probe.py mqtt --host H --port P --user U --env-file F --env-key K
      Log in to the broker. The password is read from the env file (never from
      the command line, so it cannot leak into process lists or logs).
  probe.py db --backend DIR
      Connect to the database configured in backend/.env and run SELECT 1.

Prints 'OK ...' (exit 0) or 'FAIL ...' (exit 1).
"""
import argparse
import os
import sys
import threading


def read_env(path, key):
    with open(path, encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if s.startswith(key + "="):
                return s.split("=", 1)[1].split(" #")[0].strip()
    return None


def mqtt(a):
    try:
        import paho.mqtt.client as m
    except ImportError:
        print("FAIL paho-mqtt is not installed in this virtual environment")
        return 1
    pw = read_env(a.env_file, a.env_key)
    if pw is None:
        print("FAIL %s not found in %s" % (a.env_key, a.env_file))
        return 1
    done = threading.Event()
    res = {}

    def on_connect(client, userdata, flags, reason_code, properties=None):
        res["rc"] = reason_code
        done.set()

    c = m.Client(m.CallbackAPIVersion.VERSION2, client_id="sarlink-probe-%d" % os.getpid())
    c.username_pw_set(a.user, pw)
    c.on_connect = on_connect
    try:
        c.connect(a.host, a.port, keepalive=10)
    except OSError as e:
        print("FAIL cannot reach %s:%s (%s)" % (a.host, a.port, e))
        return 1
    c.loop_start()
    done.wait(a.timeout)
    c.loop_stop()
    try:
        c.disconnect()
    except Exception:
        pass
    rc = res.get("rc")
    if rc is None:
        print("FAIL no answer from the broker at %s:%s within %ss" % (a.host, a.port, a.timeout))
        return 1
    if rc == 0:
        print("OK logged in to %s:%s as %s" % (a.host, a.port, a.user))
        return 0
    print("FAIL broker refused %s: %s" % (a.user, rc))
    return 1


def db(a):
    os.chdir(a.backend)
    sys.path.insert(0, a.backend)
    try:
        from sqlalchemy import create_engine, text
        from app.config import get_settings
        url = get_settings().database_url
        eng = create_engine(url, pool_pre_ping=True)
        with eng.connect() as c:
            c.execute(text("SELECT 1"))
        print("OK database answers (%s)" % url.split("://")[0])
        return 0
    except Exception as e:  # noqa: BLE001
        msg = str(e).splitlines()[0][:200]
        print("FAIL %s" % msg)
        return 1


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("mqtt")
    q.add_argument("--host", required=True)
    q.add_argument("--port", type=int, default=1883)
    q.add_argument("--user", required=True)
    q.add_argument("--env-file", required=True)
    q.add_argument("--env-key", required=True)
    q.add_argument("--timeout", type=float, default=8)
    d = sub.add_parser("db")
    d.add_argument("--backend", required=True)
    a = ap.parse_args()
    return mqtt(a) if a.cmd == "mqtt" else db(a)


if __name__ == "__main__":
    sys.exit(main())
