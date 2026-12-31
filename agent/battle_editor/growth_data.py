"""Offline Chaldea planning. Only numeric game fields and plan titles leave the importer."""
from __future__ import annotations

from collections import Counter, defaultdict
from functools import lru_cache
from io import BytesIO
import json
import math
from pathlib import Path
import zipfile
import zlib

from .capture_inventory import MAX_CAPTURE_BYTES, _integer, _unique_keys
from .farm.box import normalize_box
from .farm.chaldea_box import project_chaldea
from .storage import EditorError


def require(ok, message="备份中的数据格式不正确，请重新导出 Chaldea 用户数据。"):
    if not ok:
        raise EditorError("growth_input", message, 422)


@lru_cache(maxsize=1)
def data():
    base = Path(__file__).resolve().parent
    db = json.loads((base.parent / "modules/enhancement/growth_cn.json").read_bytes())
    require(db["version"] == 1, "请更新国服养成数据。")
    db["names"] = {"equips": {str(eid): db["equipNames"][no] for no, eid in db["equips"].items()},
                   "mysticCodes": db["mysticNames"]}
    db["catalog"] = {
        "servants": [dict(collectionNo=row["no"], id=int(sid), rarity=row["rarity"])
                     for sid, row in db["servants"].items()],
        "equips": [dict(collectionNo=int(no), id=eid) for no, eid in db["equips"].items()],
    }
    db["ids"] = {str(row["no"]): sid for sid, row in db["servants"].items()}
    return db


def _num(value, low=0, high=10**12):
    require(type(value) is int and low <= value <= high, f"数值应为 {low} 到 {high} 之间的整数。")
    return value


def _table(value, limit=10000):
    require(isinstance(value, dict) and len(value) <= limit)
    return value


def _slots(values, size):
    require(isinstance(values, list) and len(values) == size, f"请填写全部 {size} 项技能等级。")
    return [_num(n, 0, 10) for n in values]


def extras(row, duplicate=False):
    fields = [("grail", "圣杯转临次数", 0, len(row["grail"]))]
    if not duplicate:
        fields.append(("bondLimit", "羁绊上限", 10, 10 + len(row["bond"])))
    for suffix, stars, cap in (("3", "三星", 20), ("", "四星", 50), ("5", "五星", 10)):
        for kind, label in (("Hp", "HP"), ("Atk", "ATK")):
            fields.append((f"fou{kind}{suffix}", f"{stars}芙芙 · {label}", 0, cap))
    if not duplicate:
        fields.extend(("costume:" + code, "灵衣 · " + entry["name"], 0, 1)
                      for code, entry in row["costumes"].items())
    return [dict(key=key, label=label, min=lo, max=hi) for key, label, lo, hi in fields if hi > lo]


def levels(raw, fields, *, defaults=None, imported=False):
    """Neutral, detached values. Skill 0 is locked. Chaldea's old append array had three slots."""
    _table(raw)
    if imported:
        costumes = _table(raw.get("costumes", {}))
        raw = dict(raw, **{"costume:" + k: v for k, v in costumes.items()})
        raw.setdefault("ascension", 0)
        raw.setdefault("skills", [1] * 3)
        raw.setdefault("appendSkills", [0] * 5)
        if isinstance(raw["appendSkills"], list) and len(raw["appendSkills"]) == 3:
            raw["appendSkills"] = raw["appendSkills"] + [0, 0]
    result = {"ascension": _num(raw.get("ascension"), 0, 4),
              "skills": _slots(raw.get("skills"), 3), "appendSkills": _slots(raw.get("appendSkills"), 5)}
    for field in fields:
        key, low, high = field["key"], field["min"], field["max"]
        value = raw.get(key, (defaults or {}).get(key, low))
        if imported and key in ("grail", "bondLimit"):
            value = max(low, min(high, _num(value, 0, 30)))
        result[key] = _num(value, low, high)
    return result


def at_least(current, goal):
    return {k: [max(x, y) for x, y in zip(v, goal[k])] if isinstance(v, list) else max(v, goal[k])
            for k, v in current.items()}


def box_levels(member, row, fields):
    lv = member.get("lv", 1)
    raw = dict(ascension=member.get("limitCount", 0), skills=member.get("skillLvs", [0]*3),
               appendSkills=member.get("appendLvs", [0]*5), bondLimit=member.get("bond_limit", 10),
               grail=sum(lv > cap for cap in row["grailLevels"][:-1]))
    for key, kind in (("hpFou", "Hp"), ("atkFou", "Atk")):
        n = member.get(key, 0)
        raw["fou" + kind + "3"] = min(1000, n) // 50
        raw["fou" + kind] = min(1000, max(0, n-1000)) // 20
        raw["fou" + kind + "5"] = max(0, n-2000) // 100
    return levels(raw, fields, imported=True)


