#!/usr/bin/env python3
"""Register this host as an on-demand machine on the local platform.

Run as root after install-platform.sh:
    sudo /opt/surplus/api-venv/bin/python deploy/register-node.py --name node1 --hosts 10.0.0.12,node1
(the API venv has `cryptography`, needed to send the admin password encrypted)
Logs in as the bootstrap admin, creates the machine if no machine with that name
exists, then points it at the local surplus-node with the token from
/etc/surplus-node.env and turns on-demand instances on."""

import argparse
import json
import urllib.request
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from encrypted_login import encrypt_password  # noqa: E402

API = "http://127.0.0.1:8000/api/v1"
NODE = "http://127.0.0.1:7700"


def env(path: str) -> dict:
    out = {}
    for line in Path(path).read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(method: str, url: str, body=None, token: str | None = None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json",
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    with OPENER.open(req, timeout=30) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--hosts", required=True, help="addresses members connect to, comma separated")
    ap.add_argument("--location", default=None)
    ap.add_argument("--price-cpu", type=float, default=0.02)
    ap.add_argument("--price-mem", type=float, default=0.005)
    ap.add_argument("--price-gpu", type=float, default=1.0)
    a = ap.parse_args()

    api_env, node_env = env("/etc/surplus-api.env"), env("/etc/surplus-node.env")
    node_token = node_env["SURPLUS_NODE_TOKEN"]
    pubkey = call("GET", f"{API}/auth/pubkey")
    enc = encrypt_password(pubkey, api_env["BOOTSTRAP_ADMIN_PASSWORD"], "login")
    tok = call("POST", f"{API}/auth/login", {"email": api_env["BOOTSTRAP_ADMIN_EMAIL"], "enc": enc})["access_token"]
    node = call("GET", f"{NODE}/v1/node", token=node_token)

    mine = call("GET", f"{API}/machines?mine=true", token=tok)
    machine = next((m for m in mine if m["name"] == a.name), None)
    if machine is None:
        gpus = node["gpus"]
        cpus = sum(node["numa_nodes"].values())
        mem_gb = int(node["capacity"]["mem_total_gb"]) + 16
        machine = call("POST", f"{API}/machines", token=tok, body={
            "name": a.name,
            "kind": "mixed" if gpus else "cpu",
            "cpu_model": node["cpu_model"],
            "cpu_cores": cpus,
            "memory_gb": mem_gb,
            "gpu_model": gpus[0]["name"] if gpus else None,
            "gpu_count": len(gpus) or None,
            "location": a.location,
            "notes": "按量实例：随开随用，按开机时长扣积分。GPU 显存和算力按需切（1 GB 起），也可以整卡。",
            "has_python": True, "has_cuda": bool(gpus), "cuda_version": "12.6" if gpus else None,
            "windows": [],
        })
        print("created machine", machine["id"])
    cfg = call("PUT", f"{API}/machines/{machine['id']}/node", token=tok, body={
        "on_demand": True, "node_url": NODE, "node_token": node_token, "connect_hosts": a.hosts,
        "price_cpu": a.price_cpu, "price_mem": a.price_mem, "price_gpu": a.price_gpu,
    })
    print("node config", json.dumps(cfg, ensure_ascii=False))


if __name__ == "__main__":
    main()
