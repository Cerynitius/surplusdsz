"""HTTP client for a machine's surplus-node agent (stdlib only)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from app.models import Machine


class NodeError(Exception):
    def __init__(self, detail: str, status: int = 502):
        super().__init__(detail)
        self.detail = detail
        self.status = status


def call(machine: Machine, method: str, path: str, body: Any = None, timeout: float = 30) -> Any:
    if not machine.node_url or not machine.node_token:
        raise NodeError("这台机器没有配置节点程序", 409)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        machine.node_url.rstrip("/") + path, data=data, method=method,
        headers={"Authorization": f"Bearer {machine.node_token}", "Content-Type": "application/json"},
    )
    # the node is on the LAN / tailnet: never go through an HTTP proxy from the environment
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read()).get("detail", str(e))
        except Exception:
            detail = str(e)
        raise NodeError(str(detail), e.code if e.code < 500 else 502)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise NodeError(f"连不上节点程序：{e}", 502)
