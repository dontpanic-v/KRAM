"""Lightweight in-memory rate limiter for the login endpoint.

Brute-force / credential-stuffing defense for POST /api/login. In-memory state
is fine because the app runs a single uvicorn worker (see backend/Dockerfile);
if you ever scale to multiple workers, move this to a shared store (Redis).

The client IP is read from Cloudflare's CF-Connecting-IP header. That is only
trustworthy if the origin is firewalled to accept traffic *solely* from
Cloudflare — otherwise an attacker hitting the origin directly can spoof the
header and sidestep the limit. Pair this with the origin IP allowlist.
"""

import os
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

# Tunable without a code change. Defaults: 10 attempts per IP per 5 minutes.
_WINDOW = int(os.getenv("LOGIN_RATE_WINDOW", "300"))
_MAX = int(os.getenv("LOGIN_RATE_MAX", "10"))

# ip -> deque[monotonic timestamps]. Bounded by distinct client IPs seen within
# the window; negligible at this scale.
_hits: dict[str, deque] = defaultdict(deque)


def _client_ip(request: Request) -> str:
    cf = request.headers.get("cf-connecting-ip")
    if cf:
        return cf.strip()
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit_login(request: Request) -> None:
    """FastAPI dependency: raise 429 once an IP exceeds its login budget."""
    now = time.monotonic()
    hits = _hits[_client_ip(request)]

    while hits and now - hits[0] > _WINDOW:
        hits.popleft()

    if len(hits) >= _MAX:
        retry_after = max(1, int(_WINDOW - (now - hits[0])))
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Please wait and try again.",
            headers={"Retry-After": str(retry_after)},
        )

    hits.append(now)
