"""Check for, and (with permission) install, the tools SARLink needs.

Each tool: detect -> version check -> ask -> install with the OS package manager
(winget / Homebrew / apt / dnf) -> re-detect. If a download is blocked or there
is no package manager, print exactly what to install manually and continue.
"""
from __future__ import annotations

import os

from . import system
from .system import Result, do, interactive, run, sudo_prefix, version_of, vstr

MANUAL = {
    "python": "https://www.python.org/downloads/  (3.11 or newer; on Windows tick 'Add python.exe to PATH')",
    "git": "https://git-scm.com/downloads",
    "docker": "https://www.docker.com/products/docker-desktop/  (Linux: https://docs.docker.com/engine/install/)",
    "tailscale": "https://tailscale.com/download",
    "ngrok": "https://ngrok.com/download",
    "brew": "https://brew.sh",
    "winget": "Microsoft Store -> 'App Installer' (gives you winget)",
}

_apt_updated = {"done": False}


# ------------------------------------------------------------------ helpers
def _winget(ctx, pkg_id: str) -> Result:
    r = do(ctx.ui, ["winget", "install", "-e", "--id", pkg_id, "--accept-source-agreements",
                    "--accept-package-agreements", "--disable-interactivity"])
    if not r.ok and ("already installed" in r.out.lower() or "no available upgrade" in r.out.lower()):
        return Result(0, r.out)
    return r


def _brew(ctx, args) -> Result:
    brew = system.brew_path()
    if not brew:
        return Result(127, "Homebrew not installed")
    return do(ctx.ui, [brew, "install"] + list(args))


def _apt(ctx, pkgs) -> Result:
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    pre = sudo_prefix(ctx.plat)
    if not _apt_updated["done"]:
        do(ctx.ui, pre + ["apt-get", "update"], env=env)
        _apt_updated["done"] = True
    return do(ctx.ui, pre + ["apt-get", "install", "-y"] + list(pkgs), env=env)


def _dnf(ctx, pkgs) -> Result:
    return do(ctx.ui, sudo_prefix(ctx.plat) + ["dnf", "install", "-y"] + list(pkgs))


def apt_has(ctx, pkg: str) -> bool:
    r = run(ctx.ui, ["apt-cache", "policy", pkg])
    return r.ok and "Candidate:" in r.out and "Candidate: (none)" not in r.out


def _after_install(ctx) -> None:
    system.refresh_path(ctx.plat)


def _ask_install(ctx, label: str, why: str) -> bool:
    if not ctx.online:
        ctx.ui.warn("%s is missing and there is no internet connection, so it cannot be downloaded now." % label)
        return False
    if ctx.plat.pkg is None:
        return False
    return ctx.ui.ask_yes_no("Install %s now? (%s)" % (label, why), default=True)


def _manual(ctx, key: str, label: str, record: bool = True) -> None:
    ctx.ui.fail("%s is not installed." % label)
    ctx.ui.fix("Install it manually from: %s  - then run SARLink-Setup again (finished steps are skipped)." % MANUAL[key])
    if record:
        ctx.ui.record(label, "FAIL", "install manually: " + MANUAL[key].split()[0])


def ensure_package_manager(ctx) -> bool:
    """macOS without Homebrew: offer the official Homebrew installer. Windows without winget: explain."""
    if ctx.plat.pkg:
        return True
    ui = ctx.ui
    if ctx.plat.os == "macos":
        ui.warn("Homebrew (the macOS package manager) is not installed.")
        if ctx.online and ui.ask_yes_no("Install Homebrew now? It will ask for your Mac password.", default=True):
            code = interactive(ui, ["/bin/bash", "-c",
                                    '/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"'])
            system.refresh_path(ctx.plat)
            ctx.plat.pkg = "brew" if system.brew_path() else None
            if code == 0 and ctx.plat.pkg:
                ui.ok("Homebrew installed")
                return True
        ui.fix("Install Homebrew from %s, then run SARLink-Setup again." % MANUAL["brew"])
        return False
    if ctx.plat.os == "windows":
        ui.warn("winget is not available, so tools cannot be installed automatically.")
        ui.fix("Install 'App Installer' from the Microsoft Store (it provides winget), or install each tool "
               "from the links shown below.")
        return False
    ui.warn("No supported package manager (apt or dnf) found. Missing tools must be installed manually.")
    return False


# ------------------------------------------------------------------ Python
PY_CHECK = "import sys, venv, ensurepip; print('%d.%d.%d' % sys.version_info[:3])"


def _python_candidates(plat):
    c = []
    if plat.os == "windows":
        for v in ("3.13", "3.12", "3.11"):
            c.append(["py", "-" + v])
        la = os.environ.get("LOCALAPPDATA", "")
        for v in ("313", "312", "311"):
            c.append([os.path.join(la, "Programs", "Python", "Python" + v, "python.exe")])
        c += [["python"], ["python3"]]
    else:
        for v in ("3.13", "3.12", "3.11"):
            c += [["python" + v], ["/opt/homebrew/bin/python" + v], ["/usr/local/bin/python" + v]]
        c += [["python3"]]
    return c


