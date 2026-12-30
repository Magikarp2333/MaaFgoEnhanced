"""Resolve the installation separately from a worker's private data directory."""
from __future__ import annotations

import os
from pathlib import Path

_INSTALL = Path(__file__).resolve().parents[2]
_INSTANCE = "MAAFGO_INSTANCE_ROOT"


def program_root(root: Path | str) -> Path:
    """Only direct, explicitly marked children of this installation can share it.

    A marker is an opt-in, never a path to load code from. Existing standalone
    projects (including other copies under Instances) keep their own runtime.
    """
    root = Path(root)
    if root.parent == _INSTALL / "Instances":
        marker = root / ".shared-runtime"
        if marker.is_file() and not marker.is_symlink() and root.resolve() == root:
            return _INSTALL
    return root


def instance_root() -> Path:
    """Default for native actions which receive no explicit project argument."""
    value = os.environ.get(_INSTANCE)
    if value is None:
        return _INSTALL
    root = Path(value)
    if root == _INSTALL or program_root(root) != _INSTALL:
        # Never silently route a shared worker to the main account.
        raise ValueError("共享实例目录无效，请检查 Instances 下的 .shared-runtime 标记")
    return root


def worker_environment(env: dict, root: Path) -> dict:
    root = Path(root)
    result = env.copy()
    result.pop(_INSTANCE, None)
    if program_root(root) != root:
        result[_INSTANCE] = str(root)
    return result


def enter_workshop(root: Path) -> None:
    """Bind Flutter's dedicated Python child before importing editor modules."""
    os.environ.pop(_INSTANCE, None)
    if program_root(root) != root:
        os.environ[_INSTANCE] = str(root)
        os.chdir(root)
