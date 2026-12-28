"""CN screen observations shared by the scanner, editor and farm planner."""
from __future__ import annotations

import json
import re
import time
import unicodedata
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

if __package__ and __package__.endswith(".modules.box"):
    from ...core.accounts import data_root
    from ...core.storage import ProjectError, atomic_write, utc_now, within
    from ...inventory_lock import inventory_lock
else:
    from core.accounts import data_root
    from core.storage import ProjectError, atomic_write, utc_now, within
    from inventory_lock import inventory_lock

FILE = "config/Inventory/box_cn.json"
KINDS = ("servants", "equips", "mysticCodes", "quests")
FIELDS = {
    "servants": {"lv": (1, 120), "cap": (1, 120), "limitCount": (0, 4), "tdLv": (1, 5),
                 "atkFou": (0, 3000), "hpFou": (0, 3000), "bond_level": (0, 20), "bond_limit": (1, 20),
                 "bondValue": (0, 1_000_000_000)},
    "equips": {"lv": (1, 100), "cap": (1, 100)},
    "mysticCodes": {"lv": (1, 10)},
    "quests": {"phase": (0, 999)},
}


@lru_cache(maxsize=1)
def rules():
    return json.loads(Path(__file__).with_name("box_cn.json").read_bytes())


def key(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"[\W_]", "", text)


@lru_cache(maxsize=1)
def quest_index():
    index = defaultdict(list)
    for qid, q in rules()["quests"].items():
        index[key(q["name"])].append(qid)
    return index


def quest_row(text, status, stage, identify=None):
    """Exact title only. A clipped suffix can change the identity of a rank-up."""
    text = key(text).replace("强化任务", "强化关卡")
    ids = quest_index().get(text, [])
    if len(ids) > 1 and identify is not None:
        quests = rules()["quests"]
        owner = identify({sid for qid in ids for sid in quests[qid]["owners"]})
        ids = [qid for qid in ids if owner in quests[qid]["owners"]]
    if len(ids) != 1 or status not in ("completed", "available", "locked", "stage"):
        return None
    qid = ids[0]
    q = rules()["quests"][qid]
    if (stage == "interlude") != (q["type"] == "friendship"):
        return None
    if stage == "rank" and not text.startswith("强化关卡"):
        return None
    return qid, {"state": "available" if status == "stage" else status,
                 "phase": q["final"] if status == "completed" else 0}


def enrich(kind, identity, values):
    """Infer only from the cap of the specific CN record, never from the portrait."""
    result = dict(values)
    cap = result.get("cap")
    if cap and kind == "servants":
        limits = rules()[kind].get(str(identity), {}).get("caps", {})
        matched = [int(n) for n, v in limits.items() if cap == v]
        if len(matched) == 1:
            result["limitCount"] = matched[0]
        elif set(limits) == set("01234") and cap > max(limits.values()) and cap % 2 == 0:
            result["limitCount"] = 4
    if cap and kind == "equips":
        maximum = rules()[kind].get(str(identity))
        if maximum and maximum > 1 and cap <= maximum:
            result["limitBreak"] = cap == maximum
    return result


def resolve(sid, row, quests, now=None, *, assume_open=True):
    """Resolve CN kit IDs, never turning the release calendar into quest history."""
    now = time.time() if now is None else now
    svt = rules()["servants"].get(str(sid))
    if not svt:
        return {}

    def cleared(qid, phase):
        q = rules()["quests"].get(str(qid))
        if not q or not 0 < q["open"] <= now or phase > q["final"]:
            return False
        record = quests.get(str(qid))
        if record is not None:
            return record.get("state") == "completed" and record.get("phase", 0) >= q["final"]
        # Ordinary story progression and temporary event unlocks are account-specific.
        return assume_open and (q["type"] == "friendship" or q["name"].startswith("强化关卡"))

    def eligible(v):
        if v.get("unsupported") or v.get("condLimitCount", 0) > (row.get("limitCount") or 0):
            return False
        if v.get("condLv", 0) > (row.get("lv") or 0):
            return False
        if v.get("condQuestId") and not cleared(v["condQuestId"], v.get("condQuestPhase", 0)):
            return False
        groups = defaultdict(list)
        for c in v.get("conditions", []):
            valid = False
            if c["kind"] == "questClear":
                valid = cleared(c["target"], 0)
            elif c["kind"] == "svtLimit" and c["target"] == int(sid):
                valid = (row.get("limitCount") or 0) >= c["value"]
            groups[c["group"]].append(valid)
        return not groups or any(all(g) for g in groups.values())

    chosen = [0] * 4
    for slot in range(4):
        versions = [v for v in svt["versions"] if v["slot"] == slot]
        # An explicit base form, costume or tied variant is never inferred here.
        options = [v for v in versions if eligible(v)]
        if not options:
            continue
        priority = max(v["priority"] for v in options)
        top = [v for v in options if v["priority"] == priority]
        if len(top) == 1 and (top[0].get("condQuestId") or top[0].get("conditions")):
            chosen[slot] = top[0]["id"]
    result = {}
    if chosen[0]:
        result["tdId"] = chosen[0]
    if any(chosen[1:]):
        result["skillIds"] = chosen[1:]
    return result


