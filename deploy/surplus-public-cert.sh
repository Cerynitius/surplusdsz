#!/bin/sh
# certbot deploy hook (/etc/letsencrypt/renewal-hooks/deploy/): put the renewed surp.ht2.club
# certificate where nginx's :8843 Jupyter server reads it, then reload nginx
set -e
L=/etc/letsencrypt/live/surp.ht2.club
[ -f "$L/fullchain.pem" ] || exit 0
install -m 644 "$L/fullchain.pem" /etc/nginx/surplus-web/public.crt.new
install -m 600 "$L/privkey.pem" /etc/nginx/surplus-web/public.key.new
mv /etc/nginx/surplus-web/public.crt.new /etc/nginx/surplus-web/public.crt
mv /etc/nginx/surplus-web/public.key.new /etc/nginx/surplus-web/public.key
nginx -t 2>/dev/null && systemctl reload nginx
