#!/bin/bash
# Move the containerd overlayfs snapshots (every container's writable layer = instance system
# disks, plus image layers) onto an XFS filesystem with project quotas, so surplus-node can give
# each instance a hard system-disk limit that `df /` inside the instance shows as its size
# (node/surplus_node/rootquota.py). The XFS lives in a sparse image file on the host disk.
#
#   sudo bash rootfs-xfs-migrate.sh --yes        real switchover: stops docker + containerd
#                                                (EVERY container stops during the copy), copies,
#                                                mounts, starts the ones that were running
#   sudo bash rootfs-xfs-migrate.sh --test DIR   dry run on a copy of DIR, nothing else touched
#
# Never deletes: the old snapshot directory stays as <dir>.before-xfs-<time> until removed by
# hand. Rollback (printed at the end): stop docker/containerd, disable the mount unit, move the
# old directory back, start them.
set -euo pipefail

SRC=${SRC:-/var/lib/containerd/io.containerd.snapshotter.v1.overlayfs}
IMG=${IMG:-/var/lib/surplus-rootfs.xfs}
SIZE=${SIZE:-600G}           # sparse: takes only what is written
STAMP=$(date +%Y%m%d-%H%M%S)
MODE=""
case "${1:-}" in
    --yes) MODE=real ;;
    --test) MODE=test; [ -d "${2:-}" ] || { echo "--test needs a directory to copy" >&2; exit 2; } ;;
    *) sed -n '2,16p' "$0"; exit 2 ;;
esac
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
command -v mkfs.xfs >/dev/null && command -v xfs_quota >/dev/null || \
    DEBIAN_FRONTEND=noninteractive apt-get install -y -q xfsprogs >/dev/null

if [ "$MODE" = test ]; then
    WORK=$(mktemp -d /var/tmp/rootfs-xfs-test.XXXXXX)
    SRC=$2; IMG=$WORK/test.xfs; SIZE=${SIZE_TEST:-2G}; TARGET=$WORK/mnt
else
    TARGET=$SRC
fi

need=$(( $(du -sxk "$SRC" | cut -f1) / 1024 / 1024 + 20 ))
free=$(( $(df -k --output=avail "$(dirname "$IMG")" | tail -1) / 1024 / 1024 ))
echo "source $SRC: needs ~${need} GB, $(dirname "$IMG") has ${free} GB free"
[ "$free" -gt "$need" ] || { echo "not enough space for the copy" >&2; exit 1; }
[ ! -e "$IMG" ] || { echo "$IMG exists already" >&2; exit 1; }

truncate -s "$SIZE" "$IMG"
mkfs.xfs -q -L surplusroot "$IMG"
NEW=$(mktemp -d /mnt/surplus-rootfs-new.XXXXXX)
mount -o loop,prjquota "$IMG" "$NEW"

if [ "$MODE" = real ]; then
    echo "running containers (stopped now, started again at the end):"
    docker ps --format '  {{.Names}}'
    docker ps -q > /var/tmp/rootfs-xfs-running-$STAMP.txt
    systemctl stop surplus-node docker.socket docker containerd
fi

# -A/-X keep overlayfs whiteouts' xattrs (trusted.overlay.*), -H hard links, -S sparse files;
# whiteouts are 0:0 character devices, kept by -a (-D)
rsync -aHAXS --numeric-ids "$SRC"/ "$NEW"/
umount "$NEW"; rmdir "$NEW"

if [ "$MODE" = test ]; then
    mkdir -p "$TARGET"; mount -o loop,prjquota "$IMG" "$TARGET"
else
    mv "$SRC" "$SRC.before-xfs-$STAMP"
    mkdir -p "$SRC"
    UNIT=$(systemd-escape -p --suffix=mount "$SRC")
    cat > /etc/systemd/system/$UNIT <<EOF
[Unit]
Description=containerd snapshots on XFS with project quotas (surplusdsz system-disk limits)
Before=containerd.service
[Mount]
What=$IMG
Where=$SRC
Type=xfs
Options=loop,prjquota,noatime
[Install]
WantedBy=local-fs.target
EOF
    mkdir -p /etc/systemd/system/containerd.service.d
    printf '[Unit]\nRequiresMountsFor=%s\n' "$SRC" > /etc/systemd/system/containerd.service.d/surplus-rootfs.conf
    systemctl daemon-reload
    systemctl enable --now "$UNIT"
    # direct I/O on the image: else the loop worker's page cache is charged to the writing
    # instance's memory cgroup and fast writes OOM it (surplus-node also sets this at start)
    losetup --direct-io=on "$(findmnt -no SOURCE "$SRC")"
fi

grep -q " $TARGET xfs .*prjquota" /proc/self/mounts || { echo "mount without prjquota" >&2; exit 1; }
if [ "$MODE" = test ]; then
    # directory sizes differ between filesystems: compare them by type, mode and name only
    list() { cd "$1" && find . \( -type d -printf '%y %m %U:%G %p\n' \) -o -printf '%y %m %U:%G %s %n %p\n' | sort | md5sum; }
    a=$(list "$2"); b=$(list "$TARGET")
    [ "$a" = "$b" ] && echo "copy matches source (types, modes, owners, sizes, link counts, names)" || { echo "copy differs" >&2; exit 1; }
    echo "test filesystem mounted at $TARGET (image $IMG); umount it and move $WORK to tmpTrash when done"
    exit 0
fi

systemctl start containerd docker
# a container that joins another's network (--network container:X) fails until X is up: retry
for pass in 1 2 3; do
    for c in $(cat /var/tmp/rootfs-xfs-running-$STAMP.txt); do
        [ "$(docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null)" = true ] || docker start "$c" >/dev/null 2>&1 || true
    done
done
systemctl start surplus-node   # sets every instance's quota at start (rootquota.quota_all)
docker ps --format '  {{.Names}} {{.Status}}'
echo "done. old snapshots: $SRC.before-xfs-$STAMP (keep until instances check out)"
echo "rollback: systemctl stop surplus-node docker.socket docker containerd; systemctl disable --now $UNIT;"
echo "          mv /etc/systemd/system/containerd.service.d/surplus-rootfs.conf ~/tmpTrash/; rmdir $SRC;"
echo "          mv $SRC.before-xfs-$STAMP $SRC; systemctl daemon-reload; systemctl start containerd docker surplus-node"
