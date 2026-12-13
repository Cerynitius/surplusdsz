from pathlib import Path

from surplus_node import rootquota

SNAPS = "/var/lib/containerd/io.containerd.snapshotter.v1.overlayfs"
EXT4 = "29 1 259:2 / / rw,relatime shared:1 - ext4 /dev/nvme0n1p2 rw\n"
XFS = (EXT4 + f"700 29 7:40 / {SNAPS} rw,relatime shared:300 - xfs /dev/loop40 "
       "rw,attr2,inode64,logbufs=8,logbsize=32k,prjquota\n")
XFS_NOENF = XFS.replace("prjquota", "pqnoenforce")


def test_ext4_root_is_not_quota_capable():
    assert rootquota.quota_capable(Path(SNAPS + "/snapshots/484"), EXT4) is None


def test_xfs_prjquota_mount_is_found_for_a_snapshot():
    assert rootquota.quota_capable(Path(SNAPS + "/snapshots/484"), XFS) == SNAPS


def test_xfs_without_enforced_project_quota_is_not_used():
    assert rootquota.quota_capable(Path(SNAPS + "/snapshots/484"), XFS_NOENF) is None


def test_sibling_path_with_common_prefix_is_not_on_the_mount():
    assert rootquota.quota_capable(Path(SNAPS + "-old/snapshots/1"), XFS) is None


def test_project_ids_are_stable_and_distinct():
    a = rootquota.project_id("a185f92e-9fa6-4a08-8ed9-d9d4")
    b = rootquota.project_id("a185f93e-9fa6-4a08-8ed9-d9d4")
    assert a == rootquota.project_id("A185F92E-9fa6-4a08-8ed9-d9d4")
    assert a != b and 1_000_000 < a < 2**32 - 1
