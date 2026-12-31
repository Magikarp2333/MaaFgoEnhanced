"""Local, account-scoped planning RPC. No game actions or remote requests."""
from __future__ import annotations

import json
from pathlib import Path
import time
from uuid import uuid4

from . import growth_data as model
from .box_accounts import current, inventory_lock
from .box_management import _revision
from .farm.box import _apply_overrides, load_box, normalize_box, read_snapshot
from .growth_data import require
from .stat_import import read_details
from .storage import EditorError, atomic_write, digest, within

MAX_BYTES = 16 * 1024 * 1024
STALE = "账号、BOX 或规划已变化，请重新读取。"


def _empty():
    return {"version": 1, "selected": "box", "profiles": {"box": {
        "name": "本机 BOX", "current": {}, "stock": {}, "copies": {},
        "plans": {"default": {"name": "方案 1", "targets": {}}}, "active": "default"}}}


def _file(home, name):
    path = home / "config/Farm/CN" / name
    require(within(path, home) == path, "规划目录或文件是符号链接，已停止操作。")
    return path


def _raw(home):
    path = _file(home, "growth.json")
    if not path.exists():
        return b""
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES+1)
    require(0 < len(raw) <= MAX_BYTES, "本地规划档为空或过大，请检查 growth.json。")
    return raw


def _doc(raw):
    if not raw:
        return _empty()
    try:
        doc = json.loads(raw)
        if doc["version"] == 1 and "box" in doc["profiles"] and doc["selected"] in doc["profiles"]:
            return doc
    except (ValueError, KeyError, TypeError, RecursionError):
        pass
    raise EditorError("growth_file", "本地规划档格式不兼容，已保留原文件。请检查 growth.json。")


def _encode(value):
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    require(len(raw) <= MAX_BYTES, "规划容量已满，请先清理不用的规划档。")
    return raw


def _live(home):
    try:
        box = load_box(home, allow_empty=True)
    except EditorError as exc:
        if (exc.code != "farm_box" or _file(home, "box.json").exists()
                or (home / "config/Inventory/player_servants.json").exists()):
            raise
        box = dict(servants={}, equips={}, mysticCodes={}, warnings=["还没有本机 BOX，可导入 Chaldea 或直接试算。"])
    details = read_details(home) or {}
    stock = model.stock_from(details.get("items") or {})
    if details.get("qp") is not None:
        stock["1"] = details["qp"]
    for sid, n in (details.get("coins") or {}).items():
        coin = model.data()["servants"].get(sid, {}).get("coin")
        if coin:
            stock[str(coin)] = n
    return box, stock


def _list(mapping):
    return [dict(id=key, name=row["name"]) for key, row in mapping.items()]


def _state(home, doc, key, plan, revision):
    db = model.data()
    profile = doc["profiles"][key]
    copies = profile["copies"]
    if key == "box":
        box, stock = _live(home)
        warnings = box["warnings"]
    else:
        box, stock = profile["box"], {}
        warnings = profile["warnings"]
    stock.update(profile["stock"])
    members = {str(sid): m for sid, m in box["servants"].items()}
    targets = profile["plans"][plan]["targets"]
    rows = []
    for sid in [*db["servants"], *copies]:
        base = copies.get(sid, sid)
        row = db["servants"][base]
        fields = model.extras(row, sid in copies)
        member = members.get(sid, {})
        start = model.box_levels(member, row, fields)
        start = model.levels({**start, **profile["current"].get(sid, {})}, fields)
        goal = model.at_least(start, model.levels(targets.get(sid, start), fields, defaults=start))
        name = row["name"]
        if sid in copies:
            name += f"（副本 {int(sid) % 100 + 1}）"
        rows.append(dict(id=int(sid), baseId=int(base), no=row["no"], name=name, rarity=row["rarity"],
                         owned=bool(member), planned=goal != start, lv=member.get("lv", 0), tdLv=member.get("tdLv", 0),
                         current=start, target=goal, extras=fields))
    rows.sort(key=lambda s: (not s["planned"], not s["owned"], -s["rarity"], s["no"], s["id"]))
    items, routes = model.materials(rows, stock, copies)

    def name(kind, i):
        return db["names"][kind].get(str(i)) or f"礼装 #{i}"

    equips = [dict(id=int(i), name=name("equips", i), lv=r["lv"], limitBreak=r["limitBreak"])
              for i, r in box["equips"].items()]
    codes = [dict(id=int(i), name=name("mysticCodes", i), lv=lv) for i, lv in box["mysticCodes"].items()]
    return dict(revision=revision, profile=key, plan=plan, profiles=_list(doc["profiles"]),
                plans=_list(profile["plans"]), servants=rows, items=items, routes=routes,
                warnings=warnings, equips=equips, mysticCodes=codes)


