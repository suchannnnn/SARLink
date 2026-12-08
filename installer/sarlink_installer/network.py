"""Tailscale and ngrok: the steps a human must do, with guided pauses and verification.

Tailscale: sign in -> verify `tailscale ip -4` gives a 100.x address -> check the
machine has its ACL tag (tag:host / tag:bot) and, for the host, the name
sarlink-host. ngrok: paste the authtoken once -> `ngrok config check`.
ngrok is only ever started for port 8000 (see services.py).
"""
from __future__ import annotations

import json
import os
import re

from . import packages
from .system import do, interactive, run

TS_MACHINES = "https://login.tailscale.com/admin/machines"
TS_ACLS = "https://login.tailscale.com/admin/acls"
TS_LOGIN = "https://login.tailscale.com"
NGROK_TOKEN = "https://dashboard.ngrok.com/get-started/your-authtoken"


# ------------------------------------------------------------------ Tailscale
def ts_cli(ctx):
    return packages.tool(ctx, "tailscale")


def ts_status(ctx):
    cli = ts_cli(ctx)
    if not cli:
        return None
    r = run(ctx.ui, [cli, "status", "--json"], timeout=20)
    try:
        return json.loads(r.out[r.out.find("{"):]) if "{" in r.out else None
    except ValueError:
        return None


def ts_ip(ctx):
    cli = ts_cli(ctx)
    if not cli:
        return None
    r = run(ctx.ui, [cli, "ip", "-4"], timeout=20)
    if r.ok:
        for line in r.out.splitlines():
            if re.match(r"^100\.\d+\.\d+\.\d+$", line.strip()):
                return line.strip()
    return None


def ts_connected(ctx) -> bool:
    st = ts_status(ctx)
    return bool(st and st.get("BackendState") == "Running" and ts_ip(ctx))


def ensure_tailscale(ctx, role_tag: str, want_name=None):
    """Sign in and verify. Returns the 100.x IP, or None."""
    ui = ctx.ui
    cli = ts_cli(ctx)
    if not cli:
        ui.fail("Tailscale is not installed.")
        return None
    for attempt in range(3):
        st = ts_status(ctx) or {}
        state = st.get("BackendState")
        ip = ts_ip(ctx)
        if state == "Running" and ip:
            break
        if ui.dry_run:
            ui.dry("guide you through signing in to Tailscale")
            return "100.x.y.z"
        if ctx.plat.os == "linux":
            ui.info("Starting Tailscale sign-in. A login link will appear below: open it in a browser and sign "
                    "in with the account your Network engineer (Member 5) invited.")
            interactive(ui, (["sudo"] if not ctx.plat.is_root else []) + [cli, "up"])
        else:
            where = "taskbar (bottom-right, near the clock)" if ctx.plat.os == "windows" else "menu bar (top-right)"
            ok = ui.pause("Sign in to Tailscale", [
                "Open Tailscale from the Start menu / Applications. Its icon appears in the %s." % where,
                "Click the icon -> 'Log in'. Your browser opens.",
                "Sign in with the SAME account your team's tailnet admin (Member 5) invited.",
                "Back in the Tailscale menu, make sure it says 'Connected'."], TS_LOGIN)
            if not ok:
                return None
    else:
        ui.fail("Tailscale is not connected (state: %s)." % (ts_status(ctx) or {}).get("BackendState"))
        ui.fix("Open Tailscale and sign in until it says Connected, then re-run SARLink-Setup.")
        return None
    ui.ok("Tailscale connected: %s" % ip)
    _check_tags(ctx, role_tag, want_name)
    return ip