def apply_versions(sid, member, quests, now=None):
    """Use explicit IDs first, then recorded clears, then eligible CN defaults."""
    now = time.time() if now is None else now
    chosen = resolve(sid, member, quests, now)
    known = resolve(sid, member, quests, now, assume_open=False)
    assumed = []
    for field, value in chosen.items():
        if field in member:
            continue
        member[field] = value
        if field == "tdId" and value != known.get(field):
            assumed.append("宝具")
        if field == "skillIds":
            prior = known.get(field, [0, 0, 0])
            assumed.extend(f"技能{i+1}" for i, skill in enumerate(value) if skill and skill != prior[i])
    if assumed:
        member["cnAssumed"] = assumed


def valid(kind, field, value):
    limits = FIELDS[kind].get(field)
    if limits:
        return type(value) is int and limits[0] <= value <= limits[1]
    if kind == "servants" and field in ("skillLvs", "appendLvs"):
        return (isinstance(value, list) and len(value) == (3 if field == "skillLvs" else 5)
                and all(type(v) is int and 0 <= v <= 10 for v in value))
    if kind == "equips" and field == "limitBreak":
        return type(value) is bool
    return kind == "quests" and field == "state" and value in ("available", "locked", "completed")


_LEVEL_FIELDS = ("lv", "cap", "limitCount")


def _possible_level(sid, fields):
    """Ignore bond and NP ratios left by older skill scanners, including e.g. 11/11."""
    cap = fields.get("cap")
    if not cap:
        return True
    limits = rules()["servants"].get(str(sid), {}).get("caps", {})
    return cap >= min(limits.values(), default=20) and fields.get("lv", 1) <= cap


def load(root):
    root = data_root(root)
    file = within(root / FILE, root)
    try:
        if not file.exists():
            return {"schema": 1, "region": "CN", **{k: {} for k in KINDS}}
        if file.stat().st_size > 16 * 1024 * 1024:
            raise ValueError
        data = json.loads(file.read_bytes())
        last = data["lastScan"]
        if (data["schema"] != 1 or data["region"] != "CN" or not isinstance(last, dict)
                or not isinstance(last.get("review"), list) or type(last.get("written")) is not int
                or not all(isinstance(last.get(k), str) for k in ("stage", "at"))):
            raise ValueError
        for sid, skills in data.get("partialSkills", {}).items():
            if (not re.fullmatch(r"[1-9][0-9]{0,9}", sid) or not isinstance(skills, list) or len(skills) != 3
                    or any(v is not None and (type(v) is not int or not 0 <= v <= 10) for v in skills)):
                raise ValueError
        for kind in KINDS:
            for identity, fields in data[kind].items():
                if not re.fullmatch(r"[1-9][0-9]{0,9}", identity) or not isinstance(fields, dict):
                    raise ValueError
                if any(not valid(kind, k, v) for k, v in fields.items() if k != "_observed"):
                    raise ValueError
                if not isinstance(fields.get("_observed"), dict) or (kind == "mysticCodes" and "lv" not in fields):
                    raise ValueError
                # Work on the decoded view only. Preserve the source file and unrelated fields.
                if kind == "servants" and not _possible_level(identity, fields):
                    for name in _LEVEL_FIELDS:
                        origin = fields["_observed"].get(name)
                        if isinstance(origin, list) and origin and origin[0] in ("skills", "append"):
                            fields.pop(name, None)
                            fields["_observed"].pop(name, None)
        return data
    except (KeyError, AttributeError, TypeError, ValueError, OSError) as exc:
        raise ProjectError("box_scan_invalid", "国服练度快照异常，请检查 config/Inventory/box_cn.json 或备份。") from exc


