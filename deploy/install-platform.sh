#!/bin/bash
# Install / update the surplusdsz platform (API + web) on a node that already runs
# surplus-node. Run as root from the unpacked bundle:
#   sudo ./deploy/install-platform.sh [PUBLIC_HOST]
# PUBLIC_HOST (default: first LAN IPv4) only goes into links inside emails.
# Re-running updates code and keeps /etc/surplus-api.env and the database.
set -euo pipefail

BUNDLE="$(cd "$(dirname "$0")/.." && pwd)"
PUBLIC_HOST="${1:-$(ip -4 -o addr show scope global | awk '$2 !~ /^(docker|br-|tailscale|veth)/ {split($4,a,"/"); print a[1]; exit}')}"
PIP_INDEX="${PIP_INDEX:-https://pypi.tuna.tsinghua.edu.cn/simple}"

need() { command -v "$1" >/dev/null 2>&1; }

# ---- user and directories ---------------------------------------------------
id surplus >/dev/null 2>&1 || useradd --system --home /var/lib/surplus-api --create-home --shell /usr/sbin/nologin surplus
install -d -o surplus -g surplus -m 750 /var/lib/surplus-api
install -d /opt/surplus

# ---- runtimes ----------------------------------------------------------------
if ! need node || [ "$(node -e 'console.log(process.versions.node.split(".")[0])')" -lt 18 ]; then
    DEBIAN_FRONTEND=noninteractive apt-get install -y -q nodejs
fi
need python3 || DEBIAN_FRONTEND=noninteractive apt-get install -y -q python3 python3-venv

# ---- code ----------------------------------------------------------------------
# never delete: an existing install is moved to /opt/surplus/backup/<time>/ first
STAMP=$(date +%Y%m%d-%H%M%S)
for d in api web; do
    if [ -d /opt/surplus/$d ]; then
        install -d /opt/surplus/backup/$STAMP
        mv /opt/surplus/$d /opt/surplus/backup/$STAMP/$d
    fi
done
rsync -a --exclude __pycache__ "$BUNDLE/api/" /opt/surplus/api/
rsync -a "$BUNDLE/web/" /opt/surplus/web/
chown -R root:root /opt/surplus/api /opt/surplus/web

if [ ! -x /opt/surplus/api-venv/bin/uvicorn ]; then
    python3 -m venv /opt/surplus/api-venv
fi
/opt/surplus/api-venv/bin/pip install -q -i "$PIP_INDEX" -r /opt/surplus/api/requirements.txt

# ---- config (first install only) -----------------------------------------------
if [ ! -f /etc/surplus-api.env ]; then
    rnd() { python3 -c "import secrets; print(secrets.token_urlsafe($1))"; }
    ADMIN_PW="$(rnd 12)"
    cat > /etc/surplus-api.env <<EOF
DATABASE_URL=sqlite:////var/lib/surplus-api/surplus.db
JWT_SECRET=$(rnd 48)
JWT_EXPIRE_DAYS=7
CORS_ORIGINS=http://${PUBLIC_HOST}:3000
BOOTSTRAP_ADMIN_EMAIL=admin@surplus.local
BOOTSTRAP_ADMIN_PASSWORD=${ADMIN_PW}
BOOTSTRAP_INVITE_CODES=$(rnd 6),$(rnd 6),$(rnd 6)
BOOTSTRAP_DEMO=false
PUBLIC_APP_URL=http://${PUBLIC_HOST}:3000
EOF
    chmod 640 /etc/surplus-api.env
    chgrp surplus /etc/surplus-api.env
    echo "first install: admin@surplus.local / ${ADMIN_PW}  (also in /etc/surplus-api.env)"
fi

# ---- services ------------------------------------------------------------------
install -m 644 "$BUNDLE/deploy/surplus-api.service" "$BUNDLE/deploy/surplus-web.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable surplus-api surplus-web >/dev/null
systemctl restart surplus-api surplus-web

for i in $(seq 1 30); do
    curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1 && break
    sleep 1
done
curl -fsS http://127.0.0.1:8000/health && echo
curl -fsS -o /dev/null -w "web %{http_code}\n" http://127.0.0.1:3000/login