def find_python(ctx, need=(3, 11)):
    """Return (cmd_list, version_tuple, venv_ok) for the best Python >= need, else (None, best_seen, False)."""
    best_seen = None
    for cand in _python_candidates(ctx.plat):
        exe = cand[0]
        if os.path.isabs(exe) and not os.path.exists(exe):
            continue
        if not os.path.isabs(exe) and not system.which(exe):
            continue
        r = run(ctx.ui, cand + ["-c", "import sys; print('%d.%d.%d' % sys.version_info[:3])"], timeout=20)
        if not r.ok or not r.out.strip()[:1].isdigit():
            continue  # e.g. the Windows Store 'python' stub
        v = tuple(int(x) for x in r.out.strip().splitlines()[-1].split("."))
        if best_seen is None or v > best_seen:
            best_seen = v
        if v >= need:
            venv_ok = run(ctx.ui, cand + ["-c", PY_CHECK], timeout=20).ok
            return cand, v, venv_ok
    return None, best_seen, False


def ensure_python(ctx):
    ui = ctx.ui
    cmd, v, venv_ok = find_python(ctx)
    if cmd and venv_ok:
        ui.ok("Python %s found (%s)" % (vstr(v), " ".join(cmd)))
        ui.record("Python 3.11+", "PASS", vstr(v))
        return cmd
    plat = ctx.plat
    if cmd and not venv_ok:
        # Debian/Ubuntu ship venv/ensurepip separately
        ui.warn("Python %s is installed but its 'venv' module is missing." % vstr(v))
        pkg = "python%d.%d-venv" % (v[0], v[1])
        if plat.pkg == "apt" and _ask_install(ctx, pkg, "needed to create virtual environments"):
            if system.ensure_sudo(ui, plat):
                r = _apt(ctx, [pkg] if apt_has(ctx, pkg) else ["python3-venv"])
                if r.ok or ui.dry_run:
                    ui.ok("venv support installed")
                    ui.record("Python 3.11+", "PASS", vstr(v))
                    return cmd
        _manual(ctx, "python", "Python venv support")
        return None
    ui.warn("Python 3.11 or newer was not found%s." % (" (found %s)" % vstr(v) if v else ""))
    if not _ask_install(ctx, "Python 3.12", "SARLink's backend and nodes need Python 3.11+"):
        _manual(ctx, "python", "Python 3.11+")
        return None
    r = Result(1, "")
    if plat.pkg == "winget":
        r = _winget(ctx, "Python.Python.3.12")
    elif plat.pkg == "brew":
        r = _brew(ctx, ["python@3.12"])
    elif plat.pkg == "apt" and system.ensure_sudo(ui, plat):
        if apt_has(ctx, "python3.12"):
            r = _apt(ctx, ["python3.12", "python3.12-venv"])
        elif apt_has(ctx, "python3.11"):
            r = _apt(ctx, ["python3.11", "python3.11-venv"])
        else:
            r = _apt(ctx, ["python3", "python3-venv"])
    elif plat.pkg == "dnf" and system.ensure_sudo(ui, plat):
        r = _dnf(ctx, ["python3"])
    _after_install(ctx)
    if ui.dry_run:
        ui.record("Python 3.11+", "SKIP", "dry run")
        return ["python3"]
    cmd, v, venv_ok = find_python(ctx)
    if cmd and venv_ok:
        ui.ok("Python %s installed" % vstr(v))
        ui.record("Python 3.11+", "PASS", vstr(v) + " (installed)")
        return cmd
    if not r.ok:
        ui.fail("The Python install did not finish (exit %s)." % r.code)
    if plat.os == "windows":
        ui.fix("If Python was just installed, close this window and run SARLink-Setup again so Windows "
               "picks up the new PATH.")
    _manual(ctx, "python", "Python 3.11+")
    return None


# ------------------------------------------------------------------ generic tools
def _tool_path(ctx, name: str):
    """Locate a tool, including places that are not on PATH right after installation."""
    p = system.which(name)
    if p:
        return p
    plat = ctx.plat
    candidates = []
    if plat.os == "windows":
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        la = os.environ.get("LOCALAPPDATA", "")
        candidates = {"tailscale": [os.path.join(pf, "Tailscale", "tailscale.exe")],
                      "docker": [os.path.join(pf, "Docker", "Docker", "resources", "bin", "docker.exe")],
                      "git": [os.path.join(pf, "Git", "cmd", "git.exe")],
                      "ngrok": [os.path.join(la, "Microsoft", "WinGet", "Links", "ngrok.exe")]}.get(name, [])
    elif plat.os == "macos":
        candidates = {"tailscale": ["/Applications/Tailscale.app/Contents/MacOS/Tailscale"],
                      "docker": ["/Applications/Docker.app/Contents/Resources/bin/docker", "/usr/local/bin/docker"]
                      }.get(name, []) + ["/opt/homebrew/bin/" + name, "/usr/local/bin/" + name]
    else:
        candidates = ["/snap/bin/" + name, "/usr/local/bin/" + name]
    for c in candidates:
        if os.path.exists(c):
            return c
    return None


