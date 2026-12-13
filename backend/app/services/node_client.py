"""HTTP client for a machine's surplus-node agent (stdlib only)."""

from __future__ import annotations

import ipaddress
import json
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit

from app.models import Machine


class NodeError(Exception):
    def __init__(self, detail: str, status: int = 502):
        super().__init__(detail)
        self.detail = detail
        self.status = status


def normalize_node_url(url: str) -> str:
    """Only scheme://host[:port] is accepted: the platform appends its own fixed /v1/... paths.
    A path, query, fragment or user info would let a member point the platform at any URL
    (server-side request forgery) and read the answer back."""
    u = urlsplit((url or "").strip())
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password \
            or u.path not in ("", "/") or u.query or u.fragment or "#" in url or "?" in url:
        raise ValueError("节点地址只能写成 http(s)://主机:端口，不能带路径、参数或 #")
    try:
        port = u.port
    except ValueError:
        raise ValueError("节点地址的端口不对")
    try:
        ip = ipaddress.ip_address(u.hostname)
    except ValueError:
        ip = None
    if ip is not None and (ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved):
        raise ValueError("节点地址不能是这类地址")
    host = f"[{u.hostname}]" if ":" in u.hostname else u.hostname
    return f"{u.scheme}://{host}" + (f":{port}" if port else "")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # a redirect would carry the node token to another URL
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def call(machine: Machine, method: str, path: str, body: Any = None, timeout: float = 30,
         raw: bytes | None = None) -> Any:
    """JSON body, or `raw` bytes (application/octet-stream, e.g. an upload chunk)."""
    if not machine.node_url or not machine.node_token:
        raise NodeError("这台机器没有配置节点程序", 409)
    try:
        base = normalize_node_url(machine.node_url)
    except ValueError as e:
        raise NodeError(str(e), 409)
    data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
    ctype = "application/octet-stream" if raw is not None else "application/json"
    req = urllib.request.Request(
        base + path, data=data, method=method,
        headers={"Authorization": f"Bearer {machine.node_token}", "Content-Type": ctype},
    )
    # the node is on the LAN / tailnet: never go through an HTTP proxy from the environment
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(8 << 20)
            try:
                return json.loads(raw) if raw else None
            except ValueError:
                raise NodeError("节点回复的不是节点程序的格式", 502)
    except urllib.error.HTTPError as e:
        # only a node agent's {"detail": "..."} is passed on, short; anything else stays generic
        try:
            detail = json.loads(e.read(65536)).get("detail")
        except Exception:
            detail = None
        if not isinstance(detail, str) or e.code >= 500 or e.code in (301, 302, 303, 307, 308):
            detail = f"节点程序返回错误（HTTP {e.code}）"
        raise NodeError(detail[:300], e.code if e.code < 500 else 502)
    except (urllib.error.URLError, TimeoutError, OSError):
        raise NodeError("连不上节点程序", 502)


def node_info(machine: Machine, timeout: float = 15) -> dict:
    """GET /v1/node, accepted only if it looks like a node agent's answer."""
    node = call(machine, "GET", "/v1/node", timeout=timeout)
    if not isinstance(node, dict) or not isinstance(node.get("capacity"), dict) or "cpu_model" not in node:
        raise NodeError("节点回复的不是节点程序的格式", 502)
    return node
