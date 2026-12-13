"""Instance records persisted in SQLite (one file, survives agent restarts)."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS instances (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    spec TEXT NOT NULL,
    alloc TEXT,                -- JSON Allocation while running / last used (sticky hint)
    running INTEGER NOT NULL DEFAULT 0,
    gpu_mode TEXT NOT NULL DEFAULT 'normal',   -- normal | none (started without GPU)
    ports TEXT NOT NULL,       -- JSON {"ssh":..,"jupyter":..,"app":..}
    container TEXT,            -- docker container name
    container_gpus TEXT,       -- JSON signature of the GPU config baked into the container
    password TEXT NOT NULL,
    ssh_pubkey TEXT,
    note TEXT,                 -- last event, e.g. stopped for GPU over-use
    created_at REAL NOT NULL,
    started_at REAL
);
-- images saved from instances ("my images"); base images are just tagged surplus/base:*
CREATE TABLE IF NOT EXISTS images (
    id TEXT PRIMARY KEY,                 -- platform's image id
    tag TEXT NOT NULL,                   -- surplus-user/<id12>:latest
    instance_id TEXT NOT NULL,           -- saved from
    status TEXT NOT NULL,                -- saving | ready | failed
    size_gb REAL,
    error TEXT,
    created_at REAL NOT NULL,
    done_at REAL
);
CREATE TABLE IF NOT EXISTS events (
    ts REAL NOT NULL,
    instance_id TEXT,
    kind TEXT NOT NULL,
    detail TEXT
);
"""


@dataclass
class Instance:
    id: str
    name: str
    spec: dict
    ports: dict
    password: str
    created_at: float
    alloc: dict | None = None
    running: bool = False
    gpu_mode: str = "normal"
    container: str | None = None
    container_gpus: str | None = None
    ssh_pubkey: str | None = None
    note: str | None = None
    started_at: float | None = None
    extra: dict = field(default_factory=dict)


class State:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        self.lock = threading.RLock()

    def _row(self, r: sqlite3.Row) -> Instance:
        return Instance(
            id=r["id"], name=r["name"], spec=json.loads(r["spec"]), ports=json.loads(r["ports"]),
            password=r["password"], created_at=r["created_at"],
            alloc=json.loads(r["alloc"]) if r["alloc"] else None, running=bool(r["running"]),
            gpu_mode=r["gpu_mode"], container=r["container"], container_gpus=r["container_gpus"],
            ssh_pubkey=r["ssh_pubkey"], note=r["note"], started_at=r["started_at"],
        )

    def list(self) -> list[Instance]:
        with self.lock:
            return [self._row(r) for r in self._db.execute("SELECT * FROM instances ORDER BY created_at")]

    def get(self, iid: str) -> Instance | None:
        with self.lock:
            r = self._db.execute("SELECT * FROM instances WHERE id=?", (iid,)).fetchone()
            return self._row(r) if r else None

    def save(self, i: Instance) -> None:
        with self.lock:
            self._db.execute(
                """INSERT INTO instances (id,name,spec,alloc,running,gpu_mode,ports,container,container_gpus,
                       password,ssh_pubkey,note,created_at,started_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET name=excluded.name, spec=excluded.spec, alloc=excluded.alloc,
                       running=excluded.running, gpu_mode=excluded.gpu_mode, ports=excluded.ports,
                       container=excluded.container, container_gpus=excluded.container_gpus,
                       password=excluded.password, ssh_pubkey=excluded.ssh_pubkey, note=excluded.note,
                       started_at=excluded.started_at""",
                (i.id, i.name, json.dumps(i.spec), json.dumps(i.alloc) if i.alloc else None, int(i.running),
                 i.gpu_mode, json.dumps(i.ports), i.container, i.container_gpus, i.password, i.ssh_pubkey,
                 i.note, i.created_at, i.started_at),
            )

    def update_alloc(self, iid: str, container: str | None, alloc: dict) -> bool:
        """Change only the allocation of a running instance (balloon thread): never writes back a
        stale copy of the other fields, and does nothing once the instance stopped or restarted."""
        with self.lock:
            cur = self._db.execute("UPDATE instances SET alloc=? WHERE id=? AND running=1 AND container IS ?",
                                   (json.dumps(alloc), iid, container))
            return cur.rowcount == 1

    def delete(self, iid: str) -> None:
        with self.lock:
            self._db.execute("DELETE FROM instances WHERE id=?", (iid,))

    # ---- saved images ----------------------------------------------------
    def image_save(self, img: dict) -> None:
        with self.lock:
            self._db.execute(
                """INSERT INTO images (id,tag,instance_id,status,size_gb,error,created_at,done_at)
                   VALUES (:id,:tag,:instance_id,:status,:size_gb,:error,:created_at,:done_at)
                   ON CONFLICT(id) DO UPDATE SET status=excluded.status, size_gb=excluded.size_gb,
                       error=excluded.error, done_at=excluded.done_at""",
                {"size_gb": None, "error": None, "done_at": None, **img},
            )

    def image_get(self, image_id: str) -> dict | None:
        with self.lock:
            r = self._db.execute("SELECT * FROM images WHERE id=?", (image_id,)).fetchone()
            return dict(r) if r else None

    def image_list(self) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM images ORDER BY created_at")]

    def image_delete(self, image_id: str) -> None:
        with self.lock:
            self._db.execute("DELETE FROM images WHERE id=?", (image_id,))

    def event(self, iid: str | None, kind: str, detail: str = "") -> None:
        with self.lock:
            self._db.execute("INSERT INTO events VALUES (?,?,?,?)", (time.time(), iid, kind, detail))

    def events(self, iid: str | None = None, limit: int = 50) -> list[dict]:
        with self.lock:
            q = "SELECT * FROM events" + (" WHERE instance_id=?" if iid else "") + " ORDER BY ts DESC LIMIT ?"
            args = (iid, limit) if iid else (limit,)
            return [dict(r) for r in self._db.execute(q, args)]
