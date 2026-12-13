#!/bin/sh
# Hand blocks freed inside the instance disks back to the SSD. The system-disk XFS and every
# data-disk ext4 sit in image files on loop devices; nothing freed in them reaches the SSD unless
# they are trimmed (loop turns the discards into holes in the image files), and the host root is
# trimmed after that. Less live data on the SSD leaves it more room for its SLC cache and GC.
set -u
for m in /var/lib/containerd/io.containerd.snapshotter.v1.overlayfs /var/lib/surplus-node/instances/*/data; do
    mountpoint -q "$m" && fstrim "$m" 2>&1 | sed "s|^|trim |"
done
fstrim -v / 2>&1 | sed "s|^|trim |"
