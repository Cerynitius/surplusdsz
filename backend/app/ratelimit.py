"""Small in-memory limiter for login / registration (one API process, see surplus-api.service)."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

_lock = threading.Lock()
_hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)

# (what, key kind) -> (max events, window seconds)
LIMITS = {
    ("login_fail", "email"): (8, 900),      # guessing one account's password
    ("login_fail", "ip"): (30, 900),
    ("login", "ip"): (60, 60),              # RSA + bcrypt per attempt: CPU
    ("register", "ip"): (10, 3600),
    ("register_fail", "ip"): (20, 3600),    # guessing invite codes
}


def client_ip(request: Request) -> str:
    """The web server (Next.js on the same host) forwards for the browser; trust the
    forwarded address only from a local peer."""
    peer = request.client.host if request.client else ""
    if peer in ("127.0.0.1", "::1"):
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[0].strip()[:64]
    return peer


def _window(what: str, kind: str, key: str) -> deque[float]:
    limit, window = LIMITS[(what, kind)]
    q = _hits[(what, f"{kind}:{key}")]
    now = time.monotonic()
    while q and q[0] < now - window:
        q.popleft()
    return q


def check(what: str, **keys: str) -> None:
    """429 if any of the keys is over its limit for `what`."""
    with _lock:
        for kind, key in keys.items():
            if (what, kind) not in LIMITS or not key:
                continue
            q = _window(what, kind, key)
            if len(q) >= LIMITS[(what, kind)][0]:
                raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "尝试太频繁，请过一会儿再试")


def hit(what: str, **keys: str) -> None:
    with _lock:
        for kind, key in keys.items():
            if (what, kind) in LIMITS and key:
                _window(what, kind, key).append(time.monotonic())
                if len(_hits) > 50000:          # bound memory: drop empty windows
                    for k in [k for k, v in _hits.items() if not v]:
                        _hits.pop(k, None)