def _edit(home, doc, key, plan, args):
    profile = doc["profiles"][key]
    plans = profile["plans"]
    targets = plans[plan]["targets"]
    action = args["action"]
    if action == "deleteProfile":
        require(key != "box", "不能删除本机 BOX。")
        del doc["profiles"][key]
        return "box", doc["profiles"]["box"]["active"]
    if action == "renameProfile":
        require(key != "box", "仅可重命名独立规划档。")
        name = args.get("name")
        require(isinstance(name, str) and 1 <= len(name.strip()) <= 30, "规划档名称需为 1 至 30 个字符。")
        require(not any(p["name"] == name.strip() and k != key for k, p in doc["profiles"].items()),
                "规划档名称已存在。")
        profile["name"] = name.strip()
    elif action in ("createPlan", "renamePlan"):
        name = args.get("name")
        require(isinstance(name, str) and 1 <= len(name.strip()) <= 30, "方案名需为 1 至 30 个字符。")
        name = name.strip()
        require(not any(p["name"] == name and (action == "createPlan" or k != plan) for k, p in plans.items()),
                "方案名已存在。")
        if action == "createPlan":
            require(len(plans) < 5, "最多可保存 5 套方案。")
            plan = uuid4().hex
            plans[plan] = dict(name=name, targets={})
        else:
            plans[plan]["name"] = name
    elif action == "deletePlan":
        require(len(plans) > 1, "至少保留 1 套方案。")
        del plans[plan]
        plan = next(iter(plans))
    elif action in ("saveServant", "resetServant"):
        sid = str(args.get("id"))
        copies = profile["copies"]
        row = model.data()["servants"].get(copies.get(sid, sid))
        require(row, "从者编号无效。")
        if action == "resetServant":
            targets.pop(sid, None)
        else:
            fields = model.extras(row, sid in copies)
            baseline = (model.box_levels(_live(home)[0]["servants"].get(int(sid), {}), row, fields)
                        if key == "box" else profile["current"].get(sid, {}))
            previous = {**baseline, **profile["current"].get(sid, {})}
            start = model.levels(args.get("current"), fields, defaults=previous)
            goal = model.levels(args.get("target"), fields, defaults={**start, **targets.get(sid, {})})
            require(model.at_least(start, goal) == goal, "目标不能低于当前练度。")
            if key == "box":
                # Unedited fields continue to follow newly scanned values.
                profile["current"][sid] = {k: v for k, v in start.items() if baseline[k] != v}
            else:
                profile["current"][sid] = start
            if start == goal:
                targets.pop(sid, None)
            else:
                targets[sid] = goal
    elif action == "stock":
        item = str(args.get("id"))
        require(item in model.data()["items"], "素材编号无效。")
        count = model._num(args.get("count"))
        if key == "box" and _live(home)[1].get(item, 0) == count:
            profile["stock"].pop(item, None)
        else:
            profile["stock"][item] = count
    else:
        require(False, "不支持的规划操作。")
    return key, plan