def save_report(path: Path, raw: bytes):
    atomic_write(path, raw, prefix=".box-")


def preserve_bond(old, new):
    """A capped identity stays capped across imports until a higher cap is confirmed."""
    for sid, row in new["servants"].items():
        prior = old["servants"].get(sid, {})
        cap = prior.get("bond_limit")
        if not cap or prior.get("bond_level") != cap:
            continue
        if row.get("bond_level", 0) > cap:
            continue
        # A new login may record a Bond Grail without a change to rank.
        if row.get("bond_level") == cap and row.get("bond_limit", 0) >= cap:
            continue
        if row.get("bond_level") != cap:
            row.pop("bondValue", None)
            row["_observed"].pop("bondValue", None)
        for key in ("bond_level", "bond_limit"):
            if key == "bond_limit" and row.get(key, 0) >= cap:
                continue
            row[key] = cap
            row["_observed"][key] = ["prior", old["lastScan"]["at"]]


def _login_field(row, key):
    source = row.get("_observed", {}).get(key)
    return isinstance(source, list) and source and source[0] == "login"


def discard_stale_points(row, changes):
    """Distances belong to one observed rank, cap and cumulative experience."""
    changed = {k for k in ("bond_level", "bond_limit", "bondValue") if k in changes and changes[k] != row.get(k)}
    if changed:
        for key in ("remaining", "to15"):
            row.pop(key, None)
        if "bond_level" in changed:
            row.pop("bondValue", None)


def _filter_scan(kind, row, fields):
    """Keep exact login fields. Only a coherent, later bond pair can advance rank."""
    blocked = {key for key in fields if _login_field(row, key)}
    if kind == "servants":
        level, limit = (fields.get(k) for k in ("bond_level", "bond_limit"))
        old_level, old_limit = row.get("bond_level"), row.get("bond_limit")
        if level is not None or limit is not None:
            if (level is None or limit is None or level > limit or
                    (old_level is not None and level < old_level) or
                    (old_limit is not None and (limit < old_limit or
                     (limit != old_limit and _login_field(row, "bond_limit"))))):
                blocked.update(fields.keys() & {"bond_level", "bond_limit"})
            elif old_level is not None and level > old_level:
                blocked.discard("bond_level")
        # OCR never supplies a cumulative point count.
        if "bondValue" in fields:
            blocked.add("bondValue")
    if "cap" in fields and ({"lv", "limitCount", "limitBreak"} & blocked):
        # A cap from another copy cannot complete the imported level group.
        if any(row.get(key) != fields[key] for key in blocked & {"lv", "limitCount", "limitBreak"}):
            blocked.update(fields.keys() & {"cap", "lv", "limitCount", "limitBreak"})
    return blocked