def costs(row, cur, target, duplicate=False):
    result = Counter()

    def add(steps, before, after):
        for step in steps[before:after]:
            result.update(step)

    add(row["ascension"], cur["ascension"], target["ascension"])
    for a, b in zip(cur["skills"], target["skills"]):
        add(row["skill"], max(0, a-1), max(0, b-1))
    for a, b in zip(cur["appendSkills"], target["appendSkills"]):
        add(row["append"], max(int(duplicate), a), b)
    add(row["grail"], cur.get("grail", 0), target.get("grail", 0))
    if not duplicate:
        add(row["bond"], cur.get("bondLimit", 10)-10, target.get("bondLimit", 10)-10)
        for code, entry in row["costumes"].items():
            key = "costume:" + code
            if target[key] and not cur[key]:
                result.update(entry["cost"])
    for key, item_id in data()["fou"].items():
        result[str(item_id)] += target[key] - cur[key]
    return +result


def _routes(demand, drops, names):
    """Cover expected drops for all deficits together, counting each quest run once."""
    if not demand:
        return []
    quests, rates = {}, defaultdict(dict)
    for item in demand:
        for q in drops[item]:
            key = (q["questId"], q["phase"])
            quests[key] = q
            rates[key][item] = q["rate"]
    counts = Counter()
    # Use a feasible single-material plan as an upper bound and offline fallback.
    for item, n in demand.items():
        have = sum(rates[k].get(item, 0) * count for k, count in counts.items())
        if have < n:
            q = drops[item][0]
            counts[q["questId"], q["phase"]] += math.ceil((n-have) / q["rate"])
    if len(demand) > 1:
        try:
            import highspy
            solver = highspy.Highs()
            solver.silent()
            solver.setOptionValue("time_limit", 0.4)
            solver.setOptionValue("mip_rel_gap", 0.01)
            for q in quests.values():
                solver.addVariable(obj=float(q["ap"]), type=highspy.HighsVarType.kInteger)
            for item, n in demand.items():
                coeffs = {j: rates[k][item] for j, k in enumerate(quests) if item in rates[k]}
                solver.addRow(float(n), highspy.kHighsInf, len(coeffs), list(coeffs), list(coeffs.values()))
            solver.run()
            sol = solver.getSolution()
            if sol.value_valid and all(math.isfinite(v) and v >= -1e-6 for v in sol.col_value):
                candidate = {k: round(v) for k, v in zip(quests, sol.col_value) if v > 0.5}
                if (sum(quests[k]["ap"] * n for k, n in candidate.items())
                        <= sum(quests[k]["ap"] * n for k, n in counts.items())
                        and all(sum(rates[k].get(i, 0)*x for k, x in candidate.items()) >= n-1e-6
                                for i, n in demand.items())):
                    counts = candidate
        except (ImportError, OSError, RuntimeError, AttributeError, TypeError):
            pass  # Installations without a compatible solver can still estimate runs.
    routes = []
    for k, runs in counts.items():
        q = quests[k]
        label = " · ".join(dict.fromkeys(filter(None, [q["chapter"], q["spot"], q["name"]])))
        routes.append(dict(name=" ".join(label.split()), questId=q["questId"], phase=q["phase"],
                           itemId=int(next(iter(rates[k]))), itemName="、".join(names[i] for i in rates[k]),
                           runs=runs, ap=q["ap"]))
    return sorted(routes, key=lambda route: -route["runs"] * route["ap"])


def materials(servants, stock, copies):
    """Aggregate across the whole plan before subtracting the shared inventory."""
    sources = defaultdict(list)
    db = data()
    for servant in servants:
        if servant["planned"]:
            demand = costs(db["servants"][str(servant["baseId"])], servant["current"], servant["target"],
                           str(servant["id"]) in copies)
            for item, n in demand.items():
                sources[item].append({"name": servant["name"], "need": n})
    items, demand = [], {}
    for item, name in db["items"].items():
        needed = sum(row["need"] for row in sources[item])
        have = _num(stock.get(item, 0))
        missing = max(0, needed - have)
        items.append(dict(id=int(item), name=name, need=needed, have=have, missing=missing, sources=sources[item]))
        if missing and db["drops"].get(item):
            demand[item] = missing
    return items, _routes(demand, db["drops"], db["items"])


def stock_from(raw):
    return {k: _num(v) for k, v in _table(raw, 50000).items() if k in data()["items"]}


