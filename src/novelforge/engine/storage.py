"""Atomic file writes and process-wide/project-wide serialization via SQLite."""
import json
import os
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path


def atomic(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".nf-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def put(path, data):
    atomic(path, json.dumps(data, ensure_ascii=False, indent=2).encode())


@contextmanager
def guard(project):
    state = project / "state"
    state.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(state / "writer.sqlite3", timeout=15)
    try:
        db.execute("BEGIN IMMEDIATE")
        recover(project)
        yield
    finally:
        db.close()


def recover(project):
    """The ledger revision is the commit point. Restore the old file before it."""
    state = project / "state"
    log = state / "pending.json"
    if not log.exists():
        return
    import base64
    tx = json.loads(log.read_text(encoding="utf8"))
    current = json.loads((state / "ledger.json").read_text(encoding="utf8"))
    if current.get("revision", 0) < tx["revision"]:
        target = project / "chapters" / "settled" / f"ch_{int(tx['chapter']):03d}.md"
        if tx["old"] is None:
            target.unlink(missing_ok=True)
        else:
            atomic(target, base64.b64decode(tx["old"]))
    log.unlink()
