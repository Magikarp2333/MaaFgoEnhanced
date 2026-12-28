# -*- coding: utf-8 -*-
"""羁绊补齐自动记忆的稳定键与本地持久化。"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone


if __package__ and __package__.endswith(".custom"):
    from ..modules.bond import memory
else:
    import sys
    from pathlib import Path

    _agent = str(Path(__file__).resolve().parents[1])
    if _agent not in sys.path:
        sys.path.insert(0, _agent)
    from modules.bond import memory


SCHEMA_VERSION = memory.SCHEMA_VERSION
MAX_ENTRIES = memory.MAX_ENTRIES
OPTIMIZER_VERSION = memory.OPTIMIZER_VERSION
MAX_AGE_SECONDS = memory.MAX_AGE_SECONDS
_canonical_json = memory._canonical_json
data_fingerprint = memory.data_fingerprint
build_task_key = memory.build_task_key
formation_signature = memory.formation_signature


class BondCompletionMemory:
    def __init__(self, path):
        self.path = os.fspath(path)

    def _read(self):
        if not os.path.isfile(self.path):
            return {"schema_version": SCHEMA_VERSION, "entries": {}}
        with open(self.path, encoding="utf-8-sig") as stream:
            document = json.load(stream)
        return memory.validate_document(document)

    def get(self, task_key):
        entry = self._read()["entries"].get(str(task_key))
        return memory.active_signature(entry, datetime.now(timezone.utc), max_age=MAX_AGE_SECONDS)

    def put(self, task_key, signature):
        # 先经过统一校验和归一化，避免把部分识别结果写入缓存。
        signature = formation_signature(
            signature.get("servants", []), signature.get("equips", [])
        )
        document = self._read()
        memory.update_entries(document, task_key, signature, datetime.now(timezone.utc), limit=MAX_ENTRIES)
        directory = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(directory, exist_ok=True)
        temporary = f"{self.path}.{os.getpid()}.tmp"
        try:
            with open(temporary, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(document, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)