class Observations:
    """A scan is a transaction. Require the same reading from two independent frames."""
    def __init__(self, stage, *, only=None):
        self.stage = stage
        self.only = only
        self.rows = defaultdict(dict)
        self.rejected = set()
        self.unread = set()

    def pair(self, kind, sid, left, right):
        sid = str(sid)
        if not re.fullmatch(r"[1-9][0-9]{0,9}", sid):
            raise ValueError("对象编号无效")
        dest = self.rows[kind, sid]
        for k in left.keys() | right.keys():
            if self.only and k not in self.only:
                continue
            item = (kind, sid, k)
            v = left.get(k)
            if not valid(kind, k, v) or v != right.get(k) or not valid(kind, k, right.get(k)):
                self.unread.add(item)
                continue
            if k in dest and dest[k] != v:
                self.rejected.add(item)
                dest.pop(k)
            if item not in self.rejected:
                dest[k] = v

    def save(self, root, pages, *, before_write=None, weekly=None):
        if weekly is not None and (self.stage != "login" or not isinstance(weekly, dict)):
            raise ValueError("仅登录导入可补充周常快照")
        root = data_root(root)
        file = within(root / FILE, root)
        file.parent.mkdir(parents=True, exist_ok=True)
        with inventory_lock(file.parent):
            if before_write is not None:
                before_write()
            data = load(root)
            if weekly is not None:
                data["weekly"] = weekly
            when = utc_now()
            written = 0
            retained = 0
            for (kind, sid), values in self.rows.items():
                if not values:
                    continue
                row = data[kind].get(sid, {})
                if kind == "quests" and (not {"state", "phase"} <= values.keys()
                                          or row.get("state") == "completed" and values["state"] != "completed"):
                    continue
                fields = enrich(kind, sid, values)
                if kind == "servants" and "skillLvs" in fields:
                    partial = data.get("partialSkills", {}).get(sid)
                    if partial:
                        fields["skillLvs"] = [v if v is not None else observed
                                             for v, observed in zip(partial, fields["skillLvs"], strict=True)]
                if self.stage != "login":
                    for name in _filter_scan(kind, row, fields):
                        value = fields.pop(name)
                        if name in row:
                            retained += 1
                        if row.get(name) != value:
                            self.rejected.add((kind, sid, name))
                # Level, cap and ascension are a group. Other independent two-frame
                # observations must survive even if that group is invalid.
                bad_level = (kind == "servants" and not _possible_level(sid, fields))
                if (bad_level or fields.get("lv", row.get("lv", 0)) > fields.get("cap", 120)
                        or any(k in fields and row.get(k, 0) > fields[k] for k in _LEVEL_FIELDS)):
                    for k in _LEVEL_FIELDS:
                        if k in fields:
                            self.rejected.add((kind, sid, k))
                            fields.pop(k)
                for k in ("tdLv", "atkFou", "hpFou"):
                    if k in fields and fields[k] < row.get(k, 0):
                        self.rejected.add((kind, sid, k))
                        fields.pop(k)
                if not fields:
                    continue
                if kind == "servants" and "bond_level" in fields and fields["bond_level"] != row.get("bond_level"):
                    row.pop("bondValue", None)
                    row.get("_observed", {}).pop("bondValue", None)
                for name, value in fields.items():
                    row[name] = value
                    row.setdefault("_observed", {})[name] = [self.stage, when]
                data[kind][sid] = row
                written += 1
            data["lastScan"] = {"stage": self.stage, "at": when, "pages": pages, "written": written,
                                "review": sorted(self.rejected | self.unread)}
            if not written and weekly is None:
                if retained:
                    return data["lastScan"]
                raise ValueError("没有可靠的新读数，保留原练度。请核对页面、显示模式和分辨率。")
            raw = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
            if len(raw) > 16 * 1024 * 1024:
                raise ValueError("快照过大，保留原练度")
            if file.exists():
                save_report(file.with_suffix(".json.bak"), file.read_bytes())
            save_report(file, raw)
            return data["lastScan"]


def overlay(raw, snapshot, declarations=()):
    """Apply vision to existing roster only. Explicit overrides are applied by load_box last."""
    if not snapshot.get("lastScan"):
        return
    declared = {r["svtId"]: r for r in declarations}
    for kind, id_key in (("servants", "svtId"), ("equips", "id")):
        rows = raw.get(kind, {})
        items = rows.items() if isinstance(rows, dict) else ((row[id_key], row) for row in rows)
        for identity, row in items:
            seen = snapshot[kind].get(str(identity), {})
            changes = {k: v for k, v in seen.items() if k not in ("cap", "_observed")}
            partial = None
            if kind == "servants":
                manual = declared.get(int(identity), {})
                if "skillLvs" not in changes and not manual.get("skills"):
                    partial = snapshot.get("partialSkills", {}).get(str(identity))
                    if partial:
                        changes["skillLvs"] = [v or 0 for v in partial]
                for k, alias in (("skillLvs", "skills"), ("tdLv", "np")):
                    if manual.get(alias) is not None:
                        changes[k] = manual[alias]
                discard_stale_points(row, changes)
                # The inventory view may have projected the new rank already.
                # A details-page OCR pair does not refresh the old point count.
                if "bond_level" in changes and not _login_field(seen, "bond_level"):
                    row.pop("bondValue", None)
            row.update(changes)
            if "uncertain" in row:
                row["uncertain"] = [k for k in row["uncertain"] if k not in changes]
            if partial:
                row["uncertain"] = [*row.get("uncertain", []), "skillLvs"]
    codes = {str(k): v for k, v in raw.get("mysticCodes", {}).items()}
    codes.update({k: v["lv"] for k, v in snapshot["mysticCodes"].items() if "lv" in v})
    raw["mysticCodes"] = codes