def _profile(user, index):
    db = data()
    servants = _table(user.setdefault("servants", {}), 2000)
    duplicates = _table(user.get("dupServantMapping", {}))
    _table(user.get("craftEssences", {}))
    _table(user.get("mysticCodes", {}), 500)
    ids, copies, current, notices = {}, {}, {}, []
    for key, status in servants.items():
        cur = _table(_table(status).get("cur", {}))
        status["cur"] = cur
        if cur.get("favorite") is not True:
            continue
        base = db["ids"].get(str(duplicates.get(key, key)))
        if not base:
            continue
        sid = base
        if key in duplicates:
            sid = str(1_000_000_000 + _num(_integer(key), 1, 999_999_999))
            copies[sid] = base
        require(sid not in current)
        ids[key] = sid
        current[sid] = levels(cur, extras(db["servants"][base], key in duplicates), imported=True)
        if "appendSkills" in cur:
            cur["appendSkills"] = current[sid]["appendSkills"]
    raw = project_chaldea(user, db["catalog"], db["servants"], notices,
                          copies={k: int(v) for k, v in ids.items() if k in duplicates})
    box = normalize_box(raw, allow_empty=True)
    notices.extend(box.pop("warnings"))
    if copies:
        notices.append("同名个体分别规划，战斗 BOX 排除重复从者。")
    groups = user.get("plans")
    if groups is None:
        groups = [{"servants": g} for g in user.get("svtPlanGroups", [])]
    require(isinstance(groups, list) and len(groups) <= 5)
    plans = {}
    for i, group in enumerate(groups or [{}]):
        entries = _table(_table(group).get("servants", {}))
        title = group.get("title")
        name = " ".join(title.split())[:30] if isinstance(title, str) else ""
        if not name or any(p["name"] == name for p in plans.values()):
            name = f"方案 {i+1}"
            while any(p["name"] == name for p in plans.values()):
                name += "·"
        targets = {}
        for key, goal in entries.items():
            if key in ids:
                sid = ids[key]
                fields = extras(db["servants"][copies.get(sid, sid)], sid in copies)
                target = at_least(current[sid], levels(goal, fields, imported=True))
                if target != current[sid]:
                    targets[sid] = target
        plans[str(i)] = dict(name=name, targets=targets)
    active = str(_num(user.get("curSvtPlanNo", 0), 0, 4))
    stock = stock_from(user.get("items", {}))
    if not (current or stock or box["equips"] or box["mysticCodes"]):
        return None
    return dict(name=f"Chaldea · 账号 {index+1}", plans=plans, active=active if active in plans else "0",
                current=current, stock=stock, box=box, copies=copies, warnings=notices)


def battle_box(profile):
    box = profile["box"]
    copies = profile["copies"]
    excluded = set(copies) | set(copies.values())
    return {**box, "servants": {str(k): v for k, v in box["servants"].items() if str(k) not in excluded}}


def _unpack(raw):
    require(0 < len(raw) <= MAX_CAPTURE_BYTES, "备份为空或过大。")
    if raw.startswith(b"PK"):
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            files = [e for e in archive.infolist() if not e.is_dir()
                     and "__MACOSX" not in e.filename.split("/") and e.filename.split("/")[-1] == "userdata.json"]
            require(len(files) == 1, "请选择仅包含一份 userdata.json 的 Chaldea ZIP 备份。")
            entry = files[0]
            require(0 < entry.file_size <= MAX_CAPTURE_BYTES and not (entry.flag_bits & 1)
                    and entry.compress_type in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED),
                    "请使用未加密且用户数据不超过 64 MiB 的 ZIP 文件。")
            with archive.open(entry) as stream:
                raw = stream.read(MAX_CAPTURE_BYTES + 1)
            require(len(raw) == entry.file_size)
    doc = _table(json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_keys))
    users = doc.get("users", [doc])
    require(isinstance(users, list) and 0 < len(users) <= 50)
    return users


def profiles(raw):
    try:
        users = _unpack(raw)
    except (ValueError, OSError, zipfile.BadZipFile, RuntimeError, EOFError, zlib.error):
        raise EditorError("growth_input", "无法读取备份，请选择 Chaldea 用户 JSON 或 ZIP。", 422) from None
    results = {}
    for i, user in enumerate(users):
        if isinstance(user, dict) and str(user.get("region", "")).upper() == "CN":
            try:
                profile = _profile(user, i)
                if profile:
                    results[i] = profile
            except (KeyError, AttributeError, TypeError, ValueError, EditorError, RecursionError):
                raise EditorError("growth_input", f"账号 {i+1} 的 BOX 或方案数据无效，请检查备份。", 422) from None
    require(results, "未找到国服账号。请选择含 CN 账号的 Chaldea 用户备份。")
    return results