def tool(ctx, name: str):
    return _tool_path(ctx, name)


def _detect(ctx, name: str):
    p = _tool_path(ctx, name)
    if not p:
        return None, None
    args = {"git": ["--version"], "docker": ["--version"], "tailscale": ["version"], "ngrok": ["version"]}[name]
    return p, version_of(ctx.ui, [p] + args)


LABELS = {"git": "Git", "docker": "Docker", "tailscale": "Tailscale", "ngrok": "ngrok"}
# ngrok: free accounts are refused by agents older than 3.28 (ERR_NGROK_121).
MINIMUM = {"git": (2, 0), "docker": (20, 10), "tailscale": (1, 40), "ngrok": (3, 28)}
WHY = {"git": "used to pull team updates", "docker": "runs MySQL and the MQTT broker on the host",
       "tailscale": "private network between the host and bot laptops",
       "ngrok": "public HTTPS address for phones and outside dashboards (port 8000 only)"}


def ensure_tool(ctx, name: str, required: bool = True):
    ui = ctx.ui
    label = LABELS[name]
    path, v = _detect(ctx, name)
    if path and v and v >= MINIMUM[name]:
        ui.ok("%s %s found" % (label, vstr(v)))
        ui.record(label, "PASS", vstr(v))
        return path
    if path and v:
        ui.warn("%s %s is older than %s." % (label, vstr(v), vstr(MINIMUM[name])))
        if _upgrade(ctx, name, path):
            path2, v2 = _detect(ctx, name)
            if path2 and v2 and v2 >= MINIMUM[name]:
                ui.ok("%s updated to %s" % (label, vstr(v2)))
                ui.record(label, "PASS", "%s (updated)" % vstr(v2))
                return path2
            if not ui.dry_run:
                ui.warn("%s is still %s after updating%s." % (label, vstr(v2), (" (found at %s)" % path2) if path2 else ""))
                ui.fix("An older copy may be found first on PATH. Windows: run 'where %s' and delete the old copy; "
                       "macOS/Linux: run 'which -a %s'. Then re-run SARLink-Setup." % (name, name))
                ui.record(label, "FAIL" if required else "WARN", "still %s; need %s+" % (vstr(v2), vstr(MINIMUM[name])))
                return None if required else path2
            return path
    if not _ask_install(ctx, label, WHY[name]):
        if required:
            _manual(ctx, name, label)
        else:
            ui.warn("%s not installed - continuing without it." % label)
            ui.record(label, "SKIP", "not installed")
        return None
    r = _install(ctx, name)
    _after_install(ctx)
    if ui.dry_run:
        ui.record(label, "SKIP", "dry run")
        return name
    path, v = _detect(ctx, name)
    if path:
        ui.ok("%s %s installed" % (label, vstr(v)))
        ui.record(label, "PASS", "%s (installed)" % vstr(v))
        return path
    ui.fail("%s install did not finish (exit %s)." % (label, r.code))
    if ctx.plat.os == "windows":
        ui.fix("If the installer finished, close this window and run SARLink-Setup again (Windows needs a "
               "new window to see newly installed programs).")
    if required:
        _manual(ctx, name, label)
    else:
        ui.record(label, "WARN", "install failed")
    return None


def _upgrade(ctx, name: str, path: str) -> bool:
    """Update an outdated tool in place. Returns True if an update command ran."""
    ui, plat = ctx.ui, ctx.plat
    if not ctx.online or not ui.ask_yes_no("Update %s now?" % LABELS[name], default=True):
        return False
    if name == "ngrok":
        r = do(ui, [path, "update"])          # ngrok's own updater works for every install method
        if r.ok or ui.dry_run:
            return True
    if plat.pkg == "winget":
        ids = {"git": "Git.Git", "docker": "Docker.DockerDesktop", "tailscale": "Tailscale.Tailscale", "ngrok": "Ngrok.Ngrok"}
        do(ui, ["winget", "upgrade", "-e", "--id", ids[name], "--accept-source-agreements",
                "--accept-package-agreements", "--disable-interactivity"])
    elif plat.pkg == "brew":
        do(ui, [system.brew_path(), "upgrade"] + {"git": ["git"], "docker": ["--cask", "docker-desktop"],
                                                   "tailscale": ["--cask", "tailscale-app"], "ngrok": ["--cask", "ngrok"]}[name])
    elif plat.pkg in ("apt", "dnf") and system.ensure_sudo(ui, plat):
        if name == "ngrok" and system.which("snap"):
            do(ui, sudo_prefix(plat) + ["snap", "refresh", "ngrok"])
        else:
            pkg = {"git": "git", "docker": "docker.io" if plat.pkg == "apt" else "moby-engine",
                   "tailscale": "tailscale", "ngrok": "ngrok"}[name]
            if plat.pkg == "apt":
                _apt(ctx, ["--only-upgrade", pkg])
            else:
                do(ui, sudo_prefix(plat) + ["dnf", "upgrade", "-y", pkg])
    _after_install(ctx)
    return True


