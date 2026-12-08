"""The three setup roles, plus reset/uninstall and the host start-up used by SARLink-Start.

  Host         MySQL + Mosquitto (Docker), backend, public + admin apps, optional Tailscale/ngrok
  Bot laptop   Python + nodes/ only; connects to the host's broker (MQTT_HOST)
  Dev/smoke    SQLite, no Docker; runs pytest (expect 21 passed) and a local smoke test
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
import webbrowser

from . import checks, network, packages, project, secrets, services, system
from .docker import Docker
from .project import read_env, render_env, set_env_key, write_file

ROLES = ("host", "bot", "dev")
DEFAULT_ADMIN_PW = "Admin#2026"
DEFAULT_OPERATOR_PW = "Operator#2026"
LAPTOP_A = ["NODE-03", "NODE-04", "NODE-05", "NODE-06"]
LAPTOP_B = ["NODE-07", "NODE-08", "NODE-09", "NODE-10"]


class Abort(Exception):
    """Stop the flow; the message has already been shown."""


def example(ctx, name):
    return {"backend": os.path.join(ctx.paths.backend, ".env.example"),
            "deploy": os.path.join(ctx.paths.deploy, ".env.example"),
            "bots": os.path.join(ctx.paths.nodes, "bots.env.example")}[name]


# ====================================================================== HOST
def host(ctx) -> None:
    ui, args = ctx.ui, ctx.args
    ui.set_total(10)

    # -- choices
    ui.step("Choose host options")
    use_ts = _choose(ctx, args.tailscale, "tailscale",
                     "Will bot laptops connect to this host over Tailscale? (the report's design; choose No to "
                     "run everything on this computer only)", default=True, unattended_default=False)
    use_ngrok = _choose(ctx, args.ngrok, "ngrok",
                        "Set up ngrok so phones and outside devices get a public HTTPS address (port 8000 only)?",
                        default=True, unattended_default=False)
    ctx.state.update(role="host", tailscale=use_ts, ngrok=use_ngrok)

    # -- tools
    ui.step("Check and install tools")
    packages.ensure_package_manager(ctx)
    py = packages.ensure_python(ctx)
    packages.ensure_tool(ctx, "git", required=False)
    docker_ok = packages.ensure_tool(ctx, "docker", required=True)
    if use_ts and not packages.ensure_tool(ctx, "tailscale", required=False):
        use_ts = _fallback_local(ctx, "Tailscale is not installed")
    if use_ngrok and not packages.ensure_tool(ctx, "ngrok", required=False):
        use_ngrok = False
        ui.warn("Continuing without ngrok; phones and outside devices cannot connect until you set it up.")
    if not py or not docker_ok:
        ui.fail("Python 3.11+ and Docker are required for the Host role.")
        raise Abort()

    # -- venvs
    ui.step("Create virtual environments and install requirements")
    if not project.ensure_venv(ctx, ctx.paths.backend, py, "backend"):
        raise Abort()
    if not project.ensure_venv(ctx, ctx.paths.nodes, py, "nodes"):
        raise Abort()

    # -- docker engine
    ui.step("Start the Docker engine")
    dk = Docker(ctx)
    if not dk.ensure_running():
        ui.record("Docker engine", "FAIL", "not running")
        raise Abort()
    ui.ok("Docker engine ready")
    ui.record("Docker engine", "PASS")

    # -- tailscale BEFORE the broker (the broker binds to the Tailscale IP)
    ui.step("Tailscale (private overlay for the bots and admin access)")
    ts_ip = None
    if use_ts:
        ts_ip = network.ensure_tailscale(ctx, "tag:host", want_name="sarlink-host")
        if not ts_ip:
            use_ts = _fallback_local(ctx, "Tailscale is not connected")
    else:
        ui.info("Skipped: the broker and admin app stay on 127.0.0.1 (this computer only).")
        ui.record("Tailscale", "SKIP", "local-only host")
    ctx.state["tailscale"] = use_ts

    # -- secrets + config files
    ui.step("Generate secrets and write configuration files")
    host_config(ctx, dk, ts_ip if use_ts else None)

    # -- containers
    ui.step("Start MySQL and the MQTT broker (Docker)")
    if not core_up(ctx, dk, use_ts, ts_ip):
        raise Abort()

    # -- seed
    ui.step("Create tables and demo data")
    host_seed(ctx)

    # -- ngrok
    ui.step("ngrok (public HTTPS edge, port 8000 only)")
    if use_ngrok:
        use_ngrok = network.ensure_ngrok_auth(ctx)
    else:
        ui.info("Skipped.")
        ui.record("ngrok", "SKIP", "not chosen")
    ctx.state["ngrok"] = use_ngrok
    ctx.state["admin_host"] = ts_ip if use_ts else "127.0.0.1"
    project.save_state(ctx)

    # -- start + verify
    ui.step("Start SARLink and verify")
    urls = start_apps(ctx)
    verify_host(ctx, urls)
    finish(ctx, urls)


def _choose(ctx, flag, key, question, default, unattended_default):
    if flag is not None:
        return flag
    if ctx.ui.assume_yes:
        return unattended_default
    prev = ctx.state.get(key)
    return ctx.ui.ask_yes_no(question, default=default if prev is None else bool(prev))


def _fallback_local(ctx, why) -> bool:
    ui = ctx.ui
    ui.warn("%s. Bots on OTHER laptops will not be able to reach this host." % why)
    if ui.ask_yes_no("Continue as a local-only host for now (you can re-run setup later to add Tailscale)?", default=True):
        ui.record("Tailscale", "WARN", why + " - continuing local-only")
        return False
    raise Abort()


def host_config(ctx, dk, ts_ip) -> None:
    ui, p = ctx.ui, ctx.paths
    dep, be, bo = read_env(p.deploy_env), read_env(p.backend_env), read_env(p.bots_env)
    generated = {}

    def keep_or_new(current, label, nbytes=24):
        if not secrets.is_placeholder(current):
            ui.add_secret(current)
            return current
        v = secrets.token(nbytes)
        ui.add_secret(v)
        generated[label] = v
        return v

    # A database volume made earlier with a password we no longer know cannot be opened.
    if secrets.is_placeholder(dep.get("MYSQL_PASSWORD")) and dk.volume_exists("mysql-data"):
        ui.warn("An existing SARLink database (Docker volume deploy_mysql-data) was found, but deploy/.env "
                "with its password is missing or still has the example values.")
        c = ui.ask_choice("What should happen?", ["Stop so I can restore my old deploy/.env (keeps the data)",
                                                  "Delete the old database and start fresh (ALL history is lost)"], 1)
        if ui.dry_run:
            ui.dry("stop here (choice %d); the dry run continues as if the old deploy/.env were restored" % c)
        elif c == 1:
            ui.fix("Put your previous deploy/.env and backend/.env back, then run SARLink-Setup again.")
            raise Abort()
        dk.compose_run(False, "down", "-v")

    mysql_root = keep_or_new(dep.get("MYSQL_ROOT_PASSWORD"), "mysql_root_password")
    mysql_pw = keep_or_new(dep.get("MYSQL_PASSWORD"), "mysql_password")
    jwt = keep_or_new(be.get("JWT_SECRET"), "jwt_secret", 48)
    svc = keep_or_new(be.get("MQTT_PASSWORD"), "broker_service_password")
    bot = keep_or_new(bo.get("BOT_PASSWORD"), "broker_bot_password")
    lan = system.lan_ip()

    # deploy/.env
    vals = {"MYSQL_ROOT_PASSWORD": mysql_root, "MYSQL_PASSWORD": mysql_pw,
            "TAILSCALE_IP": ts_ip or dep.get("TAILSCALE_IP") or "100.x.y.z",
            "LAN_IP": dep.get("LAN_IP") if not secrets.is_placeholder(dep.get("LAN_IP")) else (lan or "192.168.1.20")}
    if os.path.exists(p.deploy_env) and not secrets.is_placeholder(dep.get("MYSQL_PASSWORD")):
        ui.ok("deploy/.env already configured - keeping it")
        if ts_ip:
            set_env_key(ctx, p.deploy_env, "TAILSCALE_IP", ts_ip, "this host's Tailscale IP, used for the broker port")
    else:
        write_file(ctx, p.deploy_env, render_env(example(ctx, "deploy"), vals), "deploy/.env", default_replace=True,
                   why_replace="It still has the example passwords.")

    # backend/.env
    eff_mysql = read_env(p.deploy_env).get("MYSQL_PASSWORD", mysql_pw) if os.path.exists(p.deploy_env) else mysql_pw
    db_url = "mysql+pymysql://sarlink:%s@127.0.0.1:3306/sarlink" % eff_mysql
    vals = {"DATABASE_URL": db_url, "JWT_SECRET": jwt, "MQTT_ENABLED": "true", "MQTT_HOST": "127.0.0.1",
            "MQTT_PORT": "1883", "MQTT_USERNAME": secrets.SERVICE_USER, "MQTT_PASSWORD": svc, "PUBLIC_DOCS": "false"}
    if os.path.exists(p.backend_env) and not secrets.is_placeholder(be.get("MQTT_PASSWORD")) \
            and not secrets.is_placeholder(be.get("JWT_SECRET")):
        ui.ok("backend/.env already configured - keeping it")
    else:
        write_file(ctx, p.backend_env, render_env(example(ctx, "backend"), vals), "backend/.env", default_replace=True,
                   why_replace="It still has the example values.")
    # keep DATABASE_URL in step with deploy/.env (a mismatch means the API cannot log in to MySQL)
    if os.path.exists(p.backend_env) and os.path.exists(p.deploy_env):
        want = read_env(p.deploy_env).get("MYSQL_PASSWORD")
        cur = read_env(p.backend_env).get("DATABASE_URL", "")
        if cur.startswith("mysql") and want and (":%s@" % want) not in cur:
            ui.warn("backend/.env DATABASE_URL does not use the MySQL password from deploy/.env.")
            set_env_key(ctx, p.backend_env, "DATABASE_URL",
                        "mysql+pymysql://sarlink:%s@127.0.0.1:3306/sarlink" % want, "match deploy/.env")

    # nodes/bots.env (host runs its own test bots against 127.0.0.1)
    vals = {"OPERATION_ID": bo.get("OPERATION_ID") or "OP-001", "MQTT_HOST": "127.0.0.1", "MQTT_PORT": "1883",
            "BOT_PASSWORD": bot}
    if os.path.exists(p.bots_env) and not secrets.is_placeholder(bo.get("BOT_PASSWORD")):
        ui.ok("nodes/bots.env already configured - keeping it")
        if bo.get("MQTT_HOST") != "127.0.0.1":
            set_env_key(ctx, p.bots_env, "MQTT_HOST", "127.0.0.1", "the host's own test bots use the local broker")
    else:
        write_file(ctx, p.bots_env, render_env(example(ctx, "bots"), vals), "nodes/bots.env", default_replace=True,
                   why_replace="It still has the example password.")

    # deploy/mosquitto/passwd: derived from the env files (same users as make_passwd.sh)
    eff_svc = read_env(p.backend_env).get("MQTT_PASSWORD", svc) if os.path.exists(p.backend_env) else svc
    eff_bot = read_env(p.bots_env).get("BOT_PASSWORD", bot) if os.path.exists(p.bots_env) else bot
    ui.add_secret(eff_svc)
    ui.add_secret(eff_bot)
    if secrets.passwd_matches(p.passwd, eff_svc, eff_bot):
        ui.ok("Broker password file matches backend/.env and nodes/bots.env (deploy/mosquitto/passwd)")
    else:
        st = write_file(ctx, p.passwd, secrets.build_passwd(eff_svc, eff_bot), "Broker password file",
                        default_replace=True, mode=0o644,
                        why_replace="It does not match the passwords in backend/.env and nodes/bots.env.")
        if st == "replaced":
            ctx.state["restart_broker"] = True
    for k in ("MYSQL_PASSWORD", "MQTT_PASSWORD", "BOT_PASSWORD", "JWT_SECRET"):
        for f in (p.deploy_env, p.backend_env, p.bots_env):
            if secrets.is_placeholder(read_env(f).get(k, "x")):
                ui.warn("%s in %s still has an example value. Re-run setup and choose Replace to fix it." % (k, os.path.basename(f)))

    # save only what was actually written
    written = {}
    eff = {"mysql_root_password": read_env(p.deploy_env).get("MYSQL_ROOT_PASSWORD"),
           "mysql_password": read_env(p.deploy_env).get("MYSQL_PASSWORD"),
           "jwt_secret": read_env(p.backend_env).get("JWT_SECRET"),
           "broker_service_password": read_env(p.backend_env).get("MQTT_PASSWORD"),
           "broker_bot_password": read_env(p.bots_env).get("BOT_PASSWORD")}
    for k, v in generated.items():
        if ui.dry_run or eff.get(k) == v:
            written[k] = v
    secrets.append_section(ctx, "host setup", written,
                           notes=["broker_bot_password: give this to the bot laptops (Member 1 and Member 4).",
                                  "mysql_*: used by Docker MySQL; changing them later requires a database reset."])
    ui.record("Configuration files", "PASS", "deploy/.env, backend/.env, nodes/bots.env, mosquitto passwd")


def core_up(ctx, dk, use_ts, ts_ip) -> bool:
    """docker compose up -d, then wait until MySQL and the broker accept logins."""
    ui = ctx.ui
    if use_ts:
        if not ui.dry_run and not network.ts_connected(ctx):
            ui.fail("Tailscale is not connected, but the broker must bind to the Tailscale IP.")
            ui.fix("Connect Tailscale first (open the app -> Connected), then run again. Starting the broker "
                   "before Tailscale makes the bind to 100.x.y.z fail.")
            return False
        cur = read_env(ctx.paths.deploy_env).get("TAILSCALE_IP")
        if ts_ip and cur != ts_ip and not ui.dry_run:
            set_env_key(ctx, ctx.paths.deploy_env, "TAILSCALE_IP", ts_ip, "this host's current Tailscale IP")
    conflicts = [] if ui.dry_run else dk.port_conflicts()
    for port in conflicts:
        dk.explain_port_conflict(port)
    if conflicts:
        ui.record("Ports 3306/1883 free", "FAIL", "in use: %s" % conflicts)
        return False
    ui.info("Starting containers (the first time Docker downloads MySQL and Mosquitto, about 700 MB)...")
    r = dk.compose_run(use_ts, "up", "-d")
    if not r.ok:
        low = r.out.lower()
        ui.fail("docker compose up failed.")
        if "pull" in low or "registry" in low or "forbidden" in low or "timeout" in low or "resolve" in low:
            ui.fix("Docker could not download the images (no internet, or Docker Hub is blocked on this network). "
                   "Connect to another network (e.g. a phone hotspot) and re-run.")
        elif "address already in use" in low or "port is already allocated" in low:
            ui.fix("A port is already in use. Stop the other MySQL/MQTT program and re-run.")
        elif "cannot assign requested address" in low or ("100." in low and "bind" in low):
            ui.fix("The Tailscale IP is not available. Connect Tailscale, then re-run.")
        else:
            ui.fix("See the log for Docker's message: %s" % ui.log_path)
        ui.record("Containers started", "FAIL", "compose up failed")
        return False
    if ctx.state.pop("restart_broker", False):
        dk.compose_run(use_ts, "restart", "mosquitto")
    if ui.dry_run:
        ui.record("Containers started", "SKIP", "dry run")
        return True
    return wait_ready(ctx, dk)


def wait_ready(ctx, dk, timeout=180) -> bool:
    ui = ctx.ui
    ui.info("Waiting for MySQL and the broker to accept connections (first start: up to a few minutes)...")
    t0 = time.time()
    db_ok = mq_ok = False
    db_msg = mq_msg = ""
    while time.time() - t0 < timeout:
        states = {c: dk.container_state(c) for c in ("sarlink-mysql", "sarlink-mosquitto")}
        dead = [c for c, s in states.items() if s in ("exited", "dead", None)]
        if dead and time.time() - t0 > 15:
            for c in dead:
                ui.fail("Container %s is %s. Its last log lines:" % (c, states[c]))
                ui.info(system.run(ui, dk.cmd("logs", "--tail", "15", c)).out)
            ui.fix("If MySQL says 'Access denied' or keeps restarting after you changed deploy/.env, the old "
                   "database still has the old password: run SARLink-Setup --reset (deletes data).")
            ui.record("Containers healthy", "FAIL", ", ".join(dead))
            return False
        if not db_ok:
            db_ok, db_msg = checks.probe(ctx, ctx.paths.backend, ["db", "--backend", ctx.paths.backend])
        if not mq_ok:
            mq_ok, mq_msg = checks.probe(ctx, ctx.paths.backend, ["mqtt", "--host", "127.0.0.1", "--port", "1883",
                                                                  "--user", secrets.SERVICE_USER, "--env-file",
                                                                  ctx.paths.backend_env, "--env-key", "MQTT_PASSWORD"])
        if db_ok and mq_ok:
            ui.ok("MySQL and the broker are ready (%.0f s)" % (time.time() - t0))
            ui.record("Containers healthy", "PASS", "sarlink-mysql, sarlink-mosquitto")
            return True
        time.sleep(4)
    ui.fail("Timed out after %d s (MySQL ready: %s, broker login: %s)." % (timeout, db_ok, mq_ok))
    if not db_ok:
        ui.info("Last database error: %s" % db_msg)
        if "Access denied" in db_msg or "1045" in db_msg:
            ui.fix("The database was created earlier with a different password than deploy/.env. Restore the old "
                   "deploy/.env + backend/.env, or run SARLink-Setup --reset (deletes the data).")
    if not mq_ok:
        ui.info("Last broker error: %s" % mq_msg)
        if "refused" in mq_msg.lower() or "not authorized" in mq_msg.lower():
            ui.fix("The broker password file does not match backend/.env. Re-run SARLink-Setup and choose to "
                   "replace deploy/mosquitto/passwd.")
    ui.fix("Run 'docker logs sarlink-mysql' and 'docker logs sarlink-mosquitto' to see more.")
    ui.record("Containers healthy", "FAIL", "timeout")
    return False


def _choose_logins(ctx):
    ui = ctx.ui
    c = ui.ask_choice("Admin and operator login passwords for the dashboard:",
                      ["Generate strong random passwords (recommended; saved in SARLINK-SECRETS.txt)",
                       "Type my own passwords",
                       "Keep the documented defaults (Admin#2026 / Operator#2026) - only for private testing"], 1)
    if c == 1:
        return secrets.token(12), secrets.token(12)
    if c == 2:
        v = (lambda s: "Use at least 8 characters." if len(s) < 8 else None)
        a = ui.ask_text("New admin password", secret=True, validate=v)
        o = ui.ask_text("New operator password", secret=True, validate=v)
        return a, o
    return DEFAULT_ADMIN_PW, DEFAULT_OPERATOR_PW


def run_seed(ctx, env, admin_pw, op_pw):
    """Run `python -m app.seed`. Output contains secrets, so it is parsed first and only then logged (redacted)."""
    ui = ctx.ui
    env = dict(env)
    env.update(SEED_ADMIN_PASSWORD=admin_pw, SEED_OPERATOR_PASSWORD=op_pw)  # env, not argv: invisible to `ps`
    ui.add_secret(admin_pw)
    ui.add_secret(op_pw)
    py = project.venv_python(ctx.paths.backend)
    if ui.dry_run:
        ui.dry("run: python -m app.seed   (in backend/, passwords passed as environment variables)")
        return True, [], {}
    p = subprocess.run([py, "-m", "app.seed"], cwd=ctx.paths.backend, env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, timeout=300)
    out = p.stdout.decode("utf-8", "replace")
    keys = dict(re.findall(r"(NODE-\d+)\s+key:\s+(\S+)", out))
    users = re.findall(r"^user (\w+)\s+role", out, re.M)
    for k in keys.values():
        ui.add_secret(k)
    ui.log("seed output (redacted):\n" + out)
    if p.returncode != 0:
        ui.fail("Seeding failed:")
        ui.info("\n".join(ui.redact(out).strip().splitlines()[-8:]))
        return False, users, keys
    return True, users, keys


def host_seed(ctx) -> None:
    ui = ctx.ui
    saved = secrets.read_saved(ctx)
    if ctx.state.get("seeded") and saved.get("operator_password"):
        admin_pw, op_pw = saved.get("admin_password", DEFAULT_ADMIN_PW), saved["operator_password"]
        ui.info("Demo data was already created; checking it is complete.")
    else:
        admin_pw, op_pw = _choose_logins(ctx)
    ui.add_secret(admin_pw)
    ui.add_secret(op_pw)
    ok, users, keys = run_seed(ctx, os.environ, admin_pw, op_pw)
    if not ok:
        ui.record("Seed demo data", "FAIL")
        raise Abort()
    to_save = {}
    if users:
        to_save.update(admin_password=admin_pw, operator_password=op_pw)   # usernames: admin / operator
    elif not ctx.state.get("seeded"):
        ui.warn("The admin/operator users already existed, so their passwords were NOT changed.")
        if not saved.get("operator_password"):
            ui.info("If you never changed them they are the documented defaults (Admin#2026 / Operator#2026).")
            saved.setdefault("operator_password", DEFAULT_OPERATOR_PW)
    for n, k in keys.items():
        to_save["phone_key_" + n] = k
    if to_save:
        secrets.append_section(ctx, "dashboard logins and phone keys", to_save,
                               notes=["Phone keys: enter on each phone at https://<ngrok>/phone.html. Rotate from the "
                                      "admin app: POST /admin/v1/nodes/NODE-01/credential"])
    if keys or users:
        lines = []
        if users:
            lines += ["Dashboard logins:", "  admin    / %s" % admin_pw, "  operator / %s" % op_pw, ""]
        if keys:
            lines += ["Phone keys (enter on each phone at <public URL>/phone.html):"]
            lines += ["  %s  key: %s" % (n, k) for n, k in keys.items()]
            lines += ["", "These are shown ONCE here and saved in SARLINK-SECRETS.txt (keep it private)."]
        ui.show_secret_block("SAVE THESE NOW", lines)
    elif ctx.state.get("seeded"):
        ui.info("Phone keys were created on the first run (see SARLINK-SECRETS.txt). Lost one? Issue a new key in "
                "the admin app: POST /admin/v1/nodes/NODE-01/credential")
    ctx.state["seeded"] = True
    ui.ok("Demo data ready (users, 10 responders, 10 nodes, operation OP-001)")
    ui.record("Seed demo data", "PASS", "phone keys shown" if keys else "already seeded")


def start_apps(ctx) -> dict:
    """Start the public app, admin app and (if chosen) ngrok. Returns the URLs."""
    ui = ctx.ui
    urls = {"local": "http://127.0.0.1:%d" % services.PUBLIC_PORT}
    if not services.start_public(ctx):
        ui.record("Public app (127.0.0.1:8000)", "FAIL")
        return urls
    admin_host = ctx.state.get("admin_host") or "127.0.0.1"
    if admin_host != "127.0.0.1" and not ui.dry_run:
        live_ip = network.ts_ip(ctx)
        if live_ip and live_ip != admin_host:
            admin_host = ctx.state["admin_host"] = live_ip
        elif not live_ip:
            ui.warn("Tailscale is not connected; starting the admin app on 127.0.0.1 only for now.")
            admin_host = "127.0.0.1"
    if services.start_admin(ctx, admin_host):
        urls["admin"] = "http://%s:%d/docs" % (admin_host, services.ADMIN_PORT)
    if ctx.state.get("ngrok"):
        cli = network.ngrok_cli(ctx)
        if cli:
            pub = services.start_ngrok(ctx, cli)
            if pub:
                urls["public"] = pub
    return urls


def verify_host(ctx, urls) -> None:
    ui, base = ctx.ui, urls["local"]
    ui.info("Running the checks from the installation guide...")
    if ui.dry_run:
        ui.record("Verification", "SKIP", "dry run")
        return
    checks.db_ping(ctx)
    checks.broker_login(ctx, ctx.paths.backend, "127.0.0.1", secrets.SERVICE_USER, ctx.paths.backend_env,
                        "MQTT_PASSWORD", "Broker login (service account, 127.0.0.1)")
    if ctx.state.get("tailscale") and ctx.state.get("admin_host", "").startswith("100."):
        checks.broker_login(ctx, ctx.paths.nodes, ctx.state["admin_host"], "NODE-03", ctx.paths.bots_env, "BOT_PASSWORD",
                            "Broker reachable over Tailscale (as NODE-03)")
    ok, body = checks.http_check(ctx, "API on 127.0.0.1:8000", base + "/healthz",
                                 fix="See installer/logs/public.log")
    if ok and '"brokerConnected":true' not in body.replace(" ", ""):
        time.sleep(4)
        _, body = system.http_get(base + "/healthz")
        connected = '"brokerConnected":true' in body.replace(" ", "")
        ui.record("API connected to broker", "PASS" if connected else "FAIL", body.strip())
        if not connected:
            ui.fail("The public app is running but is not connected to the MQTT broker, so bot data cannot arrive.")
            ui.fix("See installer/logs/public.log. If it mentions 'add_reader' or NotImplementedError, the app was "
                   "started without '--loop asyncio:SelectorEventLoop' (needed on Windows): run SARLink-Stop, then "
                   "SARLink-Start (the launcher adds it).")
    checks.http_check(ctx, "Login page loads", base + "/", contains="SARLink")
    checks.http_check(ctx, "Admin API absent from public app", base + "/admin/v1/health", expect=404)
    if "admin" in urls:
        checks.http_check(ctx, "Admin app (private)", urls["admin"])
    saved = secrets.read_saved(ctx)
    token = checks.login(ctx, base, "operator", saved.get("operator_password", DEFAULT_OPERATOR_PW))
    if token:
        checks.bots_online(ctx, base, token, ["NODE-03", "NODE-04"])
    else:
        ui.record("Bots show Online", "SKIP", "could not sign in")
    checks.not_exposed(ctx, system.lan_ip())
    if "public" in urls:
        checks.ngrok_single_tunnel(ctx)
        checks.http_check(ctx, "Public HTTPS URL loads", urls["public"] + "/", contains="SARLink",
                          headers={"ngrok-skip-browser-warning": "1"})


def finish(ctx, urls, offer_stop=True) -> None:
    ui = ctx.ui
    lines = ["Dashboard on this computer:  %s" % urls.get("local")]
    if urls.get("public"):
        lines += ["Public dashboard (phones):   %s" % urls["public"],
                  "Phone node page:             %s/phone.html" % urls["public"]]
    if urls.get("admin"):
        lines.append("Admin API (private):         %s" % urls["admin"])
        if urls["admin"].startswith("http://100."):
            lines.append("  from tailnet devices:      http://sarlink-host:8001/docs")
    if ctx.state.get("role") == "host":
        lines.append("Logins and phone keys:       SARLINK-SECRETS.txt (in the SARLink folder)")
    else:
        lines.append("Dev logins (local only):     operator / Operator#2026   admin / Admin#2026")
    lines.append("Daily use:                   SARLink-Start / SARLink-Stop")
    ui.banner("SARLink URLs")
    for l in lines:
        print("  " + l)
    ui.log("\n".join(lines))
    project.save_state(ctx)
    if not offer_stop or ui.dry_run:
        return
    keep = ctx.args.keep_running if ctx.args.keep_running is not None else \
        ui.ask_yes_no("Leave SARLink running now?", default=True)
    if keep:
        if not ctx.args.no_browser and not ui.assume_yes:
            try:
                webbrowser.open(urls["local"])
            except Exception:
                pass
    else:
        stop_all(ctx, stop_containers=True)


# ====================================================================== BOT LAPTOP
def bot(ctx) -> None:
    ui, args, p = ctx.ui, ctx.args, ctx.paths
    ui.set_total(6)
    ui.step("Choose how this laptop reaches the host")
    prev = ctx.state.get("bot_path")
    if args.mqtt_host:
        path = "custom"
    else:
        default = {"tailscale": 1, "lan": 2, "local": 3}.get(prev, 1)
        path = ("tailscale", "lan", "local")[ui.ask_choice(
            "How will this laptop reach the host's MQTT broker?",
            ["Tailscale (the report's design; host name sarlink-host)",
             "Same Wi-Fi / LAN (host's LAN IP - fallback option D)",
             "This IS the host computer (127.0.0.1)"], default) - 1]
    ctx.state.update(role="bot", bot_path=path)

    ui.step("Check and install tools")
    packages.ensure_package_manager(ctx)
    py = packages.ensure_python(ctx)
    packages.ensure_tool(ctx, "git", required=False)
    if path == "tailscale" and not packages.ensure_tool(ctx, "tailscale", required=True):
        raise Abort()
    if not py:
        raise Abort()

    ui.step("Create the nodes virtual environment")
    if not project.ensure_venv(ctx, p.nodes, py, "nodes"):
        raise Abort()

    ui.step("Tailscale")
    if path == "tailscale":
        if not network.ensure_tailscale(ctx, "tag:bot"):
            ui.fix("Bots need Tailscale to reach sarlink-host. Sign in, then re-run SARLink-Setup.")
            raise Abort()
    else:
        ui.info("Skipped (not using Tailscale).")

    ui.step("Broker address, bot password and which nodes run here")
    cur = read_env(p.bots_env)
    if args.mqtt_host:
        host_addr = args.mqtt_host
    elif path == "tailscale":
        host_addr = ui.ask_text("Host's Tailscale name or 100.x IP",
                                default=cur.get("MQTT_HOST") if cur.get("MQTT_HOST") not in (None, "127.0.0.1") else "sarlink-host")
    elif path == "lan":
        host_addr = ui.ask_text("Host's LAN IP address (shown on the host as LAN_IP in deploy/.env)",
                                default=cur.get("MQTT_HOST") if cur.get("MQTT_HOST") not in (None, "127.0.0.1") else None,
                                validate=lambda s: None if re.match(r"^\d+\.\d+\.\d+\.\d+$", s) else "Enter an IP like 192.168.1.20")
    else:
        host_addr = "127.0.0.1"
    bot_pw = _bot_password(ctx, cur)
    nodes = _choose_nodes(ctx)
    ctx.state.update(bot_nodes=nodes, mqtt_host=host_addr)
    vals = {"OPERATION_ID": cur.get("OPERATION_ID") or "OP-001", "MQTT_HOST": host_addr, "MQTT_PORT": "1883",
            "BOT_PASSWORD": bot_pw}
    st = write_file(ctx, p.bots_env, render_env(example(ctx, "bots"), vals), "nodes/bots.env",
                    default_replace=True, why_replace="It will use the broker address and password you just entered.")
    if st == "kept":
        ui.warn("Keeping your existing nodes/bots.env; the checks below use it.")
    project.save_state(ctx)

    ui.step("Verify the connection to the host")
    if ui.dry_run:
        ui.record("Bot verification", "SKIP", "dry run")
    else:
        verify_bot(ctx)
    ui.banner("Next")
    print("  Start your bots any time with SARLink-Start (they run in that window; type 'stop NODE-05' etc.).")
    print("  Nodes on this laptop: %s" % ", ".join(nodes))
    print("  Check the host's Node Monitor: they should show Online with path %s." %
          {"tailscale": "Tailscale", "lan": "LAN", "local": "Local"}.get(path, "MQTT"))
    project.save_state(ctx)


def _bot_password(ctx, cur):
    ui, args = ctx.ui, ctx.args
    pw = os.environ.get("SARLINK_BOT_PASSWORD")
    if args.bot_password_file:
        with open(args.bot_password_file, encoding="utf-8") as f:
            pw = f.read().strip()
    if not pw and not secrets.is_placeholder(cur.get("BOT_PASSWORD")):
        if ui.ask_yes_no("Use the bot password already in nodes/bots.env?", default=True):
            pw = cur["BOT_PASSWORD"]
    if not pw:
        ui.info("The bot password is 'broker_bot_password' in the HOST's SARLINK-SECRETS.txt. Ask the host owner to "
                "send it to you privately (not in the group chat).")
        pw = ui.ask_text("Paste the broker bot password", secret=True)
    ui.add_secret(pw)
    return pw


def _choose_nodes(ctx):
    ui, args = ctx.ui, ctx.args
    if args.nodes:
        nodes = [n.strip().upper() for n in args.nodes.split(",") if n.strip()]
    else:
        prev = ctx.state.get("bot_nodes")
        default = 2 if prev == LAPTOP_B else 1
        c = ui.ask_choice("Which bots run on this laptop?",
                          ["Laptop A: NODE-03 to NODE-06", "Laptop B: NODE-07 to NODE-10",
                           "All eight: NODE-03 to NODE-10 (single bot laptop)", "Custom list"], default)
        if c == 4:
            raw = ui.ask_text("Node IDs separated by commas", default=",".join(prev or LAPTOP_A))
            nodes = [n.strip().upper() for n in raw.split(",") if n.strip()]
        else:
            nodes = [LAPTOP_A, LAPTOP_B, LAPTOP_A + LAPTOP_B][c - 1]
    bad = [n for n in nodes if n not in secrets.BOT_USERS]
    if bad:
        ctx.ui.fail("Unknown bot node(s): %s. Bots are NODE-03 to NODE-10 (NODE-01/02 are phones)." % ", ".join(bad))
        raise Abort()
    return nodes


def verify_bot(ctx) -> None:
    ui, p = ctx.ui, ctx.paths
    env = read_env(p.bots_env)
    host_addr = env.get("MQTT_HOST", "127.0.0.1")
    nodes = ctx.state.get("bot_nodes") or LAPTOP_A
    ip = checks.resolve(ctx, host_addr)
    if not ip:
        ui.record("Host name resolves", "FAIL", host_addr)
        ui.fail("Cannot resolve %s." % host_addr)
        ui.fix("With Tailscale: check the host is named sarlink-host and MagicDNS is on (admin console -> DNS), or "
               "use the host's 100.x IP. Re-run setup to change the address.")
        return
    ui.record("Host name resolves", "PASS", "%s -> %s" % (host_addr, ip))
    reach = system.port_open(host_addr, 1883, timeout=4)
    ui.record("Broker port 1883 reachable", "PASS" if reach else "FAIL", host_addr)
    if not reach:
        ui.fail("Cannot reach %s:1883." % host_addr)
        ui.fix("Check on the HOST: SARLink-Start is running, the host chose Tailscale (or LAN) during setup, and "
               "this laptop is tagged tag:bot (Tailscale ACLs allow tag:bot -> tag:host:1883 only).")
        return
    ui.ok("Broker port reachable at %s:1883" % host_addr)
    if not checks.broker_login(ctx, p.nodes, host_addr, nodes[0], p.bots_env, "BOT_PASSWORD",
                               "Broker login as %s" % nodes[0]):
        ui.fix("The bot password does not match the host's. Copy 'broker_bot_password' from the host's "
               "SARLINK-SECRETS.txt and re-run setup.")
        return
    # one real bot for a few seconds
    py = project.venv_python(p.nodes)
    name = "bot-" + nodes[0]
    services.start(ctx, name, [py, "-u", "bot.py", "--node", nodes[0]], p.nodes, "bot.py --node " + nodes[0])
    t0, ok = time.time(), False
    while time.time() - t0 < 25:
        if "connected to broker" in services.tail(ctx, name, 40):
            ok = True
            break
        time.sleep(1)
    time.sleep(3)
    services.stop(ctx, name, quiet=True)
    ui.record("Test bot connects and publishes", "PASS" if ok else "FAIL", nodes[0])
    (ui.ok if ok else ui.fail)("Test bot %s %s" % (nodes[0], "connected and published for a few seconds" if ok else "did not connect"))


# ====================================================================== DEV / SMOKE TEST
def dev(ctx) -> None:
    ui, p = ctx.ui, ctx.paths
    ui.set_total(5)
    ctx.state.setdefault("role", "dev")
    if ctx.state.get("role") not in ("host", "bot"):
        ctx.state["role"] = "dev"
    ui.step("Check and install tools")
    packages.ensure_package_manager(ctx)
    py = packages.ensure_python(ctx)
    packages.ensure_tool(ctx, "git", required=False)
    if not py:
        raise Abort()
    ui.step("Create the backend virtual environment")
    if not project.ensure_venv(ctx, p.backend, py, "backend"):
        raise Abort()
    ui.step("Automated tests (pytest)")
    checks.pytest_run(ctx)
    ui.step("Local smoke test (SQLite, no Docker, no broker)")
    ui.info("Uses backend/sarlink-dev.db and environment variables only - backend/.env is not touched.")
    env = services.dev_env(ctx)
    if not ui.dry_run and not os.path.exists(p.dev_db):
        ok, _, keys = run_seed(ctx, env, DEFAULT_ADMIN_PW, DEFAULT_OPERATOR_PW)
        if ok and keys:
            ui.show_secret_block("DEV phone keys (for scripts/phone_sim.py on this computer only)",
                                 ["%s  key: %s" % kv for kv in keys.items()])
    elif ui.dry_run:
        ui.dry("seed backend/sarlink-dev.db with the documented demo logins")
    urls = {"local": "http://127.0.0.1:%d" % services.PUBLIC_PORT}
    if services.start_public(ctx, env=env):
        if not ui.dry_run:
            checks.http_check(ctx, "API on 127.0.0.1:8000", urls["local"] + "/healthz")
            checks.http_check(ctx, "Login page loads", urls["local"] + "/", contains="SARLink")
            checks.login(ctx, urls["local"], "operator", DEFAULT_OPERATOR_PW)
            checks.http_check(ctx, "Admin API absent from public app", urls["local"] + "/admin/v1/health", expect=404)
    else:
        ui.record("Public app (dev)", "FAIL")
    ui.step("Done")
    project.save_state(ctx)
    ui.info("Dev logins (local SQLite only): operator / Operator#2026, admin / Admin#2026")
    finish(ctx, urls)


# ====================================================================== STOP / RESET / UNINSTALL
def stop_all(ctx, stop_containers: bool) -> None:
    ui = ctx.ui
    for name in ["ngrok", "admin", "public"] + ["bot-" + n for n in secrets.BOT_USERS]:
        services.stop(ctx, name, quiet=True)
    if stop_containers and ctx.state.get("role") == "host" and packages.tool(ctx, "docker"):
        dk = Docker(ctx)
        if dk.already_running():
            dk.compose_run(bool(ctx.state.get("tailscale")), "stop")
        else:
            ui.info("Docker is not running, so there are no containers to stop.")
    ui.ok("SARLink stopped")


def reset(ctx) -> None:
    """Delete DATA (database, broker data, bot sequence numbers, dev DB). Keeps config, venvs and secrets."""
    ui = ctx.ui
    ui.banner("SARLink RESET - deletes all tracking history, users and phone keys")
    if not ui.ask_yes_no("Delete the SARLink database and start fresh? This cannot be undone.", default=False) \
            and not ctx.args.yes:
        ui.info("Nothing was deleted.")
        return
    stop_all(ctx, stop_containers=False)
    _remove_containers(ctx)
    for path in (ctx.paths.node_state, ctx.paths.dev_db):
        _remove(ctx, path)
    ctx.state.pop("seeded", None)
    project.save_state(ctx)
    ui.ok("Reset done. Run SARLink-Setup again to recreate the database (new phone keys will be shown).")


def uninstall(ctx) -> None:
    ui, p = ctx.ui, ctx.paths
    ui.banner("SARLink UNINSTALL - removes containers, data, virtual environments and generated config")
    if not ui.ask_yes_no("Remove SARLink's containers, database, virtual environments and generated files?",
                         default=False) and not ctx.args.yes:
        ui.info("Nothing was removed.")
        return
    stop_all(ctx, stop_containers=False)
    _remove_containers(ctx)
    for path in (os.path.join(p.backend, ".venv"), os.path.join(p.nodes, ".venv"), p.backend_env, p.deploy_env,
                 p.bots_env, p.passwd, p.node_state, p.dev_db, p.run, p.state):
        _remove(ctx, path)
    for base in (p.backend, p.nodes, p.installer):
        for dirpath, dirnames, _ in os.walk(base):
            if "__pycache__" in dirnames and ".venv" not in dirpath:
                _remove(ctx, os.path.join(dirpath, "__pycache__"))
    if os.path.exists(p.secrets_file):
        if ui.ask_yes_no("Also delete SARLINK-SECRETS.txt (passwords and phone keys)?", default=False):
            _remove(ctx, p.secrets_file)
        else:
            ui.info("Kept SARLINK-SECRETS.txt.")
    ui.ok("SARLink files removed. Logs are kept in installer/logs/.")
    ui.banner("Not removed automatically (shared with other software)")
    print("  Python, Git, Docker, Tailscale and ngrok stay installed. Remove them from your OS if you no longer need them.")
    print("  Tailscale: remove this device at %s" % network.TS_MACHINES)
    print("  ngrok: revoke the authtoken at https://dashboard.ngrok.com/authtokens")
    print("  Docker images: docker image rm mysql:8.4 eclipse-mosquitto:2.0.20")


def _remove_containers(ctx) -> None:
    """Only a HOST install owns the Docker containers/volumes. A bot or dev copy never touches them
    (Compose names the project after the folder 'deploy', so another copy on the same computer
    would otherwise delete the host's database)."""
    ui = ctx.ui
    if ctx.state.get("role") != "host":
        ui.info("This copy is set up as '%s', not Host: Docker containers and the database are left alone."
                % ctx.state.get("role", "not set up"))
        return
    if not packages.tool(ctx, "docker"):
        ui.warn("Docker is not installed, so there are no SARLink containers to remove.")
        return
    dk = Docker(ctx)
    if ui.dry_run or dk.ensure_running(wait_s=60):
        dk.compose_run(bool(ctx.state.get("tailscale")), "down", "-v")
    else:
        ui.warn("Docker is not running, so the database volume was NOT deleted. Start Docker and run this again.")


def _remove(ctx, path) -> None:
    if not os.path.exists(path):
        return
    rel = os.path.relpath(path, ctx.paths.root)
    if ctx.ui.dry_run:
        ctx.ui.dry("delete %s" % rel)
        return
    if os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)
    else:
        os.remove(path)
    ctx.ui.ok("Deleted %s" % rel)


# ====================================================================== used by SARLink-Start
def host_up(ctx) -> dict:
    """Bring a configured host up: Tailscale check -> containers -> apps. Returns URLs."""
    ui = ctx.ui
    use_ts = bool(ctx.state.get("tailscale"))
    ts_ip = None
    if use_ts:
        ts_ip = network.ts_ip(ctx) if network.ts_connected(ctx) else None
        if not ts_ip:
            ui.fail("Tailscale is not connected. The broker must bind to the Tailscale IP, so connect Tailscale "
                    "BEFORE starting SARLink.")
            ui.fix("Open Tailscale and sign in until it says Connected, then run SARLink-Start again.")
            if not ui.ask_yes_no("Start in local-only mode instead (bots on other laptops cannot connect)?", default=False):
                raise Abort()
            use_ts = False
            ctx.state["admin_host"] = "127.0.0.1"
        else:
            ctx.state["admin_host"] = ts_ip
    dk = Docker(ctx)
    if not dk.ensure_running():
        raise Abort()
    if not core_up(ctx, dk, use_ts, ts_ip):
        raise Abort()
    return start_apps(ctx)
