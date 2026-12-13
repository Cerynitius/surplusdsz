#!/bin/sh
# Install / update the node's local package caches for instances (run as root on the node).
#   pip  : proxpi behind gunicorn, 127.0.0.1 + docker gateway :3141, cache /var/cache/surplus-pip
#   apt  : apt-cacher-ng, 127.0.0.1 + docker gateway :3142, Ubuntu archives only
# The netiso rules (deploy/surplus-netiso.nft) allow instance -> host on these two ports only.
set -eu
D=$(cd "$(dirname "$0")" && pwd)
INDEX=${PIP_INDEX:-https://pypi.tuna.tsinghua.edu.cn/simple}
echo apt-cacher-ng apt-cacher-ng/tunnelenable boolean false | debconf-set-selections
DEBIAN_FRONTEND=noninteractive apt-get install -y -q apt-cacher-ng python3-venv
install -m 644 "$D/acng-surplus.conf" /etc/apt-cacher-ng/zz-surplus.conf
[ -f /etc/apt-cacher-ng/backends_ubuntu.orig ] || cp /etc/apt-cacher-ng/backends_ubuntu /etc/apt-cacher-ng/backends_ubuntu.orig
install -m 644 "$D/backends_ubuntu" /etc/apt-cacher-ng/backends_ubuntu
install -d /etc/systemd/system/apt-cacher-ng.service.d
install -m 644 "$D/apt-cacher-ng.override.conf" /etc/systemd/system/apt-cacher-ng.service.d/surplus.conf
[ -x /opt/surplus/pipcache-venv/bin/gunicorn ] || python3 -m venv /opt/surplus/pipcache-venv
/opt/surplus/pipcache-venv/bin/pip install -q -i "$INDEX" -U proxpi gunicorn
install -d -o surplus -g surplus -m 750 /var/cache/surplus-pip
install -m 644 "$D/surplus-pipcache.service" /etc/systemd/system/
install -d /opt/surplus/pkgcache
install -m 755 "$D/aptwarm.sh" /opt/surplus/pkgcache/
install -m 644 "$D/basic-tools.list" /opt/surplus/pkgcache/
install -m 644 "$D/surplus-aptwarm.service" "$D/surplus-aptwarm.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now surplus-aptwarm.timer >/dev/null
systemctl enable --now surplus-pipcache >/dev/null
systemctl restart apt-cacher-ng surplus-pipcache
sleep 2
systemctl is-active apt-cacher-ng surplus-pipcache
