"""
services/audit.py - append-only audit trail (Week 11).

Records logins, permission denials, and credential changes. There is no update
or delete function on purpose: the log is immutable from the application.
"""
import logging

from ..db import session_scope
from ..models import AuditLog

log = logging.getLogger("sarlink.audit")


def write(actor: str, action: str, outcome: str, ip: str = "", detail: str = "") -> None:
    log.info("AUDIT %s %s %s %s %s", actor, action, outcome, ip, detail)
    try:
        with session_scope() as s:
            s.add(AuditLog(actor=actor[:64], action=action[:64], outcome=outcome, ip=ip[:64], detail=detail))
    except Exception:  # auditing must never break the request it is auditing
        log.exception("audit write failed")
