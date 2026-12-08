"""Docker: daemon, permissions, compose, port conflicts, readiness.

Compose is always run from deploy/ (project name 'deploy', exactly as in the docs:
`cd deploy && docker compose up -d`). When the host uses Tailscale, the override
installer/compose/docker-compose.tailscale.yml adds the broker port on the
Tailscale IP. Nothing else is ever published.
"""
from __future__ import annotations

import getpass
import os
import subprocess
import time

from . import packages, system
from .system import do, interactive, run

PROJECT = "deploy"
CONTAINERS = ("sarlink-mysql", "sarlink-mosquitto")


class Docker:
    def __init__(self, ctx):
        self.ctx = ctx
        self.exe = packages.tool(ctx, "docker") or "docker"
        self.prefix = []          # ["sudo"] on Linux when the user is not in the docker group yet
        self.compose = None       # e.g. [docker, "compose"] or ["docker-compose"]

    def cmd(self, *args):
        return self.prefix + [self.exe] + list(args)

    # -------------------------------------------------------------- daemon
    def already_running(self) -> bool:
        """True if Docker answers right now (never starts anything, never prompts)."""
        ui = self.ctx.ui
        if run(ui, [self.exe, "info"], timeout=20).ok:
            return self._find_compose()
        if self.ctx.plat.os == "linux" and not self.ctx.plat.is_root and run(ui, ["sudo", "-n", self.exe, "info"], timeout=20).ok:
            self.prefix = ["sudo"]
            return self._find_compose()
        return False

    def ensure_running(self, wait_s: int = 240) -> bool:
        ctx, ui = self.ctx, self.ctx.ui
        r = run(ui, [self.exe, "info"], timeout=40)
        if r.ok:
            return self._find_compose()
        low = r.out.lower()
        if ctx.plat.os == "linux" and "permission denied" in low:
            ui.warn("Your user is not allowed to use Docker yet (not in the 'docker' group).")
            user = os.environ.get("SUDO_USER") or getpass.getuser()
            if ui.ask_yes_no("Add '%s' to the docker group (takes effect after you log out and back in) and "
                             "use sudo for Docker until then?" % user, default=True):
                if system.ensure_sudo(ui, ctx.plat):
                    do(ui, ["sudo", "usermod", "-aG", "docker", user], stream=False)
                    self.prefix = ["sudo"]
                    if ui.dry_run or run(ui, self.cmd("info"), timeout=40).ok:
                        ui.info("Using 'sudo docker' for this session. Log out and back in to drop sudo.")
                        return self._find_compose()
            ui.fix("Run: sudo usermod -aG docker $USER, log out and back in, then run SARLink-Setup again.")
            return False
        ui.warn("Docker is installed but the Docker engine is not running.")
        if not self._start_daemon():
            return False
        ui.info("Waiting for the Docker engine to start (up to %d s; the first start can be slow)..." % wait_s)
        if ui.dry_run:
            return self._find_compose()
        t0 = time.time()
        while time.time() - t0 < wait_s:
            if run(ui, [self.exe] + ["info"], timeout=30).ok or (self.prefix and run(ui, self.cmd("info"), timeout=30).ok):
                ui.ok("Docker engine is running")
                return self._find_compose()
            time.sleep(4)
        ui.fail("Docker did not start within %d s." % wait_s)
        self._daemon_fix()
        return False

    def _start_daemon(self) -> bool:
        ctx, ui = self.ctx, self.ctx.ui
        plat = ctx.plat
        if plat.os == "windows":
            exe = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Docker", "Docker", "Docker Desktop.exe")
            if not os.path.exists(exe):
                ui.fail("Docker Desktop was not found at %s." % exe)
                self._daemon_fix()
                return False
            ui.info("Starting Docker Desktop...")
            if ui.dry_run:
                ui.dry("start Docker Desktop")
                return True
            subprocess.Popen([exe], creationflags=0x00000008 | 0x00000200)
            ui.pause("Finish Docker Desktop's first-start screens (if any)",
                     ["Docker Desktop opens. If it asks, accept the terms and choose 'Use recommended settings'.",
                      "If it says WSL 2 is missing, let it install WSL, restart Windows, and run SARLink-Setup again.",
                      "Wait until the whale icon in the taskbar says 'Docker Desktop is running'."])
            return True
        if plat.os == "macos":
            ui.info("Starting Docker Desktop...")
            do(ui, ["open", "-a", "Docker"], stream=False)
            if not ui.dry_run:
                ui.pause("Finish Docker Desktop's first-start screens (if any)",
                         ["Docker Desktop opens. Accept the terms and allow the privileged helper if asked "
                          "(your Mac password).", "Wait until the whale icon in the menu bar stops animating."])
            return True
        if not system.ensure_sudo(ui, plat):
            return False
        r = do(ui, system.sudo_prefix(plat) + ["systemctl", "start", "docker"], stream=False)
        if not r.ok and not ui.dry_run:
            ui.fail("Could not start the docker service: %s" % r.out.strip()[-200:])
            self._daemon_fix()
            return False
        if not plat.is_root:
            if not run(ui, [self.exe, "info"], timeout=20).ok:
                self.prefix = ["sudo"]
        return True

    def _daemon_fix(self) -> None:
        os_ = self.ctx.plat.os
        if os_ == "windows":
            self.ctx.ui.fix("Open Docker Desktop from the Start menu and wait until it says it is running. If it "
                            "mentions WSL, run 'wsl --install' in an Administrator PowerShell, restart, then re-run.")
        elif os_ == "macos":
            self.ctx.ui.fix("Open Docker Desktop from Applications and wait until it is running, then re-run.")
        else:
            self.ctx.ui.fix("Run: sudo systemctl enable --now docker   then re-run SARLink-Setup.")

    def _find_compose(self) -> bool:
        ui = self.ctx.ui
        if run(ui, self.cmd("compose", "version")).ok:
            self.compose = self.cmd("compose")
            return True
        dc = system.which("docker-compose")
        if dc and run(ui, self.prefix + [dc, "version"]).ok:
            self.compose = self.prefix + [dc]
            return True
        if ui.dry_run:
            self.compose = self.cmd("compose")
            return True
        ui.fail("Docker Compose is not available ('docker compose' or 'docker-compose').")
        if self.ctx.plat.pkg == "apt":
            ui.fix("Run: sudo apt install docker-compose-v2   (or docker-compose-plugin), then re-run.")
        elif self.ctx.plat.pkg == "dnf":
            ui.fix("Run: sudo dnf install docker-compose   then re-run.")
        else:
            ui.fix("Update Docker Desktop (Compose is included), then re-run.")
        return False

    # -------------------------------------------------------------- compose
    def compose_files(self, use_tailscale: bool):
        p = self.ctx.paths
        files = ["-f", p.compose]
        if use_tailscale:
            files += ["-f", p.compose_ts]
        return files + ["--project-directory", p.deploy]

    def compose_run(self, use_tailscale: bool, *args, stream=True):
        return do(self.ctx.ui, self.compose + self.compose_files(use_tailscale) + list(args), cwd=self.ctx.paths.deploy,
                  stream=stream)

    def volume_exists(self, name: str) -> bool:
        return run(self.ctx.ui, self.cmd("volume", "inspect", "%s_%s" % (PROJECT, name))).ok

    def container_state(self, name: str):
        r = run(self.ctx.ui, self.cmd("inspect", "-f", "{{.State.Status}}", name))
        return r.out.strip() if r.ok else None

    def ours_publishing(self, port: int) -> bool:
        r = run(self.ctx.ui, self.cmd("ps", "--filter", "publish=%d" % port, "--format", "{{.Names}}"))
        return r.ok and any(n in r.out for n in CONTAINERS)

    def port_conflicts(self, ports=(3306, 1883)):
        """Ports on 127.0.0.1 taken by something that is NOT our containers."""
        bad = []
        for port in ports:
            if system.port_open("127.0.0.1", port) and not self.ours_publishing(port):
                bad.append(port)
        return bad

    def explain_port_conflict(self, port: int) -> None:
        ui, os_ = self.ctx.ui, self.ctx.plat.os
        what = {3306: "another MySQL/MariaDB (e.g. XAMPP, WAMP, MySQL80 service)",
                1883: "another MQTT broker (e.g. a local Mosquitto service)"}.get(port, "another program")
        ui.fail("Port %d on this computer is already used by %s." % (port, what))
        if os_ == "windows":
            ui.fix("Stop it: press Win+R, type services.msc, find it (MySQL80 / mosquitto), click Stop and set "
                   "Startup type to Manual; or quit XAMPP/WAMP. Then re-run. To see what uses the port: "
                   "netstat -ano | findstr :%d" % port)
        elif os_ == "macos":
            ui.fix("Find it with: lsof -nP -iTCP:%d -sTCP:LISTEN   then stop it (e.g. brew services stop mysql "
                   "or mosquitto), and re-run." % port)
        else:
            ui.fix("Find it with: sudo ss -ltnp 'sport = :%d'   then stop it (e.g. sudo systemctl disable --now "
                   "mysql / mariadb / mosquitto), and re-run." % port)
