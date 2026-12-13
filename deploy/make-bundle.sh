#!/bin/bash
# Assemble dist/surplus-platform/ (+ .tgz) from a finished `next build` (standalone)
# and the backend sources. Copy the tgz to the node and run deploy/install-platform.sh.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/dist/surplus-platform"
[ -f "$ROOT/frontend/.next/standalone/server.js" ] || { echo "run next build (output: standalone) first" >&2; exit 1; }
# never delete: a previous bundle is moved to dist/old/<time>/
if [ -e "$OUT" ] || [ -e "$ROOT/dist/surplus-platform.tgz" ]; then
    OLD="$ROOT/dist/old/$(date +%Y%m%d-%H%M%S)"; mkdir -p "$OLD"
    for f in "$OUT" "$ROOT/dist/surplus-platform.tgz"; do [ -e "$f" ] && mv "$f" "$OLD/"; done
fi
mkdir -p "$OUT/api" "$OUT/web" "$OUT/deploy"
rsync -a --exclude __pycache__ --exclude '*.db' "$ROOT/backend/app" "$ROOT/backend/requirements.txt" "$OUT/api/"
rsync -a "$ROOT/frontend/.next/standalone/" "$OUT/web/"
rsync -a "$ROOT/frontend/.next/static/" "$OUT/web/.next/static/"
[ -d "$ROOT/frontend/public" ] && rsync -a "$ROOT/frontend/public/" "$OUT/web/public/"
cp "$ROOT"/deploy/*.service "$ROOT"/deploy/surplus-netiso.nft "$ROOT"/deploy/surplus-web-tls.conf "$ROOT"/deploy/surplus-jupyter-proxy.conf "$ROOT"/deploy/surplus-public-cert.sh "$ROOT"/deploy/install-platform.sh "$ROOT"/deploy/register-node.py "$ROOT"/deploy/encrypted_login.py "$ROOT"/deploy/reset-password.py "$ROOT"/deploy/surplus-backup.sh "$ROOT"/deploy/ops-agent.toml "$ROOT"/deploy/*.timer "$OUT/deploy/"
tar -C "$ROOT/dist" -czf "$ROOT/dist/surplus-platform.tgz" surplus-platform
du -sh "$ROOT/dist/surplus-platform.tgz"
