"""Resolve the installation separately from a worker's private data directory."""
from __future__ import annotations

import os
from pathlib import Path
import sys

_INSTALL = Path(__file__).resolve().parents[2]
_INSTANCE = "MAAFGO_INSTANCE_ROOT"


def _mac_app_data() -> Path | None:
    # Detect the installed payload by layout, not the .app name or its location.
    if (sys.platform != "darwin" or _INSTALL.parts[-3:] != ("Contents", "Resources", "MaaFgo")
            or _INSTALL.parents[2].suffix.lower() != ".app"):
        return None
    root = Path.home().resolve() / "Library/Application Support/MaaFgo Enhanced"
    if root.resolve() != root or root.is_relative_to(_INSTALL.parents[2]):
        raise ValueError("MaaFgo 数据目录不能重定向或位于应用程序包内")
    return root


_APP_DATA = _mac_app_data()


def installation_data_root(program: Path | None = None) -> Path:
    """The primary writable directory, shared by optional runtime installations."""
    if program is None or program == _INSTALL:
        return _APP_DATA or _INSTALL
    return program


def program_root(root: Path | str) -> Path:
    """Resolve the main profile and explicitly marked children to this program.

    A marker is an opt-in, never a path to load code from. Existing standalone
    projects (including other copies under Instances) keep their own runtime.
    """
    root = Path(root)
    primary = installation_data_root()
    if root == primary:
        return _INSTALL
    if root.parent == primary / "Instances":
        marker = root / ".shared-runtime"
        if marker.is_file() and not marker.is_symlink() and root.resolve() == root:
            return _INSTALL
    return root


def worker_program(root: Path) -> Path:
    """A packaged App only runs bundled code and never uses its bundle as data."""
    root = Path(root)
    program = program_root(root)
    if _APP_DATA is not None and program == root:
        raise ValueError("Mac 版仅支持应用数据目录及其 Instances 下带 .shared-runtime 的实例")
    return program


def instance_root() -> Path:
    """Default for native actions which receive no explicit project argument."""
    value = os.environ.get(_INSTANCE)
    if value is None:
        return installation_data_root()
    root = Path(value)
    if root == _INSTALL or program_root(root) != _INSTALL:
        # Never silently route a shared worker to the main account.
        raise ValueError("共享实例目录无效，请检查 Instances 下的 .shared-runtime 标记")
    return root


def worker_environment(env: dict, root: Path) -> dict:
    root = Path(root)
    result = env.copy()
    result.pop(_INSTANCE, None)
    if worker_program(root) != root:
        result[_INSTANCE] = str(root)
    return result


def enter_workshop(root: Path) -> None:
    """Bind Flutter's dedicated Python child before importing editor modules."""
    os.environ.pop(_INSTANCE, None)
    if worker_program(root) != root:
        os.environ[_INSTANCE] = str(root)
        os.chdir(root)