def _check_tags(ctx, role_tag: str, want_name) -> None:
    ui = ctx.ui
    for attempt in range(2):
        st = ts_status(ctx) or {}
        me = st.get("Self") or {}
        tags = me.get("Tags") or []
        name = (me.get("HostName") or "").lower()
        dns = (me.get("DNSName") or "").lower()
        name_ok = (not want_name) or name == want_name or dns.startswith(want_name + ".")
        if role_tag in tags and name_ok:
            ui.ok("Tailscale machine is tagged %s%s" % (role_tag, (" and named " + want_name) if want_name else ""))
            ui.record("Tailscale tag %s" % role_tag, "PASS", dns.rstrip(".") or name)
            return
        if attempt == 1:
            break
        steps = ["Ask your tailnet admin (Member 5) to do this if you are not an admin.",
                 "Make sure the team policy from deploy/tailscale/policy.hujson is saved at %s "
                 "(it defines tag:host and tag:bot)." % TS_ACLS,
                 "Open %s and find this computer (%s)." % (TS_MACHINES, me.get("HostName", "this machine"))]
        if want_name and not name_ok:
            steps.append("Click ... -> 'Edit machine name' -> type %s -> Save." % want_name)
        if role_tag not in tags:
            steps.append("Click ... -> 'Edit ACL tags' -> add %s -> Save." % role_tag)
        if not ui.pause("Name and tag this machine in Tailscale", steps, TS_MACHINES):
            break
    ui.warn("This machine is not tagged %s yet%s. It works for testing, but the tailnet ACLs in "
            "deploy/tailscale/policy.hujson only apply after tagging." % (role_tag, " / not named " + want_name if want_name else ""))
    ui.record("Tailscale tag %s" % role_tag, "WARN", "not tagged yet - see %s" % TS_MACHINES)


# ------------------------------------------------------------------ ngrok
def ngrok_cli(ctx):
    return packages.tool(ctx, "ngrok")


def ngrok_has_token(ctx) -> bool:
    cli = ngrok_cli(ctx)
    if not cli:
        return False
    r = run(ctx.ui, [cli, "config", "check"], timeout=20)
    m = re.search(r"(?:at|file)\s+(.+\.yml)", r.out)
    paths = [m.group(1).strip()] if m else []
    home = os.path.expanduser("~")
    paths += [os.path.join(home, ".config", "ngrok", "ngrok.yml"),
              os.path.join(home, "Library", "Application Support", "ngrok", "ngrok.yml"),
              os.path.join(os.environ.get("LOCALAPPDATA", ""), "ngrok", "ngrok.yml")]
    for p in paths:
        try:
            with open(p, encoding="utf-8") as f:
                if re.search(r"^\s*authtoken:\s*\S+", f.read(), re.M):
                    return r.ok
        except OSError:
            continue
    return False


def ensure_ngrok_auth(ctx) -> bool:
    ui = ctx.ui
    cli = ngrok_cli(ctx)
    if not cli:
        return False
    if ngrok_has_token(ctx):
        ui.ok("ngrok is signed in (authtoken configured; 'ngrok config check' passed)")
        ui.record("ngrok authtoken", "PASS")
        return True
    if ui.dry_run:
        ui.dry("ask for your ngrok authtoken and run: ngrok config add-authtoken ****")
        return True
    if not ui.pause("Get your ngrok authtoken", [
            "Sign in (or sign up free) at ngrok.com with the team member's account that will run the host.",
            "Open the link below and click 'Copy' next to 'Your Authtoken'.",
            "Come back here and press Enter; you will paste it (it stays hidden)."], NGROK_TOKEN):
        ui.record("ngrok authtoken", "SKIP", "needs a human; re-run without --yes")
        return False
    token = ui.ask_text("Paste your ngrok authtoken", secret=True)
    r = do(ui, [cli, "config", "add-authtoken", token], stream=False, describe="ngrok config add-authtoken ****")
    if r.ok and ngrok_has_token(ctx):
        ui.ok("ngrok authtoken saved; 'ngrok config check' passed")
        ui.record("ngrok authtoken", "PASS")
        return True
    ui.fail("ngrok did not accept the token.")
    ui.fix("Copy the token again from %s and re-run SARLink-Setup." % NGROK_TOKEN)
    ui.record("ngrok authtoken", "FAIL")
    return False
