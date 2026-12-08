"""
security.py - authentication and authorization (Week 11).

  * Users log in with username/password and get a signed JWT (token-based auth).
  * require_role("Admin") etc. checks RBAC on every protected endpoint and writes
    a "denied" row to the audit log when it refuses.
  * Phone nodes authenticate with a per-node credential (X-Node-Id + X-Node-Key),
    issued once by the private admin app and individually revocable.
"""
import hashlib
import hmac
import secrets
from datetime import timedelta

import bcrypt
import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db, utcnow
from .errors import ApiError
from .models import Node, User
from .services import audit

ALGO = "HS256"


# --- passwords -------------------------------------------------------------
def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode(), hashed.encode())
    except ValueError:
        return False


# --- user tokens -------------------------------------------------------------
def create_token(user: User) -> str:
    s = get_settings()
    now = utcnow()
    claims = {"sub": user.username, "uid": user.id, "role": user.role,
              "iat": int(now.timestamp()), "exp": int((now + timedelta(minutes=s.jwt_ttl_minutes)).timestamp())}
    return jwt.encode(claims, s.jwt_secret, algorithm=ALGO)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, get_settings().jwt_secret, algorithms=[ALGO])
    except jwt.PyJWTError:
        raise ApiError(401, "invalid or expired token")


def client_ip(request: Request) -> str:
    """Behind ngrok every request comes from 127.0.0.1, so the real client is in X-Forwarded-For."""
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "?"


class CurrentUser:
    def __init__(self, uid: int, username: str, role: str):
        self.id, self.username, self.role = uid, username, role


# Declared as a security scheme so Swagger UI (admin app /docs) shows an "Authorize" button.
bearer = HTTPBearer(auto_error=False, description="Paste the accessToken from /auth/login")


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> CurrentUser:
    if creds is None or creds.scheme.lower() != "bearer":
        raise ApiError(401, "missing bearer token")
    claims = decode_token(creds.credentials)
    return CurrentUser(claims["uid"], claims["sub"], claims["role"])


def require_role(*roles: str):
    """RBAC dependency: Depends(require_role("Admin")) on a route."""
    def checker(request: Request, user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if user.role not in roles:
            audit.write(user.username, f"{request.method} {request.url.path}", "denied",
                        client_ip(request), f"role {user.role} not in {roles}")
            raise ApiError(403, f"role {user.role} cannot do this")
        return user
    return checker


ANY_USER = require_role("Operator", "Admin")
ADMIN = require_role("Admin")


# --- node credentials ---------------------------------------------------------
def new_node_secret() -> str:
    # 24 hex characters (96 bits): easy to type on a phone, never starts with "-".
    return secrets.token_hex(12)


def hash_node_secret(secret: str) -> str:
    # The secret is random and high-entropy, so a fast SHA-256 is enough
    # (unlike user passwords, which use bcrypt).
    return hashlib.sha256(secret.encode()).hexdigest()


def current_node(request: Request, db: Session = Depends(get_db)) -> Node:
    node_id = request.headers.get("x-node-id", "")
    key = request.headers.get("x-node-key", "")
    node = db.get(Node, node_id) if node_id else None
    ok = (node is not None and not node.revoked and node.credential_hash
          and hmac.compare_digest(node.credential_hash, hash_node_secret(key)))
    if not ok:
        audit.write(node_id or "unknown-node", "ingest", "denied", client_ip(request), "bad or revoked node credential")
        raise ApiError(401, "invalid node credential")
    return node
