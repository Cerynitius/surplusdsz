#!/bin/sh
# Daily copy of the platform DB and the node state DB (SQLite online backup: safe while
# the services run), checked with integrity_check. Keeps the newest $KEEP of each.
# Readable by $BACKUP_GROUP so another machine can pull the copies (surplus-backup-pull).
set -eu
DIR=${BACKUP_DIR:-/var/backups/surplus}
KEEP=${KEEP:-30}
GROUP=${BACKUP_GROUP:-root}
PY=/opt/surplus/api-venv/bin/python
install -d -m 750 -o root -g "$GROUP" "$DIR"
stamp=$(date +%Y%m%d-%H%M%S)
"$PY" - "$DIR" "$stamp" "$GROUP" <<'PYEOF'
import grp, os, sqlite3, sys
d, stamp, group = sys.argv[1:4]
gid = grp.getgrnam(group).gr_gid
for name, src in (("surplus", "/var/lib/surplus-api/surplus.db"),
                  ("node-state", "/var/lib/surplus-node/state.db")):
    if not os.path.exists(src):
        continue
    dst = f"{d}/{name}-{stamp}.db"
    tmp = dst + ".part"
    s = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    t = sqlite3.connect(tmp)
    s.backup(t)
    ok = t.execute("pragma integrity_check").fetchone()[0]
    s.close(); t.close()
    if ok != "ok":
        os.rename(tmp, tmp + ".bad")
        sys.exit(f"{src}: integrity_check says {ok}")
    os.chown(tmp, 0, gid); os.chmod(tmp, 0o640)
    os.replace(tmp, dst)
    print(dst, os.path.getsize(dst))
PYEOF
for name in surplus node-state; do
    ls -1t "$DIR/$name"-*.db 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r old; do rm -f -- "$old"; done
done
