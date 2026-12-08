"""
ratelimit.py - a small in-memory sliding-window rate limiter (Week 11).

Usage in a router:
    @router.post("/login", dependencies=[Depends(limit("login", 10))])

Keyed by client IP (from X-Forwarded-For, because ngrok forwards from localhost)
or by node ID for ingest. Fine for one server process; production would use Redis.
"""
import time
from collections import defaultdict, deque

from fastapi import Request

from .errors import ApiError
from .security import client_ip

_hits: dict[str, deque] = defaultdict(deque)


def limit(bucket: str, per_minute: int, by_node: bool = False):
    def dep(request: Request):
        who = request.headers.get("x-node-id", "") if by_node else client_ip(request)
        key = f"{bucket}:{who}"
        now = time.monotonic()
        q = _hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= per_minute:
            raise ApiError(429, f"rate limit: {per_minute} requests per minute for {bucket}")
        q.append(now)
    return dep


def reset() -> None:
    _hits.clear()