def _commit(home, raw, previous, box):
    path = _file(home, "growth.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    if box is None:
        atomic_write(path, raw, prefix=".growth-")
        return
    target = _file(home, "box.json")
    overrides = _file(home, "overrides.json")
    if overrides.exists():
        normalize_box(_apply_overrides(box, read_snapshot(overrides), "CN"))
    content = _encode(box)
    if target.exists():
        require(target.stat().st_size <= 64 * 1024 * 1024, "现有 BOX 过大，无法备份。")
        backup = _file(home, f"box.before-chaldea-{uuid4().hex}.json")
        atomic_write(backup, target.read_bytes(), prefix=".backup-", create_only=True)
    atomic_write(path, raw, prefix=".growth-")
    try:
        atomic_write(target, content, prefix=".box-")
    except OSError:
        if previous:
            atomic_write(path, previous, prefix=".growth-")
        else:
            path.unlink()
        raise


class Growth:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.pending = None

    def _revision(self, home, raw):
        require(current(self.root)[0] == home, STALE)
        return digest(_revision(home).encode() + raw)

    def _preview(self, raw, revision, bound):
        self.pending = None
        profiles = model.profiles(raw)
        nonce = uuid4().hex
        self.pending = nonce, time.monotonic() + 300, revision, profiles
        users = [dict(index=i, label=f"账号 {i+1}", region="CN", servants=len(p["box"]["servants"]),
                      equips=len(p["box"]["equips"]), items=len(p["stock"]), plans=len(p["plans"]),
                      canApply=not bound and bool(model.battle_box(p)["servants"]), warnings=p["warnings"])
                 for i, p in profiles.items()]
        return dict(previewId=nonce, users=users, canApply=not bound)

    def _import(self, doc, args, revision, bound):
        pending, self.pending = self.pending, None
        require(pending and pending[0] == args.get("previewId") and time.monotonic() <= pending[1],
                "导入预览已过期，请重新选择文件。")
        require(pending[2] == revision, STALE)
        i = args.get("user")
        require(type(i) is int and i in pending[3], "请选择有效的国服账号。")
        profile = pending[3][i]
        box = None
        if args.get("applyBox") is True:
            require(not bound, "已绑定好友 ID，仅能导入独立规划档。")
            box = model.battle_box(profile)
            require(box["servants"], "缺少可用于配队的唯一从者。")
        key = uuid4().hex
        names = {p["name"] for p in doc["profiles"].values()}
        label = profile["name"]
        n = 1
        while profile["name"] in names:
            n += 1
            profile["name"] = f"{label} ({n})"
        doc["profiles"][key] = profile
        return key, profile["active"], box

    def handle(self, args):
        home, binding = current(self.root)
        raw = _raw(home)
        rev = self._revision(home, raw)
        action = args["action"]
        if action == "preview":
            return self._preview(args["bytes"], rev, bool(binding))
        doc = _doc(raw)
        box = None
        if action == "import":
            key, plan, box = self._import(doc, args, rev, binding)
        else:
            key = args.get("profile", doc["selected"])
            require(key in doc["profiles"], STALE)
            profile = doc["profiles"][key]
            plan = args.get("plan", profile["active"])
            require(plan in profile["plans"], STALE)
            if action == "read":
                state = _state(home, doc, key, plan, rev)
                require(self._revision(home, _raw(home)) == rev, STALE)
                return state
            require(args.get("revision") == rev and "profile" in args and "plan" in args, STALE)
            key, plan = _edit(home, doc, key, plan, args)
        doc["selected"] = key
        doc["profiles"][key]["active"] = plan
        updated = _encode(doc)
        state = _state(home, doc, key, plan, rev)
        with inventory_lock(home / "config/Inventory"):
            require(self._revision(home, _raw(home)) == rev, STALE)
            _commit(home, updated, raw, box)
            state["revision"] = self._revision(home, updated)
        return state
