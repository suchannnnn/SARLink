#!/usr/bin/env python3
"""SARLink-Start / SARLink-Stop: daily use after SARLink-Setup.

  python installer/sarlink_launcher.py start [--with-bots] [--no-browser]
  python installer/sarlink_launcher.py stop  [--keep-db]
  python installer/sarlink_launcher.py status

What 'start' does depends on the role chosen in setup (installer/state.json):
  host  check Tailscale (if used) -> MySQL + broker (Docker) -> public app :8000,
        admin app :8001, ngrok (if set up) -> print URLs, open the dashboard
  bot   check the broker is reachable -> run your bots in this window
        (type 'stop NODE-05', 'start NODE-05', 'list', 'quit')
  dev   local SQLite dashboard on http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import webbrowser

sys.dont_write_bytecode = True  # keep the project folder clean (no __pycache__)
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from sarlink_installer import network, project, roles, secrets, services, system  # noqa: E402
from sarlink_installer.docker import Docker  # noqa: E402
from sarlink_installer.ui import UI  # noqa: E402


def parse(argv=None):
    ap = argparse.ArgumentParser(prog="SARLink")
    ap.add_argument("action", choices=["start", "stop", "status"])
    ap.add_argument("--with-bots", action="store_true", help="host: also run the 8 bots on this computer")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--keep-db", action="store_true", help="stop: leave MySQL/broker containers running")
    ap.add_argument("--yes", "-y", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-pause", action="store_true")
    a = ap.parse_args(argv)
    a.keep_running = True
    return a


def pause(a):
    if a.no_pause or a.yes or not sys.stdin or not sys.stdin.isatty():
        return
    try:
        input("\nPress Enter to close this window...")
    except (EOFError, KeyboardInterrupt):
        pass


def run_bots_foreground(ctx, nodes):
    py = project.venv_python(ctx.paths.nodes)
    ctx.ui.banner("Bots running in this window: %s" % ", ".join(nodes))
    print("  Type:  list | stop NODE-05 | start NODE-05 | quit")
    ctx.ui.log("run_bots %s" % nodes)
    if ctx.ui.dry_run:
        ctx.ui.dry("run nodes/run_bots.py %s" % " ".join(nodes))
        return 0
    try:
        return subprocess.call([py, "run_bots.py"] + list(nodes), cwd=ctx.paths.nodes)
    except KeyboardInterrupt:
        return 0


def start(ctx, a) -> int:
    ui, role = ctx.ui, ctx.state.get("role")
    if role == "host":
        ui.banner("Starting SARLink (host)")
        urls = roles.host_up(ctx)
        ngrok = urls.get("public")
        if ctx.state.get("ngrok") and not ngrok:
            ui.warn("ngrok did not start; phones and outside devices cannot connect right now.")
        roles.finish(ctx, urls, offer_stop=False)
        if not a.no_browser and not ui.dry_run:
            webbrowser.open(urls["local"])
        if a.with_bots or (not a.yes and sys.stdin.isatty() and
                           ui.ask_yes_no("Also run the 8 bots on THIS computer (single-laptop demo)?", default=False)):
            run_bots_foreground(ctx, secrets.BOT_USERS)
            print("\nBots stopped. The SARLink services keep running; use SARLink-Stop to stop them.")
        return 0
    if role == "bot":
        env = project.read_env(ctx.paths.bots_env)
        host_addr = env.get("MQTT_HOST", "127.0.0.1")
        nodes = ctx.state.get("bot_nodes") or roles.LAPTOP_A
        if ctx.state.get("bot_path") == "tailscale" and not ui.dry_run and not network.ts_connected(ctx):
            ui.fail("Tailscale is not connected on this laptop.")
            ui.fix("Open Tailscale and make sure it says Connected, then run SARLink-Start again.")
            return 1
        if not ui.dry_run and not system.port_open(host_addr, 1883, timeout=4):
            ui.fail("Cannot reach the broker at %s:1883." % host_addr)
            ui.fix("Ask the host owner to run SARLink-Start first. The bots would only buffer until it is up.")
            if not ui.ask_yes_no("Start the bots anyway (they keep retrying and buffer their messages)?", default=True):
                return 1
        run_bots_foreground(ctx, nodes)
        return 0
    if role == "dev":
        ui.banner("Starting SARLink (dev, SQLite)")
        if not services.start_public(ctx, env=services.dev_env(ctx)):
            return 1
        print("  Dashboard: http://127.0.0.1:8000   (operator / Operator#2026, local only)")
        if not a.no_browser and not ui.dry_run:
            webbrowser.open("http://127.0.0.1:8000")
        return 0
    ui.fail("SARLink is not set up on this computer yet.")
    ui.fix("Run SARLink-Setup first (choose Host, Bot laptop or Dev).")
    return 1


def status(ctx) -> int:
    ui = ctx.ui
    ui.banner("SARLink status (role: %s)" % ctx.state.get("role", "not set up"))
    for name in ["public", "admin", "ngrok"]:
        pid = services.running(ctx, name)
        print("  %-8s %s" % (name, ("running (pid %s)" % pid) if pid else "stopped"))
    if ctx.state.get("role") == "host":
        dk = Docker(ctx)
        if dk.already_running():
            for c in ("sarlink-mysql", "sarlink-mosquitto"):
                print("  %-18s %s" % (c, dk.container_state(c) or "not created"))
        else:
            print("  Docker engine: not running")
        url = services.ngrok_public_url()
        print("  Dashboard:  http://127.0.0.1:8000" + ("   Public: %s" % url if url else ""))
        if services.running(ctx, "admin"):
            print("  Admin API:  http://%s:8001/docs" % ctx.state.get("admin_host", "127.0.0.1"))
    return 0


def main(argv=None) -> int:
    a = parse(argv)
    root = project.find_root()
    if not root:
        print("[FAIL] Run this from inside the extracted SARLink folder.")
        pause(a)
        return 2
    paths = project.Paths(root)
    ui = UI(paths.logs, dry_run=a.dry_run, assume_yes=a.yes, name="launcher-" + a.action)
    plat = system.Platform()
    system.refresh_path(plat)
    ctx = project.Ctx(ui, plat, paths, a)
    secrets.read_saved(ctx)  # register secrets so they are redacted from output
    code = 0
    try:
        if a.action == "start":
            code = start(ctx, a)
        elif a.action == "stop":
            ui.banner("Stopping SARLink")
            roles.stop_all(ctx, stop_containers=not a.keep_db)
        else:
            code = status(ctx)
    except roles.Abort:
        code = 1
    except KeyboardInterrupt:
        code = 130
    project.save_state(ctx)
    ui.close()
    pause(a)
    return code


if __name__ == "__main__":
    sys.exit(main())
