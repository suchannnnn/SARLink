"""Operating-system detection and command execution.

run()  read-only commands (version checks, status). Always executes, even in --dry-run.
do()   commands that CHANGE something (installs, docker up, file deletes).
       In --dry-run they are printed, not executed.
Commands are always lists, never shell strings, so paths with spaces are safe.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import urllib.request


class Platform:
    def __init__(self):
        s = platform.system().lower()
        self.os = {"windows": "windows", "darwin": "macos", "linux": "linux"}.get(s, s)
        m = platform.machine().lower()
        self.arch = {"amd64": "x86_64", "x86_64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}.get(m, m)
        self.distro_id = ""
        self.distro_like = ""
        self.distro_version = ""
        self.pretty = platform.platform()
        if self.os == "linux":
            info = _os_release()
            self.distro_id = info.get("ID", "").lower()
            self.distro_like = info.get("ID_LIKE", "").lower()
            self.distro_version = info.get("VERSION_ID", "")
            self.pretty = info.get("PRETTY_NAME", self.pretty)
        elif self.os == "macos":
            self.pretty = "macOS %s (%s)" % (platform.mac_ver()[0], "Apple Silicon" if self.arch == "arm64" else "Intel")
        elif self.os == "windows":
            self.pretty = "Windows %s (%s)" % (platform.release(), platform.version())
        self.pkg = self._package_manager()
        self.is_root = (os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0)

    @property
    def is_debian_like(self) -> bool:
        return self.distro_id in ("debian", "ubuntu", "linuxmint", "pop") or "debian" in self.distro_like or "ubuntu" in self.distro_like

    @property
    def is_fedora_like(self) -> bool:
        return self.distro_id in ("fedora", "rhel", "centos", "rocky", "almalinux") or "fedora" in self.distro_like or "rhel" in self.distro_like

    def _package_manager(self):
        if self.os == "windows":
            return "winget" if which("winget") else None
        if self.os == "macos":
            return "brew" if brew_path() else None
        if self.os == "linux":
            if which("apt-get") and self.is_debian_like:
                return "apt"
            if which("dnf"):
                return "dnf"
            if which("apt-get"):
                return "apt"
        return None

    def describe(self) -> str:
        return "%s, %s, package manager: %s" % (self.pretty, self.arch, self.pkg or "none found")


def _os_release() -> dict:
    out = {}
    for path in ("/etc/os-release", "/usr/lib/os-release"):
        if os.path.exists(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    if "=" in line:
                        k, v = line.rstrip("\n").split("=", 1)
                        out[k] = v.strip().strip('"')
            break
    return out


def which(name: str):
    return shutil.which(name)


def brew_path():
    for p in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew"):
        if os.path.exists(p):
            return p
    return which("brew")


# --------------------------------------------------------------------- running
class Result:
    def __init__(self, code: int, out: str):
        self.code, self.out = code, out

    @property
    def ok(self) -> bool:
        return self.code == 0


def _fmt(cmd) -> str:
    return " ".join('"%s"' % c if (" " in str(c)) else str(c) for c in cmd)


def run(ui, cmd, cwd=None, env=None, timeout=None, quiet=True) -> Result:
    """Read-only command: always runs. Output is captured and logged (redacted)."""
    ui.log("RUN %s%s" % (_fmt(cmd), (" (in %s)" % cwd) if cwd else ""))
    try:
        p = subprocess.run(list(map(str, cmd)), cwd=cwd, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=timeout, **_no_window())
        out = p.stdout.decode("utf-8", errors="replace")
        ui.log(out[-4000:])
        return Result(p.returncode, out)
    except FileNotFoundError:
        ui.log("  (not found)")
        return Result(127, "command not found: %s" % cmd[0])
    except subprocess.TimeoutExpired:
        ui.log("  (timed out)")
        return Result(124, "timed out after %ss" % timeout)
    except OSError as e:
        ui.log("  (os error %s)" % e)
        return Result(126, str(e))


def do(ui, cmd, cwd=None, env=None, timeout=None, stream=True, describe=None) -> Result:
    """Command that changes the system. Printed (not run) in --dry-run.
    stream=True shows the output live (installs, docker pulls) and also logs it."""
    label = describe or _fmt(cmd)
    if ui.dry_run:
        ui.dry("run: %s" % ui.redact(label))
        return Result(0, "")
    ui.log("DO %s%s" % (_fmt(cmd), (" (in %s)" % cwd) if cwd else ""))
    if not stream:
        return run(ui, cmd, cwd=cwd, env=env, timeout=timeout)
    try:
        p = subprocess.Popen(list(map(str, cmd)), cwd=cwd, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, stdin=None)
        buf = []
        for raw in iter(p.stdout.readline, b""):
            line = raw.decode("utf-8", errors="replace").rstrip()
            buf.append(line)
            ui.log("  | " + line)
            print("      " + ui.redact(line)[:160])
        p.wait(timeout=timeout)
        return Result(p.returncode, "\n".join(buf))
    except FileNotFoundError:
        return Result(127, "command not found: %s" % cmd[0])
    except subprocess.TimeoutExpired:
        p.kill()
        return Result(124, "timed out")


def interactive(ui, cmd, cwd=None) -> int:
    """Run a command attached to the terminal (sudo password prompts, 'tailscale up' login)."""
    if ui.dry_run:
        ui.dry("run interactively: %s" % _fmt(cmd))
        return 0
    ui.log("INTERACTIVE %s" % _fmt(cmd))
    try:
        return subprocess.call(list(map(str, cmd)), cwd=cwd)
    except FileNotFoundError:
        return 127


def _no_window() -> dict:
    if os.name == "nt":
        return {"creationflags": 0x08000000}  # CREATE_NO_WINDOW
    return {}


def sudo_prefix(plat: Platform):
    """Prefix for commands that need root on Linux/macOS (empty if already root)."""
    if plat.os == "windows" or plat.is_root:
        return []
    return ["sudo"]


def ensure_sudo(ui, plat: Platform) -> bool:
    """Ask for the sudo password once, up front, with an explanation."""
    if plat.os == "windows" or plat.is_root or ui.dry_run:
        return True
    if run(ui, ["sudo", "-n", "true"]).ok:
        return True
    ui.info("Administrator rights are needed for this step. Enter YOUR computer password when 'sudo' asks.")
    return interactive(ui, ["sudo", "-v"]) == 0


def version_of(ui, cmd):
    """Run `cmd` and return the first x.y[.z] version found, as a tuple, or None."""
    r = run(ui, cmd, timeout=30)
    if not r.ok:
        return None
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", r.out)
    if not m:
        return None
    return tuple(int(x) for x in m.groups() if x is not None)


def vstr(v) -> str:
    return ".".join(str(x) for x in v) if v else "?"


# --------------------------------------------------------------------- network
def internet_ok(timeout: float = 6.0) -> bool:
    """True if PyPI answers (honours HTTPS_PROXY like pip does)."""
    try:
        req = urllib.request.Request("https://pypi.org/simple/pip/", method="HEAD")
        urllib.request.urlopen(req, timeout=timeout)
        return True
    except Exception:
        return False


def port_open(host: str, port: int, timeout: float = 1.5) -> bool:
    """True if something accepts TCP connections on host:port."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def lan_ip():
    """Best guess of this machine's LAN address (no packets are sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        return None if ip.startswith("127.") or ip.startswith("100.") else ip
    except OSError:
        return None
    finally:
        s.close()


def http_get(url: str, timeout: float = 5.0, headers=None):
    """(status, body) or (None, error) - never raises."""
    import urllib.error
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")
    except Exception as e:  # noqa: BLE001
        return None, str(e)


def http_post_json(url: str, payload: dict, timeout: float = 5.0):
    import json
    import urllib.error
    data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")
    except Exception as e:  # noqa: BLE001
        return None, str(e)


# --------------------------------------------------------------------- PATH
def refresh_path(plat: Platform) -> None:
    """After an install, make new programs visible to THIS process without a new terminal."""
    extra = []
    if plat.os == "windows":
        try:
            import winreg
            parts = []
            for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                              (winreg.HKEY_CURRENT_USER, r"Environment")):
                try:
                    with winreg.OpenKey(root, key) as k:
                        val, _ = winreg.QueryValueEx(k, "Path")
                        parts.append(os.path.expandvars(val))
                except OSError:
                    pass
            if parts:
                os.environ["PATH"] = ";".join(parts) + ";" + os.environ.get("PATH", "")
        except ImportError:
            pass
        la = os.environ.get("LOCALAPPDATA", "")
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        extra = [os.path.join(la, "Microsoft", "WinGet", "Links"), os.path.join(pf, "Docker", "Docker", "resources", "bin"),
                 os.path.join(pf, "Tailscale"), os.path.join(pf, "Git", "cmd")]
    elif plat.os == "macos":
        extra = ["/opt/homebrew/bin", "/usr/local/bin", "/Applications/Docker.app/Contents/Resources/bin"]
    else:
        extra = ["/usr/local/bin", "/snap/bin"]
    path = os.environ.get("PATH", "")
    for p in extra:
        if p and os.path.isdir(p) and p not in path.split(os.pathsep):
            path = path + os.pathsep + p
    os.environ["PATH"] = path


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))
