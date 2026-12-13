#!/bin/bash
# Fill the node's apt cache with the basic tools (basic-tools.list) for every base image, so an
# instance installs them from this machine. Each image gets a throwaway container that goes
# through the cache exactly like an instance (Acquire::http::Proxy -> docker gateway :3142) and
# runs `apt-get install --download-only`: the cache keeps every .deb it passed on, the container
# is removed. Run weekly (surplus-aptwarm.timer) so the cache follows upstream updates.
set -u
LIST=${1:-/opt/surplus/pkgcache/basic-tools.list}
GW=$(docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}')
PKGS=$(sed 's/#.*//' "$LIST" | xargs)
rc=0
for img in $(docker images --format '{{.Repository}}:{{.Tag}}' surplus/base); do
    echo "== $img"
    docker run --rm --network bridge --memory 2g --cpus 2 --entrypoint bash \
        -e PKGS="$PKGS" -e GW="$GW" "$img" -c '
        echo "Acquire::http::Proxy \"http://$GW:3142\";" > /etc/apt/apt.conf.d/00surplus-cache
        rm -f /etc/apt/apt.conf.d/docker-clean
        apt-get update -q >/dev/null || { echo "apt-get update failed"; exit 1; }
        ok=""; miss=""
        for p in $PKGS; do
            if apt-cache show "$p" >/dev/null 2>&1; then ok="$ok $p"; else miss="$miss $p"; fi
        done
        [ -z "$miss" ] || echo "not in this release:$miss"
        DEBIAN_FRONTEND=noninteractive apt-get install -y -q --download-only $ok >/tmp/out 2>&1
        r=$?; grep -E "^(Need to get|[0-9]+ upgraded)" /tmp/out; [ $r = 0 ] || tail -5 /tmp/out; exit $r' || rc=1
done
du -sh /var/cache/apt-cacher-ng 2>/dev/null
exit $rc
