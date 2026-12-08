"""End-of-setup verification: the '✅ Check' steps from docs/02-INSTALLATION.md, automated.

Each check records PASS / FAIL / WARN / SKIP for the final summary and prints an
actionable fix when it fails.
"""
from __future__ import annotations

import json
import os
import re
import socket
import time

from . import project, services, system
from .system import run


def probe(ctx, venv_dir: str, args, timeout=30):
    py = project.venv_python(venv_dir)
    if not os.path.exists(py):
        return False, "virtual environment missing"
    r = run(ctx.ui, [py, "-I", ctx.paths.probe] + list(args), timeout=timeout)
    line = (r.out.strip().splitlines() or ["(no output)"])[-1]
    return r.ok and line.startswith("OK"), line


def broker_login(ctx, venv_dir, host, user, env_file, env_key, label, record=True, quiet=False):
    ok, msg = probe(ctx, venv_dir, ["mqtt", "--host", host, "--port", "1883", "--user", user,
                                    "--env-file", env_file, "--env-key", env_key])
    if record:
        ctx.ui.record(label, "PASS" if ok else "FAIL", msg.replace("OK ", "").replace("FAIL ", ""))
    if not quiet:
        (ctx.ui.ok if ok else ctx.ui.fail)("%s: %s" % (label, msg))
    return ok


def db_ping(ctx, record=True, quiet=False):
    ok, msg = probe(ctx, ctx.paths.backend, ["db", "--backend", ctx.paths.backend])
    if record:
        ctx.ui.record("Database reachable", "PASS" if ok else "FAIL", msg.replace("OK ", "").replace("FAIL ", ""))
    if not quiet:
        (ctx.ui.ok if ok else ctx.ui.fail)("Database: %s" % msg)
    return ok


def http_check(ctx, label, url, expect=200, contains=None, fix=None, headers=None):
    code, body = system.http_get(url, timeout=8, headers=headers)
    ok = code == expect and (contains is None or contains in (body or ""))
    detail = "%s -> %s" % (url, code)
    ctx.ui.record(label, "PASS" if ok else "FAIL", detail)
    (ctx.ui.ok if ok else ctx.ui.fail)("%s: %s" % (label, detail))
    if not ok and fix:
        ctx.ui.fix(fix)
    return ok, body


def login(ctx, base, username, password, record=True):
    code, body = system.http_post_json(base + "/api/v1/auth/login", {"username": username, "password": password})
    ok = code == 200
    token = None
    if ok:
        try:
            token = json.loads(body)["accessToken"]
            ctx.ui.add_secret(token)
        except (ValueError, KeyError):
            ok = False
    if record:
        ctx.ui.record("Sign in as %s" % username, "PASS" if ok else "FAIL", "HTTP %s" % code)
        (ctx.ui.ok if ok else ctx.ui.fail)("Sign in as %s: HTTP %s" % (username, code))
    return token


def node_states(base, token):
    code, body = system.http_get(base + "/api/v1/nodes", timeout=8, headers={"Authorization": "Bearer " + token})
    if code != 200:
        return {}
    try:
        return {n["nodeId"]: n for n in json.loads(body).get("nodes", [])}
    except (ValueError, KeyError):
        return {}


def bots_online(ctx, base, token, nodes, timeout=45):
    """Start real bot processes for `nodes`, wait until the API reports them Online, then stop them."""
    ui = ctx.ui
    py = project.venv_python(ctx.paths.nodes)
    for n in nodes:
        services.start(ctx, "bot-" + n, [py, "-u", "bot.py", "--node", n], ctx.paths.nodes, "bot.py --node " + n)
    if ui.dry_run:
        ui.record("Bots show Online", "SKIP", "dry run")
        return True
    t0, states = time.time(), {}
    try:
        while time.time() - t0 < timeout:
            states = node_states(base, token)
            if all(states.get(n, {}).get("connectivity") == "Online" for n in nodes):
                break
            time.sleep(2)
    finally:
        for n in nodes:
            services.stop(ctx, "bot-" + n, quiet=True)
    ok = all(states.get(n, {}).get("connectivity") == "Online" for n in nodes)
    detail = ", ".join("%s %s via %s" % (n, states.get(n, {}).get("connectivity", "?"), states.get(n, {}).get("network", "?"))
                       for n in nodes)
    ui.record("Bots show Online", "PASS" if ok else "FAIL", detail)
    (ui.ok if ok else ui.fail)("Test bots: %s" % detail)
    if not ok:
        ui.info(services.tail(ctx, "bot-" + nodes[0]))
        ui.fix("Check that nodes/bots.env has the same BOT_PASSWORD as SARLINK-SECRETS.txt and that the broker is "
               "running (docker ps).")
    return ok


def not_exposed(ctx, ip, ports=(3306, 1883, 8000, 8001)):
    """From this machine's LAN address, the private ports must be closed."""
    if not ip:
        ctx.ui.record("Private ports closed on LAN IP", "SKIP", "no LAN address found")
        return True
    open_ports = [p for p in ports if system.port_open(ip, p, timeout=1.0)]
    ok = not open_ports
    ctx.ui.record("Private ports closed on LAN IP", "PASS" if ok else "FAIL",
                  "%s: %s" % (ip, "all closed" if ok else "OPEN: %s" % open_ports))
    (ctx.ui.ok if ok else ctx.ui.fail)("Ports %s on %s: %s" % (list(ports), ip, "closed" if ok else "OPEN %s" % open_ports))
    if not ok:
        ctx.ui.fix("Something is listening on all interfaces. SARLink binds 3306/1883/8000 to 127.0.0.1 only; "
                   "stop any other MySQL/MQTT/web server, or check deploy/docker-compose.yml was not edited.")
    return ok


def resolve(ctx, host):
    try:
        ip = socket.gethostbyname(host)
        ctx.ui.ok("%s resolves to %s" % (host, ip))
        return ip
    except OSError:
        return None


def ngrok_single_tunnel(ctx):
    tunnels = services.ngrok_tunnels() or []
    addrs = [str(t.get("config", {}).get("addr", "")) for t in tunnels]
    ok = bool(addrs) and all(a.endswith(":8000") or a == "8000" for a in addrs)
    ctx.ui.record("ngrok tunnels only port 8000", "PASS" if ok else "FAIL", ", ".join(addrs) or "no tunnel")
    (ctx.ui.ok if ok else ctx.ui.fail)("ngrok tunnels: %s" % (", ".join(addrs) or "none"))
    return ok


def pytest_run(ctx):
    ui = ctx.ui
    py = project.venv_python(ctx.paths.backend)
    ui.info("Running the automated test suite (about 30 s)...")
    if ui.dry_run:
        ui.dry("run: python -m pytest -q   (in backend/)")
        ui.record("pytest", "SKIP", "dry run")
        return True
    r = run(ui, [py, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=ctx.paths.backend, timeout=900)
    m = re.search(r"(\d+) passed", r.out)
    f = re.search(r"(\d+) failed", r.out)
    passed = int(m.group(1)) if m else 0
    ok = r.ok and passed >= 21 and not f
    detail = "%d passed%s (expected 21)" % (passed, (", %s failed" % f.group(1)) if f else "")
    ui.record("pytest", "PASS" if ok else "FAIL", detail)
    (ui.ok if ok else ui.fail)("pytest: %s" % detail)
    if not ok:
        ui.info("\n".join(r.out.strip().splitlines()[-15:]))
        ui.fix("Full output is in the log: %s" % ui.log_path)
    return ok