def _install(ctx, name: str) -> Result:
    plat, ui = ctx.plat, ctx.ui
    if plat.pkg == "winget":
        ids = {"git": "Git.Git", "docker": "Docker.DockerDesktop", "tailscale": "Tailscale.Tailscale", "ngrok": "Ngrok.Ngrok"}
        if name == "docker":
            ui.info("Docker Desktop needs WSL 2. Windows may ask for permission and a restart.")
        return _winget(ctx, ids[name])
    if plat.pkg == "brew":
        args = {"git": [["git"]], "docker": [["--cask", "docker-desktop"], ["--cask", "docker"]],
                "tailscale": [["--cask", "tailscale-app"], ["--cask", "tailscale"]],
                "ngrok": [["--cask", "ngrok"], ["ngrok/ngrok/ngrok"]]}[name]
        r = Result(1, "")
        for a in args:
            r = _brew(ctx, a)
            if r.ok:
                break
        return r
    if not system.ensure_sudo(ui, plat):
        return Result(1, "sudo refused")
    if plat.pkg == "apt":
        if name == "git":
            return _apt(ctx, ["git"])
        if name == "docker":
            for compose in ("docker-compose-v2", "docker-compose-plugin", "docker-compose"):
                if apt_has(ctx, compose):
                    r = _apt(ctx, ["docker.io", compose])
                    break
            else:
                r = _apt(ctx, ["docker.io"])
            do(ui, sudo_prefix(plat) + ["systemctl", "enable", "--now", "docker"])
            return r
        if name == "tailscale":
            if apt_has(ctx, "tailscale"):
                r = _apt(ctx, ["tailscale"])
            else:
                r = _official_tailscale_script(ctx)
            do(ui, sudo_prefix(plat) + ["systemctl", "enable", "--now", "tailscaled"])
            return r
        if name == "ngrok":
            return _ngrok_linux(ctx)
    if plat.pkg == "dnf":
        if name == "git":
            return _dnf(ctx, ["git"])
        if name == "docker":
            r = _dnf(ctx, ["moby-engine", "docker-compose"])
            do(ui, sudo_prefix(plat) + ["systemctl", "enable", "--now", "docker"])
            return r
        if name == "tailscale":
            r = _dnf(ctx, ["tailscale"])
            if not r.ok:
                r = _official_tailscale_script(ctx)
            do(ui, sudo_prefix(plat) + ["systemctl", "enable", "--now", "tailscaled"])
            return r
        if name == "ngrok":
            return _ngrok_linux(ctx)
    return Result(1, "no package manager")


def _official_tailscale_script(ctx) -> Result:
    ui = ctx.ui
    ui.info("Tailscale is not in your distribution's default repositories.")
    if not ui.ask_yes_no("Use Tailscale's official installer (https://tailscale.com/install.sh)? It adds "
                         "Tailscale's package repository and installs with your package manager.", default=True):
        return Result(1, "declined")
    return do(ui, ["sh", "-c", "curl -fsSL https://tailscale.com/install.sh | sh"],
              describe="curl -fsSL https://tailscale.com/install.sh | sh")


def _ngrok_linux(ctx) -> Result:
    ui, plat = ctx.ui, ctx.plat
    if system.which("snap"):
        return do(ui, sudo_prefix(plat) + ["snap", "install", "ngrok"])
    if plat.pkg == "apt":
        ui.info("Installing ngrok from ngrok's official apt repository (as in ngrok's Linux instructions).")
        script = ("curl -sSL https://ngrok-agent.s3.amazonaws.com/ngrok.asc | sudo tee /etc/apt/trusted.gpg.d/ngrok.asc >/dev/null"
                  " && echo 'deb https://ngrok-agent.s3.amazonaws.com bookworm main' | sudo tee /etc/apt/sources.list.d/ngrok.list"
                  " && sudo apt-get update && sudo apt-get install -y ngrok")
        if plat.is_root:
            script = script.replace("sudo ", "")
        return do(ui, ["sh", "-c", script], describe="add ngrok apt repository and install ngrok")
    return Result(1, "no snap/apt")
