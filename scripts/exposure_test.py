"""
exposure_test.py - prove the private core is NOT reachable from the public side
(report section 6.5, "access model" tests).

Run it from a device OUTSIDE the team network - e.g. a laptop tethered to a
phone on mobile data, with Tailscale turned OFF:

    python scripts/exposure_test.py --public https://<your>.ngrok-free.app \
        --host-ip 100.x.y.z --host-ip 192.168.1.20 --host-ip <public IP if known>

Then (optional) run it again from a tailnet device with --admin to show the
admin app DOES answer there:
    python scripts/exposure_test.py --public https://... --admin http://100.x.y.z:8001 \
        --admin-user admin --admin-password <pw>

Expected from outside: every TCP probe "closed/filtered", /admin/v1/health 404
through the tunnel, protected API 401 without a token, Swagger 404.
"""
import argparse
import socket
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
PORTS = {1883: "MQTT broker", 3306: "MySQL", 8001: "Admin app", 8000: "Public app (direct, bypassing ngrok)"}
rows: list[tuple[str, str, str, bool]] = []


def check(name: str, expected: str, actual: str, ok: bool) -> None:
    rows.append((name, expected, actual, ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: expected {expected}, got {actual}")


def tcp_open(ip: str, port: int) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=3):
            return True
    except OSError:
        return False


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--public", required=True, help="the ngrok https URL")
    ap.add_argument("--host-ip", action="append", default=[], help="host addresses to probe (repeatable)")
    ap.add_argument("--admin", help="admin app URL over Tailscale, e.g. http://100.x.y.z:8001")
    ap.add_argument("--admin-user", default="admin")
    ap.add_argument("--admin-password")
    a = ap.parse_args()

    pub = a.public.rstrip("/")
    with httpx.Client(timeout=10, follow_redirects=False, headers={"ngrok-skip-browser-warning": "1"}) as c:
        r = c.get(pub + "/")
        check("Public dashboard over HTTPS", "200 on https://", f"{r.status_code} on {r.url.scheme}://",
              r.status_code == 200 and r.url.scheme == "https")
        r = c.get(pub + "/admin/v1/health")
        check("Admin route through the tunnel", "404", str(r.status_code), r.status_code == 404)
        r = c.get(pub + "/api/v1/nodes")
        check("Protected API without token", "401", str(r.status_code), r.status_code == 401)
        r = c.get(pub + "/docs")
        check("Swagger UI on the public edge", "404", str(r.status_code), r.status_code == 404)

    for ip in a.host_ip:
        for port, what in PORTS.items():
            is_open = tcp_open(ip, port)
            check(f"{what} at {ip}:{port}", "closed/filtered", "OPEN" if is_open else "closed/filtered", not is_open)

    if a.admin:
        with httpx.Client(timeout=10) as c:
            tok = c.post(a.admin.rstrip("/") + "/admin/v1/auth/login",
                         json={"username": a.admin_user, "password": a.admin_password}).json().get("accessToken")
            r = c.get(a.admin.rstrip("/") + "/admin/v1/health", headers={"Authorization": f"Bearer {tok}"})
            check("Admin health over Tailscale with Admin token", "200", str(r.status_code), r.status_code == 200)
            if r.status_code == 200:
                t = r.json().get("tunnel", {})
                check("Exactly one tunnel, to port 8000", "1 tunnel -> :8000",
                      f"{t.get('count')} tunnel(s), onlyPort8000={t.get('onlyPort8000')}",
                      t.get("count") == 1 and t.get("onlyPort8000") is True)

    out = ROOT / "evidence"
    out.mkdir(exist_ok=True)
    path = out / f"exposure-test-{datetime.now():%Y%m%d-%H%M%S}.md"
    lines = [f"# SARLink exposure test - {datetime.now():%Y-%m-%d %H:%M:%S}", "", f"Public URL: `{pub}`", "",
             "| Result | Check | Expected | Actual |", "|---|---|---|---|"]
    lines += [f"| {'PASS' if ok else '**FAIL**'} | {n} | {e} | {v} |" for n, e, v, ok in rows]
    lines += ["", f"**{sum(r[3] for r in rows)}/{len(rows)} passed**"]
    path.write_text("\n".join(lines))
    print(f"\nevidence saved to {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
