"""Shared error contract, path boundaries and single-file replacement for local modules."""
from contextlib import AbstractContextManager, nullcontext
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
from typing import Any

from .runtime_state import installation_value


class ProjectError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, details: Any = None):
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details


ProjectError = installation_value("storage.error", ProjectError)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def within(path: Path, base: Path) -> Path:
    return within_resolved(path, base.resolve())


def within_resolved(path: Path, boundary: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(boundary):
        raise ProjectError("unsafe_path", "路径超出本实例允许的目录", 403)
    return resolved


def atomic_write(path: Path, content: bytes, *, prefix: str, create_only: bool = False,
                 commit_lock: AbstractContextManager | None = None) -> None:
    """Flush beside the target before taking an optional lock for the final name change."""
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=prefix, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        with commit_lock if commit_lock is not None else nullcontext():
            if not create_only:
                os.replace(name, path)
            elif os.name == "nt":
                # Windows rename refuses an existing name, including on exFAT.
                os.rename(name, path)
            else:
                # POSIX rename would overwrite a concurrent creator.
                os.link(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def write_snapshot(path: Path, document: dict, *, commit_lock: AbstractContextManager | None = None) -> None:
    """Store native inventory and formation snapshots as indented UTF-8 JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    atomic_write(path, raw, prefix=path.name + ".", commit_lock=commit_lock)
