"""Translate executable BBC rows and guarded sections without embedding device settings."""
import re

from .bbc_importer import BbcImportError, _skill_action


def rows(raw, location):
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 100:
        raise BbcImportError(f"{location}: 选卡方案数量无效")
    output = []
    for row in raw:
        if not isinstance(row, dict):
            raise BbcImportError(f"{location}: 选卡方案应为对象")
        slots = []
        for i in (1, 2, 3):
            column = row.get(f"card{i}")
            if not isinstance(column, dict) or type(column.get("type")) is not int:
                raise BbcImportError(f"{location}: card{i} 选卡类型无效")
            kind, choices = column["type"], column.get("cards")
            stars, more = column.get("criticalStar", 0), column.get("more_or_less", True)
            if (not isinstance(choices, list) or len(choices) > 40 or type(stars) is not int
                    or not 0 <= stars <= 10 or type(more) is not bool):
                raise BbcImportError(f"{location}: card{i} 候选或暴击条件无效")
            if kind == 2 and not choices:
                options = [{"color": c} for c in "BAQ"] + [{}]
            elif kind == 0 and choices and all(type(n) is int and 1 <= n <= 3 for n in choices):
                options = [{"kind": "np", "slot": choices[0]}]
            elif kind == 1 and choices:
                options = []
                for token in choices:
                    match = re.fullmatch(r"([1-3])([ABQ])([\w.+-]{0,64})", str(token))
                    if not match:
                        raise BbcImportError(f"{location}: 无效指令卡 {token!r}")
                    owner, color, code = match.groups()
                    sel = {"slot": int(owner), "color": color}
                    if code:
                        sel["code"] = code
                    if stars or not more:
                        sel["minCrit" if more else "maxCrit"] = stars * 10
                    options.append(sel)
            else:
                raise BbcImportError(f"{location}: 选卡类型或候选无效")
            slots.append(options)
        different = row.get("breakpoint", [False, False])
        priority = row.get("colorFirst", True)
        if (type(priority) is not bool or not isinstance(different, list) or len(different) != 2
                or any(type(v) is not bool for v in different)):
            raise BbcImportError(f"{location}: 断链或优先级无效")
        output.append({"slots": slots, "different": different, "colorFirst": priority})
    return output


def _guard(raw, choices, location):
    if (len(raw) not in (3, 4) or raw[1] not in (0, 1) or not isinstance(raw[2], list)
            or any(x not in (0, 1) for x in raw[2]) or (any(raw[2]) and len(raw[2]) != len(choices))):
        raise BbcImportError(f"{location}: Start 条件与选卡条件数量不符")
    guard = {"invert": not raw[1], "cards": [r for r, enabled in zip(choices, raw[2]) if enabled]}
    if len(raw) == 3:
        return guard
    values = raw[3]
    if (not isinstance(values, list) or len(values) not in (4, 8) or values[0] != "np"
            or (len(values) == 8 and values[4] != "state")):
        raise BbcImportError(f"{location}: NP 或状态条件格式无效")
    for i, entry in enumerate(values):
        if i in (0, 4):
            continue
        if not isinstance(entry, list) or len(entry) != 3 or entry[0] not in (0, 1):
            raise BbcImportError(f"{location}: 无效的技能判断条件")
        enabled, op, value = entry
        if not enabled:
            continue
        if i < 4 and op in ("≥", "≤") and type(value) is int and 0 <= value <= 300:
            guard.setdefault("np", []).append([i, ">=" if op == "≥" else "<=", value])
        elif i > 4 and op in ("有", "无") and value == "sleep":
            guard.setdefault("statuses", []).append([i - 4, value, op == "有"])
        else:
            raise BbcImportError(f"{location}: 不支持的技能判断条件 {entry!r}")
    return guard


def blocks(skills, conditions, mystic, location):
    if not isinstance(skills, list) or len(skills) > 100:
        raise BbcImportError(f"{location}: 技能数量无效")
    choices = rows(conditions, location + " 条件")
    result, stack = [], []
    for raw in skills:
        key = raw[0] if isinstance(raw, list) and raw else None
        if key == "Start":
            if len(stack) >= 8:
                raise BbcImportError(f"{location}: Start 最多嵌套 8 层")
            current = {"when": _guard(raw, choices, location), "steps": []}
            (stack[-1]["steps"] if stack else result).append(current)
            stack.append(current)
            continue
        if key == "End":
            if not stack:
                raise BbcImportError(f"{location}: End 缺少对应 Start")
            stack.pop()
            continue
        if key in ("令咒·宝具解放", "令咒·灵基修复", 13):
            if len(raw) != 2 or type(raw[1]) is not int or not 1 <= raw[1] <= 3:
                raise BbcImportError(f"{location}: 目标无效")
            step = ({"enemy": raw[1]} if key == 13 else
                    {"spell": "np" if key == "令咒·宝具解放" else "heal", "target": raw[1]})
        else:
            swaps = []
            action = _skill_action(raw, mystic, swaps, location)
            if swaps:
                step = {"swap": [swaps[0][0] + 1, swaps[0][1] + 4]}
            else:
                slot = action["svt"]
                step = ({"master": action["skill"] + 1} if slot is None else
                        {"skill": 3 * slot + action["skill"] + 1})
                if "options" in action:
                    step["target"] = action["options"]["playerTarget"] + 1
        if not stack and (not result or "when" in result[-1]):
            result.append({"steps": []})
        (stack or result)[-1]["steps"].append(step)
    if stack:
        raise BbcImportError(f"{location}: Start 缺少对应 End")
    return result


def uses_spell(steps):
    return any("spell" in step or uses_spell(step.get("steps", ())) for step in steps)
