"""Start/stop SARLink's processes in the background (shared by Setup and the launcher).

  public   uvicorn app.public:app --host 127.0.0.1 --port 8000      (the ONLY tunneled port)
  admin    uvicorn app.admin:app  --host <Tailscale IP or 127.0.0.1> --port 8001
  ngrok    ngrok http 8000
  bot-*    nodes/bot.py --node NODE-xx   (temporary test bots)

Each process writes installer/run/<name>.json (pid + a marker) and its output to
installer/logs/<name>.log. Before stopping, the pid is checked against the marker,
so an unrelated program that reused the pid is never killed.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import signal
import subprocess
import sys
import time

from . import project, system

PUBLIC_PORT = 8000   # never change: this is the only port that may be tunneled
ADMIN_PORT = 8001
# The MQTT client (aiomqtt/paho) needs loop.add_reader(), which Windows' default Proactor event
# loop does not have; uvicorn picks Proactor on Windows. SelectorEventLoop works on every OS
# (it is already the default on Linux and macOS), so the public app always starts with it.
LOOP_FLAG = ["--loop", "asyncio:SelectorEventLoop"]


def _rec_path(ctx, name):
    return os.path.join(ctx.paths.run, name + ".json")


def _read(ctx, name):
    try:
        with open(_rec_path(ctx, name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _cmdline(pid: int) -> str:
    try:
        if sys.platform.startswith("linux"):
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                return f.read().replace(b"\0", b" ").decode("utf-8", "replace")
        if os.name == "nt":
            out = subprocess.run(["powershell", "-NoProfile", "-Command",
                                  "(Get-CimInstance Win32_Process -Filter 'ProcessId=%d').CommandLine" % pid],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20,
                                 creationflags=0x08000000).stdout
            return out.decode("utf-8", "replace")
        out = subprocess.run(["ps", "-p", str(pid), "-o", "command="], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=10).stdout
        return out.decode("utf-8", "replace")
    except Exception:
        return ""


def running(ctx, name):
    """pid if our process `name` is alive, else None (and clean up a stale record)."""
    rec = _read(ctx, name)
    if not rec:
        return None
    pid = rec.get("pid")
    if pid and rec.get("marker", "") in _cmdline(pid):
        return pid
    try:
        os.remove(_rec_path(ctx, name))
    except OSError:
        pass
    return None


def start(ctx, name: str, cmd, cwd: str, marker: str, env=None):
    ui = ctx.ui
    pid = running(ctx, name)
    if pid:
        ui.ok("%s is already running (pid %s)" % (name, pid))
        return pid
    if ui.dry_run:
        ui.dry("start %s: %s" % (name, " ".join(map(str, cmd))))
        return -1
    os.makedirs(ctx.paths.run, exist_ok=True)
    os.makedirs(ctx.paths.logs, exist_ok=True)
    log_path = os.path.join(ctx.paths.logs, name + ".log")
    logf = open(log_path, "a", encoding="utf-8")
    logf.write("\n===== %s start %s\n" % (name, _dt.datetime.now().isoformat(timespec="seconds")))
    logf.flush()
    kw = {}
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000  # detached, new group, no window
    else:
        kw["start_new_session"] = True
    p = subprocess.Popen([str(c) for c in cmd], cwd=cwd, env=env, stdout=logf, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, **kw)
    with open(_rec_path(ctx, name), "w", encoding="utf-8") as f:
        json.dump({"pid": p.pid, "marker": marker, "started": time.time(), "log": log_path}, f)
    ui.log("started %s pid %s (log %s)" % (name, p.pid, log_path))
    return p.pid


def stop(ctx, name: str, quiet: bool = False) -> bool:
    ui = ctx.ui
    pid = running(ctx, name)
    if not pid:
        if not quiet:
            ui.info("%s is not running" % name)
        return True
    if ui.dry_run:
        ui.dry("stop %s (pid %s)" % (name, pid))
        return True
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, creationflags=0x08000000)
        else:
            try:
                os.killpg(os.getpgid(pid), signal.SIGTERM)
            except ProcessLookupError:
                pass
            for _ in range(40):
                if not running(ctx, name):
                    break
                time.sleep(0.25)
            if running(ctx, name):
                os.killpg(os.getpgid(pid), signal.SIGKILL)
    except OSError as e:
        ui.warn("Could not stop %s (pid %s): %s" % (name, pid, e))
        return False
    try:
        os.remove(_rec_path(ctx, name))
    except OSError:
        pass
    ui.ok("Stopped %s" % name)
    return True


def tail(ctx, name: str, n: int = 15) -> str:
    rec = _read(ctx, name) or {}
    path = rec.get("log") or os.path.join(ctx.paths.logs, name + ".log")
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-n:])
    except OSError:
        return ""


def wait_http(url: str, timeout: float = 40, expect=200) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        code, _ = system.http_get(url, timeout=3)
        if code == expect:
            return True
        time.sleep(1)
    return False


# ------------------------------------------------------------------ the SARLink processes
def dev_env(ctx) -> dict:
    """Dev/smoke role: SQLite + no broker, set through environment variables only
    (backend/.env is not touched; environment variables override it). The JWT secret
    is new on every start (sign in again after a restart) and is never written to disk."""
    import secrets as _s
    env = dict(os.environ)
    env.update(DATABASE_URL="sqlite:///./sarlink-dev.db", MQTT_ENABLED="false", JWT_SECRET=_s.token_urlsafe(48))
    ctx.ui.add_secret(env["JWT_SECRET"])
    return env


def start_public(ctx, env=None) -> bool:
    ui = ctx.ui
    if not running(ctx, "public") and system.port_open("127.0.0.1", PUBLIC_PORT):
        ui.fail("Port %d is already used by another program, so the SARLink public app cannot start." % PUBLIC_PORT)
        ui.fix("Close the other program (or an old SARLink window) and run again. Find it with: "
               + ("netstat -ano | findstr :8000" if os.name == "nt" else "lsof -nP -iTCP:8000 -sTCP:LISTEN"))
        return False
    py = project.venv_python(ctx.paths.backend)
    start(ctx, "public", [py, "-m", "uvicorn", "app.public:app", "--host", "127.0.0.1", "--port", str(PUBLIC_PORT)]
          + LOOP_FLAG,
          ctx.paths.backend, "app.public:app", env=env)
    if ui.dry_run:
        return True
    if wait_http("http://127.0.0.1:%d/healthz" % PUBLIC_PORT, timeout=60):
        ui.ok("Public app running on http://127.0.0.1:%d" % PUBLIC_PORT)
        return True
    ui.fail("The public app did not start. Last lines of its log:")
    ui.info(tail(ctx, "public"))
    ui.fix("Full log: %s" % os.path.join(ctx.paths.logs, "public.log"))
    return False


def start_admin(ctx, host: str) -> bool:
    ui = ctx.ui
    if not running(ctx, "admin") and system.port_open(host, ADMIN_PORT):
        ui.fail("Port %d on %s is already in use, so the admin app cannot start." % (ADMIN_PORT, host))
        return False
    py = project.venv_python(ctx.paths.backend)
    start(ctx, "admin", [py, "-m", "uvicorn", "app.admin:app", "--host", host, "--port", str(ADMIN_PORT)],
          ctx.paths.backend, "app.admin:app")
    if ui.dry_run:
        return True
    if wait_http("http://%s:%d/docs" % (host, ADMIN_PORT), timeout=40):
        ui.ok("Admin app running on http://%s:%d (private)" % (host, ADMIN_PORT))
        return True
    ui.fail("The admin app did not start. Last lines of its log:")
    ui.info(tail(ctx, "admin"))
    if host.startswith("100."):
        ui.fix("If the log says 'cannot assign requested address', Tailscale is not connected. Connect it and run "
               "SARLink-Start again.")
    return False


def start_ngrok(ctx, cli: str):
    """Tunnel port 8000 ONLY. Returns the public https URL or None."""
    ui = ctx.ui
    start(ctx, "ngrok", [cli, "http", str(PUBLIC_PORT), "--log", "stdout"], ctx.paths.root, "http %d" % PUBLIC_PORT)
    if ui.dry_run:
        return "https://<your-domain>.ngrok-free.app"
    t0 = time.time()
    while time.time() - t0 < 30:
        url = ngrok_public_url()
        if url:
            ui.ok("ngrok tunnel: %s -> 127.0.0.1:%d" % (url, PUBLIC_PORT))
            return url
        time.sleep(1)
    log = tail(ctx, "ngrok", 40)
    ui.fail("ngrok did not open a tunnel.")
    if "ERR_NGROK_121" in log or "too old" in log:
        ui.fix("Your ngrok program is too old for your account (free accounts need ngrok 3.28 or newer). Run "
               "'ngrok update' (or: winget upgrade -e --id Ngrok.Ngrok), check 'ngrok version', then run "
               "SARLink-Start again. Re-running SARLink-Setup also offers the update.")
        return None
    if "ERR_NGROK_108" in log or "simultaneous" in log:
        ui.fix("Another ngrok agent is already online for this account (free plan limit). Close the other "
               "ngrok window or computer, then run SARLink-Start again.")
        return None
    if "ERR_NGROK_4018" in log or "authtoken" in log.lower():
        ui.fix("ngrok needs a valid authtoken. Run SARLink-Setup again and paste the token from "
               "https://dashboard.ngrok.com/get-started/your-authtoken")
        return None
    ui.info("Last lines of its log:")
    ui.info(tail(ctx, "ngrok"))
    ui.fix("Check the authtoken (ngrok config check) and that no other ngrok agent is already running "
           "(the free plan allows a limited number of online agents).")
    return None


def ngrok_tunnels():
    code, body = system.http_get("http://127.0.0.1:4040/api/tunnels", timeout=3)
    if code != 200:
        return None
    try:
        return json.loads(body).get("tunnels", [])
    except ValueError:
        return None


def ngrok_public_url():
    for t in ngrok_tunnels() or []:
        if str(t.get("public_url", "")).startswith("https://"):
            return t["public_url"]
    return None
