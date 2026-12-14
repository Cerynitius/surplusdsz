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
# Every `systemctl daemon-reload` drops the device rules nvidia-container-runtime added to GPU
# containers created without explicit --device (docker, systemd cgroup driver): those instances
# lose their GPUs until restarted. Unit files therefore go in through unit_file,
# reload_units runs daemon-reload only when one of them changed, and enable_units skips
# units that are already enabled (`systemctl enable` reloads the daemon on its own).
UNITS_CHANGED=0
unit_file() {   # unit_file SRC DEST
    if ! cmp -s "$1" "$2"; then install -m 644 "$1" "$2"; UNITS_CHANGED=1; fi
}
reload_units() {
    if [ "$UNITS_CHANGED" = 1 ]; then systemctl daemon-reload; UNITS_CHANGED=0; fi
}
enable_units() {  # like `systemctl enable --now`, without the daemon-reload `enable` does by itself
    for u in "$@"; do systemctl is-enabled -q "$u" 2>/dev/null || systemctl enable --no-reload "$u" >/dev/null 2>&1; done
}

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
CORS_ORIGINS=https://${PUBLIC_HOST}
BOOTSTRAP_ADMIN_EMAIL=admin@surplus.local
BOOTSTRAP_ADMIN_PASSWORD=${ADMIN_PW}
BOOTSTRAP_INVITE_CODES=$(rnd 6),$(rnd 6),$(rnd 6)
BOOTSTRAP_DEMO=false
PUBLIC_APP_URL=https://${PUBLIC_HOST}
EOF
    chmod 640 /etc/surplus-api.env
    chgrp surplus /etc/surplus-api.env
    echo "first install: admin@surplus.local / ${ADMIN_PW}  (also in /etc/surplus-api.env)"
fi

# ---- tenant network isolation + HTTPS entry (idempotent) ----------------------
install -d /etc/surplus
install -m 644 "$BUNDLE/deploy/surplus-netiso.nft" /etc/surplus/netiso.nft
unit_file "$BUNDLE/deploy/surplus-netiso.service" /etc/systemd/system/surplus-netiso.service
reload_units
enable_units surplus-netiso.service
systemctl reload-or-restart surplus-netiso.service
if ! need nginx; then apt-get install -y -q nginx; fi
if [ ! -f /etc/nginx/surplus-web/cert.pem ]; then
    install -d -m 700 /etc/nginx/surplus-web
    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 3650 \
        -subj "/CN=surplusdsz ${PUBLIC_HOST}" -addext "subjectAltName=IP:${PUBLIC_HOST},DNS:localhost" \
        -keyout /etc/nginx/surplus-web/key.pem -out /etc/nginx/surplus-web/cert.pem 2>/dev/null
fi
if [ ! -f /etc/nginx/surplus-web/edge.conf ]; then
    EDGE=$(python3 -c "import secrets; print(secrets.token_hex(24))")
    install -d -m 700 /etc/nginx/surplus-web
    printf 'proxy_set_header X-Surplus-Edge "%s";\n' "$EDGE" > /etc/nginx/surplus-web/edge.conf
    chmod 600 /etc/nginx/surplus-web/edge.conf
    grep -q '^EDGE_SECRET=' /etc/surplus-api.env || echo "EDGE_SECRET=$EDGE" >> /etc/surplus-api.env
fi
install -m 644 "$BUNDLE/deploy/surplus-web-tls.conf" /etc/nginx/conf.d/surplus-web-tls.conf
# Jupyter front (:8843): the snippet both servers include, and a stand-in public certificate
# until certbot has the real one for surp.ht2.club (then the deploy hook replaces it)
install -m 644 "$BUNDLE/deploy/surplus-jupyter-proxy.conf" /etc/nginx/surplus-web/jupyter-proxy.conf
if [ ! -f /etc/nginx/surplus-web/public.crt ]; then
    install -m 644 /etc/nginx/surplus-web/cert.pem /etc/nginx/surplus-web/public.crt
    install -m 600 /etc/nginx/surplus-web/key.pem /etc/nginx/surplus-web/public.key
fi
install -d -m 755 /var/www/surplus-acme
install -d -m 755 /etc/letsencrypt/renewal-hooks/deploy
install -m 755 "$BUNDLE/deploy/surplus-public-cert.sh" /etc/letsencrypt/renewal-hooks/deploy/surplus-public-cert.sh
if [ -L /etc/nginx/sites-enabled/default ]; then rm /etc/nginx/sites-enabled/default; fi
nginx -t && systemctl reload nginx
# Let's Encrypt for surp.ht2.club (http-01 through derp-bj :80, which forwards challenges here);
# certbot's own timer renews it. A failure leaves the stand-in certificate in place.
if [ ! -d /etc/letsencrypt/live/surp.ht2.club ]; then
    if ! need certbot; then apt-get install -y -q certbot || true; fi
    if need certbot; then
        certbot certonly -n --agree-tos --register-unsafely-without-email --webroot -w /var/www/surplus-acme \
            -d surp.ht2.club && sh /etc/letsencrypt/renewal-hooks/deploy/surplus-public-cert.sh \
            || echo "certbot: no certificate for surp.ht2.club yet (Jupyter keeps the self-signed one)"
    fi
fi

# ---- daily DB backup + admin tools (idempotent) ---------------------------------
install -d /opt/surplus/bin
install -m 755 "$BUNDLE/deploy/surplus-backup.sh" /opt/surplus/bin/surplus-backup.sh
install -m 755 "$BUNDLE/deploy/reset-password.py" /opt/surplus/bin/reset-password.py
unit_file "$BUNDLE/deploy/surplus-backup.service" /etc/systemd/system/surplus-backup.service
unit_file "$BUNDLE/deploy/surplus-backup.timer" /etc/systemd/system/surplus-backup.timer
reload_units
enable_units surplus-backup.timer; systemctl start surplus-backup.timer

# ---- ops assistant (GLM); runs only once /etc/surplus/ops-agent.key exists -------------------
unit_file "$BUNDLE/deploy/surplus-ops.service" /etc/systemd/system/surplus-ops.service
unit_file "$BUNDLE/deploy/surplus-ops.timer" /etc/systemd/system/surplus-ops.timer
[ -f /etc/surplus/ops-agent.toml ] || install -m 644 "$BUNDLE/deploy/ops-agent.toml" /etc/surplus/ops-agent.toml
reload_units
enable_units surplus-ops.timer; systemctl start surplus-ops.timer

# ---- services ------------------------------------------------------------------
unit_file "$BUNDLE/deploy/surplus-api.service" /etc/systemd/system/surplus-api.service
unit_file "$BUNDLE/deploy/surplus-web.service" /etc/systemd/system/surplus-web.service
reload_units
enable_units surplus-api surplus-web
systemctl restart surplus-api surplus-web

for i in $(seq 1 30); do
    curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1 && break
    sleep 1
done
curl -fsS http://127.0.0.1:8000/health && echo
curl -fsS -o /dev/null -w "web %{http_code}\n" http://127.0.0.1:3000/login
