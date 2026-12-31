"""Session-local task forms and local, non-overwriting Android exports."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import re

from .box_accounts import current
from .native_jobs import KINDS
from .storage import atomic_write, encode_json, within


class JobDrafts:
    """One instance per worker. Never persist drafts or carry an approval into a later run."""

    def __init__(self, root):
        self.root = root
        self._items = {}
        self._revision = 0

    def _owner(self):
        return current(self.root)[0]

    def list(self):
        owner = self._owner()
        return {"drafts": [{"id": key, "revision": rev, "kind": request["kind"]}
                           for (home, key), (rev, request, omitted) in self._items.items() if owner == home],
                "sessionOnly": True}

    def _key(self, name):
        if not re.fullmatch(r"[^\x00-\x1f\x7f]{1,96}", name) or name != name.strip():
            raise ValueError("任务草稿名须为 1～96 个字符，首尾不能有空白")
        return self._owner(), name

    def _read(self, key, revision=None):
        if key not in self._items:
            raise ValueError("当前账号和会话中没有该任务草稿")
        entry = self._items[key]
        if revision is not None and revision != entry[0]:
            raise ValueError("任务草稿修订号已变化，请重新读取")
        return entry

    def read(self, name):
        rev, request, omitted = self._read(self._key(name))
        return {"id": name, "revision": rev, "request": deepcopy(request),
                "omitted": list(omitted), "sessionOnly": True}

    def save(self, name, revision, request):
        key = self._key(name)
        if revision or key in self._items:
            self._read(key, revision)
        if key not in self._items and len(self._items) >= 64:
            raise ValueError("本会话已暂存 64 份任务，请先放弃不需要的草稿")
        if (not isinstance(request.get("kind"), str) or request["kind"] not in KINDS
                or set(request) - {"kind", "name", "hash", "options", "target", "fusion"}
                or any(not isinstance(request[k], str) for k in ("name", "hash", "target") if k in request)
                or not isinstance(request.get("fusion", {}), dict)
                or not isinstance(request.get("options", {}), dict) or len(encode_json(request)) > 256 * 1024):
            raise ValueError("请暂存单个任务的预检输入，不能携带计划、回执或实例标识，最大 256 KiB")
        saved = deepcopy(request)
        options = saved.get("options", {})
        omitted = [k for k in ("confirmRisks", "stormPodExchange") if k in options]
        for k in omitted:
            del options[k]
        self._revision += 1
        self._items[key] = self._revision, saved, omitted
        return {"id": name, "revision": self._revision, "omitted": list(omitted), "sessionOnly": True}

    def discard(self, name, revision):
        key = self._key(name)
        self._read(key, revision)
        del self._items[key]
        return {"id": name, "discarded": True}

    def resolve(self, args):
        if not ({"draftId", "draftRevision"} & args.keys()):
            return args
        if not {"draftId", "draftRevision"} <= args.keys():
            raise ValueError("使用任务草稿须同时提供 draftId 和 draftRevision")
        _, saved, omitted = self._read(self._key(args["draftId"]), args["draftRevision"])
        if saved["kind"] != args["kind"]:
            raise ValueError("任务类型与草稿不一致")
        if "stormPodExchange" in omitted and "stormPodExchange" not in args.get("options", {}):
            raise ValueError("兑换授权不会暂存，请显式设置本次 stormPodExchange 或另存普通周回草稿")
        result = deepcopy(saved)
        if "afterRunId" in args:
            # A continuation supplies its own length and budgets. Never reuse the
            # previous batch's count, approval or optional resource allowances.
            options = result.get("options", {})
            for key in ("count", "limits", "maxStormPods"):
                options.pop(key, None)
            tasks = options.get("tasks")
            if isinstance(tasks, list) and len(tasks) == 1 and isinstance(tasks[0], dict):
                fields = tasks[0].get("options")
                if isinstance(fields, dict):
                    fields.pop("原生自动战斗次数", None)
            result.pop("target", None)
        for field, value in args.items():
            if field == "options":
                result.setdefault("options", {}).update(value)
            elif field not in ("draftId", "draftRevision"):
                result[field] = value
        return result


def export_android(root: Path, layer, name, project_hash):
    """Write only into this instance. No arbitrary destination, raw BOX data or grants in the reply."""
    from .farm.mobile import export_grand

    if layer != "cn":
        raise ValueError("安卓冠位方案仅支持国服")
    raw = export_grand(root, name, project_hash)
    fingerprint = sha256(raw).hexdigest()
    folder = root / "config/Exports/AndroidGrand"
    path = folder / f"grand-{fingerprint[:20]}.json"
    if within(path, root) != path or path.is_symlink():
        raise ValueError("安卓导出目录或文件不能重定向")
    folder.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if not path.is_file() or path.stat().st_size != len(raw) or path.read_bytes() != raw:
            raise ValueError("同名导出文件已存在且内容不同，请先核对")
    else:
        atomic_write(path, raw, prefix=".grand-", create_only=True)
    return {"path": str(path), "bytes": len(raw), "sha256": fingerprint,
            "message": "含本队练度和账号核验信息，请只传至自己的手机。在国服冠位固定队中导入并重新确认额度。"}
