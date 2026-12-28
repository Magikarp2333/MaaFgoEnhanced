"""Shared error contract, path boundaries and single-file replacement for local modules."""
from datetime import datetime, timezone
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


def atomic_write(path: Path, content: bytes, *, prefix: str) -> None:
    """Write beside the destination and flush before replacing. The caller owns the directory lock."""
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=prefix, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
