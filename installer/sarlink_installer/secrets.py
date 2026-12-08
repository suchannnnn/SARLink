"""Secret generation, Mosquitto password hashes, and SARLINK-SECRETS.txt.

The Mosquitto password file is produced here in pure Python in exactly the format
`mosquitto_passwd -b` writes for Mosquitto 2.0 ($7$ = PBKDF2-SHA512, 101 rounds,
12-byte salt), for the same users make_passwd.sh creates: fastapi-service and
NODE-03 .. NODE-10. No Docker or mosquitto_passwd is needed.
"""
from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import hmac
import os
import secrets as _secrets

SERVICE_USER = "fastapi-service"
BOT_USERS = ["NODE-%02d" % i for i in range(3, 11)]

# Values copied from the repo's .env.example files / docker-compose defaults.
PLACEHOLDERS = {"root-change-me", "sarlink-change-me", "sarlink", "paste-a-long-random-string-here",
                "change-me-service", "change-me-bot", "change-me", "100.x.y.z", ""}


def token(nbytes: int = 24) -> str:
    """URL-safe random secret (letters, digits, - and _)."""
    return _secrets.token_urlsafe(nbytes)


def is_placeholder(value) -> bool:
    return value is None or str(value).strip() in PLACEHOLDERS


# ------------------------------------------------------------------ mosquitto passwd
def mosquitto_hash(password: str, iterations: int = 101) -> str:
    salt = os.urandom(12)
    digest = hashlib.pbkdf2_hmac("sha512", password.encode("utf-8"), salt, iterations, 64)
    return "$7$%d$%s$%s" % (iterations, base64.b64encode(salt).decode(), base64.b64encode(digest).decode())


def verify_hash(password: str, encoded: str) -> bool:
    try:
        _, kind, it, salt, digest = encoded.split("$")
        if kind != "7":
            return False
        calc = hashlib.pbkdf2_hmac("sha512", password.encode("utf-8"), base64.b64decode(salt), int(it), 64)
        return hmac.compare_digest(base64.b64encode(calc).decode(), digest)
    except (ValueError, TypeError):
        return False


def build_passwd(service_pw: str, bot_pw: str) -> str:
    lines = ["%s:%s" % (SERVICE_USER, mosquitto_hash(service_pw))]
    lines += ["%s:%s" % (u, mosquitto_hash(bot_pw)) for u in BOT_USERS]
    return "\n".join(lines) + "\n"


def passwd_matches(path: str, service_pw: str, bot_pw: str) -> bool:
    """True if the existing passwd file has every user and the passwords verify."""
    if not os.path.exists(path):
        return False
    entries = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if ":" in line:
                u, h = line.strip().split(":", 1)
                entries[u] = h
    if not verify_hash(service_pw, entries.get(SERVICE_USER, "")):
        return False
    return all(verify_hash(bot_pw, entries.get(u, "")) for u in BOT_USERS)


# ------------------------------------------------------------------ SARLINK-SECRETS.txt
HEADER = """# SARLINK-SECRETS.txt - created by SARLink-Setup on this computer.
# KEEP THIS FILE PRIVATE. It is git-ignored. Never commit it, never paste it in a group chat.
# Share a value only with the teammate who needs it (e.g. the broker bot password -> bot laptops).
# Each setup run that creates new secrets adds a dated section; the newest section wins.
"""


def append_section(ctx, title: str, values: dict, notes=()) -> None:
    """Append a dated section. Values are written to the file only - never to logs or the screen."""
    ui = ctx.ui
    path = ctx.paths.secrets_file
    if not values:
        return
    if ui.dry_run:
        ui.dry("save %d secret(s) to SARLINK-SECRETS.txt (%s)" % (len(values), ", ".join(values)))
        return
    new = not os.path.exists(path)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        if new:
            f.write(HEADER)
        f.write("\n[%s  %s]\n" % (_dt.datetime.now().strftime("%Y-%m-%d %H:%M"), title))
        for n in notes:
            f.write("# %s\n" % n)
        for k, v in values.items():
            f.write("%s = %s\n" % (k, v))
    if os.name != "nt":
        os.chmod(path, 0o600)
    ui.ok("Saved %d secret(s) to SARLINK-SECRETS.txt (%s)" % (len(values), ", ".join(values)))


def read_saved(ctx) -> dict:
    out = {}
    path = ctx.paths.secrets_file
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            s = line.strip()
            if s and not s.startswith("#") and not s.startswith("[") and " = " in s:
                k, v = s.split(" = ", 1)
                out[k.strip()] = v.strip()
    for k, v in out.items():
        if not k.endswith("_username"):
            ctx.ui.add_secret(v)
    return out
