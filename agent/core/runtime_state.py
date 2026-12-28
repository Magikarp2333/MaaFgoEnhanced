"""Share only explicitly named objects between the Agent and package import paths.

The native host imports core.X and offline tools import agent.core.X. Both
names may be loaded in one interpreter. Device locks are process-wide, but
unrelated installations must never share authorizations or root task IDs.
"""
import os
from pathlib import Path
import sys
from types import ModuleType
from typing import TypeVar


T = TypeVar("T")
_ROOT = os.path.normcase(str(Path(__file__).resolve().parents[2]))
_KEY = "_maafgo_runtime_state"
# Both module names can first be imported concurrently. Publish the store once.
_store = vars(sys.modules.setdefault(_KEY, ModuleType(_KEY))).setdefault("values", {})


def process_value(key: str, initial: T) -> T:
    return _store.setdefault((None, key), initial)


def installation_value(key: str, initial: T) -> T:
    return _store.setdefault((_ROOT, key), initial)
