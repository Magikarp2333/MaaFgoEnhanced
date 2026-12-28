"""Offline BBC conversion rules. Adapters supply the importer and size checks."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

if __package__ and __package__.endswith(".modules.bbc"):
    from ...core.storage import ProjectError
else:
    from core.storage import ProjectError


def bbc_source(attach):
    """MXU uses the option name, legacy overrides use the explicit key."""
    return str(attach.get("BBC转换来源配置") or attach.get("bbc_source_config") or "").strip()


def chaldea_source(attach):
    return str(attach.get("chaldea_import_source") or attach.get("chaldea_import_source_file") or "").strip()


def battle_override(filename):
    return {"执行BBC任务": {"attach": {"bbc_team_config": filename}}}


def preview(config, filename, data, warnings):
    """Attach origin metadata to the freshly converted document, never to the BBC source."""
    canonical = json.dumps(config, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    data["team"].setdefault("name", Path(filename).stem)
    data["_bbcSource"] = {"file": filename, "sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest()}
    data["_conversionWarnings"] = list(warnings)
    return {"data": data, "warnings": list(warnings), "sourceName": filename}


def _check(ok):
    if not ok:
        raise ProjectError("bbc_not_representable", "BBC 无法等价保留这些改动，请保留 Chaldea 原始作业", 422)


def _column(items):
    if items == [{"color": c} for c in "BAQ"] + [{}]:
        return {"type": 2, "cards": []}
    first = items[0]
    if first.get("kind") == "np":
        _check(len(items) == 1 and "slot" in first)
        return {"type": 0, "cards": [first["slot"]]}
    _check(all("slot" in item and "color" in item for item in items))
    stars = first.get("minCrit", first.get("maxCrit", 0))
    _check(stars % 10 == 0)
    return {"type": 1, "cards": [str(c["slot"]) + c["color"] + c.get("code", "") for c in items],
            "criticalStar": stars // 10, "more_or_less": "maxCrit" not in first}


def _rows(rows):
    return [{"colorFirst": row.get("colorFirst", True), "breakpoint": row.get("different", [False, False]),
             **{f"card{i}": _column(col) for i, col in enumerate(row["slots"], 1)}} for row in rows]


def _blocks(blocks):
    skills, conditions, masks = [], [], []

    def emit(step):
        if "steps" in step:
            if "when" in step:
                cond = step["when"]
                cards = cond.get("cards", [])
                # A single condition table is shared by the whole turn. Keep
                # duplicate rows distinct and expand every mask after traversal.
                start = len(conditions)
                conditions.extend(_rows(cards))
                mask = []
                masks.append((mask, start, len(conditions)))
                gate = ["Start", int(not cond.get("invert")), mask]
                if cond.get("np") or cond.get("statuses"):
                    values = ["np", *[[0, "≥", 0] for _ in range(3)],
                              "state", *[[0, "有", "sleep"] for _ in range(3)]]
                    for slot, op, n in cond.get("np", ()):
                        values[slot] = [1, "≥" if op == ">=" else "≤", n]
                    for slot, effect, enabled in cond.get("statuses", ()):
                        _check(effect == "sleep")
                        values[slot+4] = [1, "有" if enabled else "无", effect]
                    gate.append(values)
                skills.append(gate)
            for child in step["steps"]:
                emit(child)
            if "when" in step:
                skills.append(["End"])
        elif "enemy" in step:
            skills.append([13, step["enemy"]])
        elif "swap" in step:
            skills.append([12, *step["swap"]])
        elif "spell" in step:
            _check("target" in step)
            skills.append(["令咒·宝具解放" if step["spell"] == "np" else "令咒·灵基修复", step["target"]])
        else:
            _check("member" not in step and "targetMember" not in step)
            n = step["skill"] if "skill" in step else 9 + step["master"]
            skills.append([n, step["target"]] if "target" in step else n)

    for block in blocks:
        emit(block)
    _check(len(skills) <= 100 and len(conditions) <= 100)
    for mask, left, right in masks:
        mask.extend(int(left <= i < right) for i in range(len(conditions)))
    return skills, conditions


def _canonical(data):
    # Only the source digest and diagnostic text are expected to change.
    return json.dumps({k: v for k, v in data.items() if k not in ("_bbcSource", "_conversionWarnings")},
                      ensure_ascii=False, sort_keys=True, allow_nan=False)


def verified_export(data, original, *, convert, validate):
    """Return a copy only after both the original digest and a fresh import match."""
    source = data.get("_bbcSource")
    _check(isinstance(source, dict) and isinstance(source.get("file"), str))
    initial = convert(original, source["file"])["data"]
    if initial["_bbcSource"]["sha256"] != source.get("sha256"):
        raise ProjectError("source_mismatch", "请传入导入时的 BBC 原始配置，文件内容不匹配", 409)
    result = deepcopy(original)
    before = initial["delegate"].get("maaTactics")
    after = (data.get("delegate") or {}).get("maaTactics")
    if before and after and before != after:
        _check(before["waves"] == after.get("waves"))
        _check(all(len(before[k]) == len(after.get(k, [])) for k in ("turns", "extra")))
        index = 0
        for wave, count in enumerate(before["waves"], 1):
            for pos in range(count):
                prefix = f"round{wave}_turn{pos}"
                old, new = before["turns"][index], after["turns"][index]
                if old.get("cards") != new.get("cards"):
                    result[prefix+"_strategy"] = _rows(new.get("cards", []))
                if old.get("blocks") != new.get("blocks"):
                    result[prefix+"_skill"], result[prefix+"_condition"] = _blocks(new.get("blocks", []))
                index += 1
            old, new = before["extra"][wave-1], after["extra"][wave-1]
            if old.get("cards") != new.get("cards"):
                result[f"round{wave}_extraStrategy"] = _rows(new.get("cards", []))
            if old.get("blocks") != new.get("blocks"):
                skills, conditions = _blocks(new.get("blocks", []))
                _check(not conditions)
                result[f"round{wave}_extraSkill"] = skills
    validate(result)
    preview = convert(result, source["file"])
    _check(_canonical(data) == _canonical(preview["data"]))
    return {"config": result, "roundTripVerified": True, "warnings": preview["warnings"],
            "source": preview["data"]["_bbcSource"]}
