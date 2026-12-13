set -e
D=$(dirname "$0"); STAMP=$(date +%Y%m%d-%H%M%S)
mkdir -p /opt/surplus/backup/$STAMP && cp -a /opt/surplus/node /opt/surplus/backup/$STAMP/node
rsync -a --delete --exclude __pycache__ $D/surplus_node/ /opt/surplus/node/surplus_node/
# OOM order: drop-ins for future starts + live values now (no restarts needed)
for u in ssh tailscaled NetworkManager docker containerd; do
    mkdir -p /etc/systemd/system/$u.service.d; install -m 644 $D/oom-protect.conf /etc/systemd/system/$u.service.d/oom-protect.conf
    for p in $(systemctl show -p MainPID --value $u) ; do [ "$p" -gt 0 ] && echo -900 > /proc/$p/oom_score_adj; done
done
for u in surplus-node surplus-api surplus-web; do
    mkdir -p /etc/systemd/system/$u.service.d; install -m 644 $D/oom-platform.conf /etc/systemd/system/$u.service.d/oom-protect.conf
done
# LXCFS: an instance's /proc shows only its own CPUs and memory (see surplus_node/vcpu.py)
if ! command -v lxcfs >/dev/null; then DEBIAN_FRONTEND=noninteractive apt-get install -y -q lxcfs; fi
mkdir -p /etc/systemd/system/lxcfs.service.d
if ! cmp -s $D/lxcfs.conf /etc/systemd/system/lxcfs.service.d/surplus.conf; then
    install -m 644 $D/lxcfs.conf /etc/systemd/system/lxcfs.service.d/surplus.conf
    systemctl daemon-reload
    # a restart would cut /proc off in every running instance that mounts it: only when none does
    if docker ps -q --filter label=surplus.instance | xargs -r docker inspect --format '{{range .Mounts}}{{.Source}} {{end}}' | grep -q /var/lib/lxcfs; then
        echo "lxcfs: new options take effect at the next reboot (running instances use it)"
    else
        systemctl restart lxcfs
    fi
fi
systemctl enable --now lxcfs >/dev/null
# AppArmor profile for instance containers (docker-default + no host disks / per-node pages);
# -r replaces it in place, containers already using it get the new rules
if [ -d /sys/kernel/security/apparmor ] && ! cmp -s $D/apparmor-surplus-instance /etc/apparmor.d/surplus-instance; then
    apparmor_parser -Q -K $D/apparmor-surplus-instance && install -m 644 $D/apparmor-surplus-instance /etc/apparmor.d/surplus-instance \
        && apparmor_parser -r -W /etc/apparmor.d/surplus-instance
fi
# OCI runtime "surplus" (runc minus the tmpfs masks that show in df; see surplus-runc). Docker
# reloads its runtimes on SIGHUP (systemctl reload docker): running containers are not touched
install -m 755 $D/surplus-runc /usr/local/bin/surplus-runc
# daily trim of the instance disks (surplus-trim.sh)
install -m 755 $D/surplus-trim.sh /usr/local/bin/surplus-trim
install -m 644 $D/surplus-trim.service $D/surplus-trim.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now surplus-trim.timer >/dev/null
if python3 - <<'PY'
import json, sys
p = "/etc/docker/daemon.json"
try:
    c = json.load(open(p))
except FileNotFoundError:
    c = {}
rt = c.setdefault("runtimes", {})
if rt.get("surplus") == {"path": "/usr/local/bin/surplus-runc"}:
    sys.exit(1)
rt["surplus"] = {"path": "/usr/local/bin/surplus-runc"}
json.dump(c, open(p + ".surplus-tmp", "w"), indent=2)
PY
then
    cp -a /etc/docker/daemon.json /opt/surplus/backup/$STAMP/daemon.json 2>/dev/null || true
    mv /etc/docker/daemon.json.surplus-tmp /etc/docker/daemon.json
    systemctl reload docker
fi
systemctl daemon-reload
systemctl restart surplus-node
sleep 4
for u in surplus-api surplus-web; do p=$(systemctl show -p MainPID --value $u); [ "$p" -gt 0 ] && for c in $p $(pgrep -P $p); do echo -800 > /proc/$c/oom_score_adj; done; done
systemctl is-active surplus-node
for u in ssh tailscaled NetworkManager docker containerd surplus-node surplus-api surplus-web; do printf "%-15s oom_score_adj=%s\n" $u $(cat /proc/$(systemctl show -p MainPID --value $u)/oom_score_adj); done
echo "backup: /opt/surplus/backup/$STAMP/node"
