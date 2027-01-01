"""Project-bound Box correction + offline-first Laplace search. No device actions."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from threading import RLock

from .box_scan import inventory_lock, load, rules, save_report, valid
from .box_accounts import current, data_root
from . import data_import
from .farm.box import load_box, read_snapshot, _apply_overrides, normalize_box
from .farm.laplace import PublicData, Rejected, PIN
from .farm import bridge
from .farm.planner import settings
from .farm.session import FarmSearch
from .storage import EditorError, digest, within

EDITABLE = {
    "servants": ("lv", "limitCount", "tdLv", "skillLvs", "appendLvs", "atkFou", "hpFou"),
    "equips": ("lv", "limitBreak"),
    "mysticCodes": ("lv",),
}


def _require(condition, message):
    if not condition:
        raise EditorError("box_input", message, 422)


def _revision(root):
    root = data_root(root)
    files = ["Inventory/player_servants.json", "Inventory/player_equips.json", "Inventory/box_cn.json", "Inventory/stat_cn.json",
             "Inventory/farm_progress_cn.json",
             "BattleEditor/ai-team/training.json", "Farm/CN/box.json", "Farm/CN/overrides.json"]
    state = [str(root)]
    for name in files:
        path = within(root / "config" / name, root)
        state.append((name, path.stat().st_mtime_ns, path.stat().st_size) if path.exists() else (name, None))
    return digest(json.dumps(state).encode())


class BoxManagement:
    def __init__(self, server):
        self.server = server
        self.root = Path(server.root).resolve()
        self.lock = RLock()
        self.search = None
        self.pending = None

    @property
    def path(self):
        root = data_root(self.root)
        return within(root / "config/Farm/CN/overrides.json", root)

    def _overrides(self, path):
        return read_snapshot(path) if path.exists() else {"region": "CN"}

    def _display(self):
        profile, account = current(self.root)
        revision = _revision(profile)
        observed = load(profile)
        overrides = self._overrides(within(profile / "config/Farm/CN/overrides.json", profile))
        catalog = self.server.catalog()
        try:
            effective = load_box(profile, allow_empty=True)
        except EditorError as exc:
            if exc.code != "farm_box" or (profile/"config/Farm/CN/box.json").exists():
                raise
            if (profile/"config/Inventory/player_servants.json").exists():
                raise
            effective = {"servants": {}, "equips": {}, "mysticCodes": {}, "warnings": [exc.message]}
        run_path = within(profile / "config/Inventory/box_run_cn.json", profile)
        run = json.loads(run_path.read_bytes()) if run_path.exists() else None
        public = PublicData(self.root, offline=True)
        try:
            compiled = bridge.available(public.installation)
            if compiled:
                bridge.verify(compiled)
            engine = bool(compiled) or all((public.release/"engine"/name).is_file() for name in PIN)
        except (ValueError, OSError):
            engine = False
        from .stat_import import account_cost
        result = {"revision": revision, "instance": self.root.name, "account": account,
                  "costMax": account_cost(self.root),
                  "dataImport": data_import.summary(profile),
                  "engine": engine,
                  "warnings": effective["warnings"], "run": run, "last": observed.get("lastScan"),
                  "fields": EDITABLE, "coverage": {}}
        for kind, keys in EDITABLE.items():
            lookup = {int(c["id"]): c for c in catalog[kind]}
            table = effective[kind]
            rows = []
            patches = overrides.get(kind, {})
            known = {k: 0 for k in keys}
            for sid in (sorted(lookup) if kind == "mysticCodes" else sorted(table)):
                item = lookup.get(sid, {})
                raw = {"lv": table.get(sid)} if kind == "mysticCodes" else table[sid]
                unknown = set(raw.get("uncertain", []))
                fields = {k: raw.get(k) for k in keys if k not in unknown and raw.get(k) is not None}
                manual = patches.get(str(sid)) if isinstance(patches, dict) else None
                for k in fields:
                    known[k] += 1
                meta = observed[kind].get(str(sid), {}).get("_observed", {})
                rows.append({"id": sid, "name": item.get("name") or str(sid),
                             "class": item.get("classKey", ""), "no": item.get("collectionNo"),
                             "image": item.get("image"), "rarity": item.get("rarity"),
                             "values": fields, "missing": [k for k in keys if k not in fields],
                             "manual": list(manual) if isinstance(manual, dict) else (["lv"] if manual else []),
                             "observed": meta, "skillIds": raw.get("skillIds"), "tdId": raw.get("tdId"),
                             "cnAssumed": raw.get("cnAssumed", [])})
            result[kind] = rows
            result["coverage"][kind] = known
        result["quests"] = [{"id": int(qid), "name": rules()["quests"].get(qid, {}).get("name", qid),
                            "state": entry.get("state"), "phase": entry.get("phase")}
                           for qid, entry in observed["quests"].items()]
        if revision != _revision(self.root):
            raise EditorError("box_changed", "扫描结果已更新，请刷新 Box。", 409)
        return result

    def _correct(self, body):
        kind, sid, fields = (body.get(k) for k in ("kind", "id", "fields"))
        _require(isinstance(kind, str) and kind in EDITABLE and type(sid) is int and sid > 0, "条目或类型无效")
        _require(isinstance(fields, dict) and fields and fields.keys() <= set(EDITABLE[kind]), "字段无效")
        _require(all(v is None or valid(kind, k, v) for k,v in fields.items()), "请核对等级、技能数量和数值范围")
        profile = data_root(self.root)
        path = within(profile / "config/Farm/CN/overrides.json", profile)
        box = load_box(profile)
        if kind == "mysticCodes":
            _require(any(r["id"] == sid for r in self.server.catalog()[kind]), "御主礼装编号无效")
        else:
            _require(sid in box[kind], "只能修正确认持有的对象")
        with inventory_lock(profile / "config/Inventory"):
            if data_root(self.root) != profile or body.get("revision") != _revision(profile):
                raise EditorError("box_changed", "库存或练度已变化，请刷新再保存。", 409)
            patch = self._overrides(path)
            table = patch.setdefault(kind, {})
            _require(isinstance(table, dict), "现有覆盖文件使用数组，请先转为 ID 索引格式")
            key = str(sid)
            if kind == "mysticCodes":
                if fields["lv"] is None:
                    table.pop(key, None)
                else:
                    table[key] = fields["lv"]
            else:
                item = table.setdefault(key, {})
                for k,v in fields.items():
                    if v is None:
                        item.pop(k, None)
                    else:
                        item[k] = v
                if not item:
                    table.pop(key, None)
            # Validate all previous overrides as well. No update is made to the imported/observed files.
            base = {k: deepcopy(v) for k,v in box.items() if k != "warnings"}
            base["mysticCodes"] = {str(k): v for k,v in base["mysticCodes"].items()}
            normalize_box(_apply_overrides(base, patch, "CN"))
            path.parent.mkdir(exist_ok=True, parents=True)
            if path.exists():
                save_report(path.with_suffix(".json.bak"), path.read_bytes())
            save_report(path, json.dumps(patch, ensure_ascii=False, indent=2).encode())
        return self._display()

    def call(self, action, args):
        # Adapter for FarmSearch.prepare. Only server-side validated plans reach this path.
        _require(action == "create_project", "操作不支持")
        check = self.server.validate(args["data"])
        _require(check["valid"], "作业校验未通过")
        return self.server.storage.save_battle(args["name"], args["data"], create=True)

    def dispatch(self, method, name, body):
        try:
            if method == "POST" and name == "weekly":
                from .weekly_progress import account_plan
                _require(isinstance(body, dict), "周常请求无效")
                return account_plan(getattr(self, "root", None), body)
            with self.lock:
                if method == "GET" and name == "":
                    return self._display()
                if method == "GET" and name == "account":
                    return {"account": current(self.root)[1]}
                if method == "GET" and name == "current":
                    return self.search.status() if self.search else {"status": "idle"}
                if method == "GET" and name == "snapshot":
                    from .stat_import import read_details
                    profile, account = current(self.root)
                    return {"tag": account and account["tag"], "details": read_details(profile) if account else None}
                if method == "POST" and name in ("import-preview", "snapshot-preview"):
                    self.pending = None
                    _require(isinstance(body, bytes), "请提供完整的登录 JSON。")
                    self.pending = data_import.preview_login(self.root, body, self.server.catalog(), _revision,
                                                             snapshot=name == "snapshot-preview")
                    return self.pending.public
                _require(method == "POST" and isinstance(body, dict), "Box 请求无效")
                if name == "import-plan":
                    return data_import.share(self.root, body.get("scope"))
                if name == "import-confirm":
                    if not self.pending or self.pending.key != body.get("previewId"):
                        raise EditorError("box_preview_missing", "请重新预览数据后再确认。", 409)
                    preview, self.pending = self.pending, None
                    return preview.commit(self.root, body["previewId"], _revision)
                if name == "edit":
                    return self._correct(body)
                if name in ("quest", "search"):
                    q, phase = body.get("questId"), body.get("phase")
                    opts = settings("cn", q, phase, body.get("options", {}))
                    if name == "quest":
                        return PublicData(self.root, offline=opts["offline"]).describe(q, phase)
                    if self.search and self.search.thread.is_alive():
                        raise EditorError("farm_busy", "已有配队搜索进行中", 409)
                    self.search = FarmSearch(self.root, "cn", {"questId": q, "phase": phase,
                                                              "options": body.get("options", {})})
                    self.search.thread.start()
                    return self.search.status()
                _require(self.search and body.get("searchId") == self.search.state["searchId"], "搜索结果已失效")
                if name == "save":
                    return self.search.prepare(self)
                _require(name in ("status", "cancel"), "无此操作")
                return self.search.status(cancel=name == "cancel")
        except (ValueError, Rejected) as exc:
            raise EditorError("box_request", str(exc), 422) from exc
