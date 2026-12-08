#!/usr/bin/env python3
"""SARLink-Setup: one-click installer for the SARLink project.

Double-click the wrapper for your OS (SARLink-Setup.exe / .bat, SARLink-Setup.command,
sarlink-setup.sh), or run:   python installer/sarlink_setup.py [options]

  --role host|bot|dev     skip the menu
  --yes                   unattended: accept defaults, install without asking
  --dry-run               show every action without changing anything
  --reset                 delete the database and tracking data (keeps config)
  --uninstall             remove containers, data, venvs and generated config
  --tailscale / --no-tailscale, --ngrok / --no-ngrok      host options
  --mqtt-host H  --nodes NODE-03,NODE-04  --bot-password-file F   bot options
                          (or set SARLINK_BOT_PASSWORD in the environment)
Safe to re-run: finished steps are detected and skipped.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.dont_write_bytecode = True  # keep the project folder clean (no __pycache__)
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from sarlink_installer import __version__, project, roles, system  # noqa: E402
from sarlink_installer.ui import UI, NeedsInput  # noqa: E402


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="SARLink-Setup", description="Install and configure SARLink on this computer.")
    ap.add_argument("--role", choices=roles.ROLES, help="host, bot or dev (skips the menu)")
    ap.add_argument("--yes", "-y", action="store_true", help="unattended: accept defaults and install without asking")
    ap.add_argument("--dry-run", action="store_true", help="show what would happen; change nothing")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--reset", action="store_true", help="delete the SARLink database/history (keeps config)")
    g.add_argument("--uninstall", action="store_true", help="remove SARLink containers, data, venvs and config")
    ap.add_argument("--tailscale", dest="tailscale", action="store_true", default=None, help="host: use Tailscale")
    ap.add_argument("--no-tailscale", dest="tailscale", action="store_false", help="host: local only")
    ap.add_argument("--ngrok", dest="ngrok", action="store_true", default=None, help="host: set up ngrok")
    ap.add_argument("--no-ngrok", dest="ngrok", action="store_false", help="host: skip ngrok")
    ap.add_argument("--mqtt-host", help="bot: host's broker address (sarlink-host, 100.x IP, or LAN IP)")
    ap.add_argument("--nodes", help="bot: comma-separated node IDs, e.g. NODE-03,NODE-04")
    ap.add_argument("--bot-password-file", help="bot: file containing the broker bot password")
    ap.add_argument("--keep-running", dest="keep_running", action="store_true", default=None,
                    help="leave SARLink running after setup")
    ap.add_argument("--stop-after", dest="keep_running", action="store_false", help="stop SARLink after the checks")
    ap.add_argument("--no-browser", action="store_true", help="do not open the dashboard in a browser")
    ap.add_argument("--no-pause", action="store_true", help="do not wait for Enter before closing")
    ap.add_argument("--version", action="version", version="SARLink-Setup %s" % __version__)
    return ap.parse_args(argv)


MENU = ["Host - MySQL + MQTT broker (Docker), backend, public + admin apps, optional Tailscale and ngrok",
        "Bot laptop - runs simulated responder nodes that connect to the host's broker",
        "Dev / smoke test - SQLite, no Docker; runs the automated tests (expect 21 passed)"]


def pause(args):
    if args.no_pause or args.yes or not sys.stdin or not sys.stdin.isatty():
        return
    try:
        input("\nPress Enter to close this window...")
    except (EOFError, KeyboardInterrupt):
        pass


def main(argv=None) -> int:
    args = parse_args(argv)
    root = project.find_root()
    if not root:
        print("\n[FAIL] Could not find the SARLink project folder.")
        print("  ->  Extract SARLink.zip completely, then run SARLink-Setup from inside the 'sarlink' folder")
        print("      (the folder that contains backend/, deploy/, nodes/ and installer/).")
        pause(args)
        return 2
    paths = project.Paths(root)
    ui = UI(paths.logs, dry_run=args.dry_run, assume_yes=args.yes, name="setup")
    plat = system.Platform()
    ctx = project.Ctx(ui, plat, paths, args)
    ui.banner("SARLink Setup %s" % __version__)
    ui.info("Project folder: %s" % root)
    ui.info("This computer:  %s" % plat.describe())
    ui.info("Log file:       %s" % ui.log_path)
    if args.dry_run:
        ui.warn("DRY RUN: nothing will be installed, written, started or deleted.")
    if plat.os not in ("windows", "macos", "linux"):
        ui.warn("Unsupported operating system '%s'. Steps may fail." % plat.os)
    system.refresh_path(plat)
    ctx.online = system.internet_ok()
    if ctx.online:
        ui.ok("Internet connection OK")
    else:
        ui.warn("No internet connection detected (or a proxy blocks it). Missing tools and packages cannot be "
                "downloaded; the installer will say what to install manually and continue with the rest.")

    code = 0
    try:
        if args.uninstall:
            roles.uninstall(ctx)
            pause(args)
            return 0
        if args.reset:
            roles.reset(ctx)
            pause(args)
            return 0
        role = args.role
        if not role:
            prev = ctx.state.get("role")
            default = roles.ROLES.index(prev) + 1 if prev in roles.ROLES else 1
            ui.info("Phones need no install: they open <public URL>/phone.html in Chrome.")
            role = roles.ROLES[ui.ask_choice("What is this computer's role?", MENU, default) - 1]
        ui.log("role=%s" % role)
        {"host": roles.host, "bot": roles.bot, "dev": roles.dev}[role](ctx)
    except roles.Abort:
        ui.fail("Setup stopped before finishing. Fix the item above and run SARLink-Setup again - "
                "finished steps are skipped.")
        code = 1
    except NeedsInput as e:
        ui.fail("Unattended mode needs an answer for: %s" % e)
        ui.fix("Run without --yes, or pass the matching option (see --help).")
        code = 1
    except KeyboardInterrupt:
        print("")
        ui.warn("Stopped by you. Run SARLink-Setup again any time; finished steps are skipped.")
        code = 130
    except Exception as e:  # noqa: BLE001 - last-resort: log it, tell the user where
        import traceback
        ui.log(traceback.format_exc())
        ui.fail("Unexpected error: %s" % e)
        ui.fix("Send this log file to your team lead: %s" % ui.log_path)
        code = 1
    try:
        project.save_state(ctx)
    except Exception:
        pass
    ok = ui.summary("SARLink Setup summary")
    ui.close()
    pause(args)
    return code if code else (0 if ok else 1)


if __name__ == "__main__":
    sys.exit(main())
