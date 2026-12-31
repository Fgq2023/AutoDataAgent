"""Content identities and frozen copies for read-only analytical inputs.

Online SQLite backup sees committed WAL frames. A manifest identifies a set
of source versions, not a distributed transaction over several databases.
"""
from __future__ import annotations

from contextlib import closing
from pathlib import Path
import hashlib
import shutil
import sqlite3
import tempfile
import time


def digest(path):
    out = hashlib.sha256()
    with Path(path).open("rb") as src:
        for block in iter(lambda: src.read(1024 * 1024), b""):
            out.update(block)
    return out.hexdigest()


def _is_sqlite(path):
    if path.suffix.lower() not in (".db", ".sqlite"):
        return False
    with path.open("rb") as f:
        return f.read(16) == b"SQLite format 3\0"


def _backup(source, target):
    # A single backup is a consistent database image including committed WAL.
    start = time.monotonic()
    def check_time(status, remaining, total):
        if time.monotonic() - start > 30:
            raise TimeoutError(f"snapshot timeout: {source.name}")
    uri = source.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as reader, closing(sqlite3.connect(target)) as dest:
        reader.backup(dest, pages=256, progress=check_time, sleep=0.05)
        dest.execute("PRAGMA journal_mode=DELETE").fetchone()


def source_digest(path):
    path = Path(path)
    if not _is_sqlite(path):
        return digest(path)
    with tempfile.TemporaryDirectory(prefix="ada_snap_") as d:
        target = Path(d) / "snapshot.db"
        _backup(path, target)
        return "sqlite-backup-v1:" + digest(target)


def check_inputs(inputs):
    for path, expected in inputs.items():
        if not Path(path).is_file() or source_digest(path) != expected:
            raise ValueError(f"input changed: {path}")


def freeze_sources(root, sources, target):
    """Create an exclusive directory with one validated copy per selected source."""
    root, target = Path(root).resolve(), Path(target).resolve()
    sources = list(sources)
    if not sources or len(sources) != len(set(sources)):
        raise ValueError("empty or duplicate sources")
    paths = [(root / name).resolve() for name in sources]
    if (any(Path(n).is_absolute() or not p.is_relative_to(root) or not p.is_file()
            for n, p in zip(sources, paths)) or len(set(paths)) != len(paths)):
        raise ValueError("expected distinct files relative to data root")
    if target.is_relative_to(root):
        raise ValueError("snapshot directory must be outside the data root")
    target.mkdir(parents=True, exist_ok=False)
    result = {}
    for src in paths:
        name = src.relative_to(root)
        dst = target / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if _is_sqlite(src):
            _backup(src, dst)
        else:
            shutil.copyfile(src, dst)
        result[name.as_posix()] = digest(dst)
    for src in paths:
        name = src.relative_to(root).as_posix()
        # A second backup *of the backup* can reset SQLite's file-change
        # counter. Compare two backups of the same original instead.
        written = ("sqlite-backup-v1:" if _is_sqlite(src) else "") + result[name]
        if source_digest(src) != written:
            raise ValueError(f"input changed during freeze: {name}")
    return result
