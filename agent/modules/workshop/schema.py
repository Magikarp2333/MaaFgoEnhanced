"""Offline tool input validation and plan schemas. Formula data comes from the caller."""
from __future__ import annotations

import json
import math

from .plan import MAX_IMPORTED_TURNS

if __package__ and __package__.endswith(".modules.workshop"):
    from ...core.storage import ProjectError as EditorError
else:
    from core.storage import ProjectError as EditorError


_TEXT = {"type": "string"}
_BOOL = {"type": "boolean"}
_POSITIVE = {"type": "integer", "minimum": 1}
# Member values are checked as facts in plan_from, so an out-of-range value is reported, not rejected.
_INT = {"type": "integer"}
_NULL = {"type": "null"}
# One page holds a whole name family: the most rows sharing an exact or prefix spelling are 23 equips
# (巧克力), 11 servants (阿尔托莉雅) and 2 mystic codes (.dev/codex-reports/AT4-page-eval.py); one class's
# Grand Duel quests are 9. Broader queries (all Grand Duels: 105) page on.
_SEARCH_LIMIT = 25


def json_data(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def object_schema(properties):
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


def _array(items):
    return {"type": "array", "items": items}


def _enum(values, kind="string"):
    return {"type": kind, "enum": list(values)}


def _nullable_id(ids):
    return {"anyOf": [_enum(ids, "integer"), _NULL]} if ids else _NULL


def _nullable(schema):
    return {"anyOf": [schema, _NULL]}


def _valid(value, schema):
    if "anyOf" in schema:
        return any(_valid(value, option) for option in schema["anyOf"])
    kind = schema["type"]
    if kind == "object":
        fields = schema["properties"]
        return isinstance(value, dict) and value.keys() == fields.keys() and all(
            _valid(value[key], spec) for key, spec in fields.items())
    if kind == "array":
        return isinstance(value, list) and all(_valid(item, schema["items"]) for item in value)
    if kind == "integer":
        return (type(value) is int and ("enum" not in schema or value in schema["enum"])
                and schema.get("minimum", value) <= value <= schema.get("maximum", value))
    if kind == "number":
        numeric = type(value) is int or (type(value) is float and math.isfinite(value))
        return numeric and value >= schema.get("minimum", value)
    if kind == "boolean":
        return type(value) is bool and ("enum" not in schema or value in schema["enum"])
    if kind == "null":
        return value is None
    return isinstance(value, str) and ("enum" not in schema or value in schema["enum"])


def invalid(message="参数与工具选项不符，请使用本轮给出的候选及字段。"):
    return EditorError("ai_team_tool_arguments", message)


def parse_result(content, schema):
    try:
        result = json.loads(content)
    except (ValueError, TypeError, RecursionError):
        raise invalid("参数不是有效的 JSON 对象。") from None
    if not _valid(result, schema):
        raise invalid()
    return result


def damage_schema(formula):
    # Class and attribute names are the keys of the Atlas relation tables the damage formula reads.
    classes = sorted({name for row in formula["classRelation"].values() for name in row} | formula["classRelation"].keys())
    number = {"type": "number"}
    traits = _array({"anyOf": [_POSITIVE, _TEXT]})
    mod = object_schema({"traits": traits, "percent": number})
    special = object_schema({"traits": traits, "percent": {**number, "minimum": 0}})
    manual = object_schema({"class": _enum(classes), "attribute": _enum(sorted(formula["attributeRelation"])),
                            "traits": traits, "hp": _POSITIVE})
    reference = object_schema({"region": _enum(("CN", "JP")), "questId": _POSITIVE, "phase": _POSITIVE,
                               "wave": _POSITIVE, "enemies": _array(_POSITIVE)})
    return object_schema({"servantId": _POSITIVE, "level": _nullable(_POSITIVE), "npLevel": _enum(range(1, 6), "integer"),
                          "equipAtk": {**_INT, "minimum": 0},
                          "buffs": object_schema({"attack": number, "npDamage": number, "card": number,
                                                  "power": _array(mod), "npSpecial": _nullable(special), "flatDamage": _INT}),
                          "targets": {"anyOf": [reference, _array(manual)]}})


def plan_schema(*, headless=False):
    slot = _enum(range(1, 7), "integer")
    skill = _enum(range(1, 4), "integer")
    optional_name = _nullable(_TEXT)
    identity = {"anyOf": [_POSITIVE, _TEXT]}
    ref = object_schema({"slot": slot, "name": optional_name})
    target = _nullable(ref)
    actions = [
        object_schema({"kind": _enum(("skill",)), "actor": ref, "skill": skill,
                       "target": target, "enemy": _nullable_id(range(1, 4))}),
        object_schema({"kind": _enum(("master",)), "skill": skill, "target": target}),
        object_schema({"kind": _enum(("swap",)), "out": ref, "in": ref}),
        object_schema({"kind": _enum(("np",)), "actor": ref}),
    ]
    if headless:
        # The browser still consumes the original four intents. These are
        # lowered to native Chaldea actions exclusively by the MCP compiler.
        slot["description"] = "初始编队位 1–6。换人、退场后仍按初始位指人。"
        actions[0]["properties"]["enemy"]["description"] = "敌方目标按 Chaldea 右、中、左依次为 1、2、3。"
        actions += [
            object_schema({**actions[0]["properties"], "choice": {
                **skill, "description": "compile_workshop 返回的技能菜单选项号，从 1 开始。"}}),
            object_schema({"kind": _enum(("card",)), "actor": {**target, "description": "null 表示任意从者。"},
                           "color": _enum(("arts", "buster", "quick"))}),
            object_schema({"kind": _enum(("auto",))}),
            object_schema({"kind": _enum(("retire",)), "actor": ref}),
        ]
    return object_schema({
        "questKey": _nullable(_TEXT),
        "mysticCode": _nullable(identity),
        "team": _array(object_schema({
            "slot": slot, "servant": _nullable(identity), "support": _nullable(_BOOL),
            "level": _nullable(_INT), "np": _nullable(_INT), "ascension": _nullable(_INT),
            "skills": _nullable(_array(_INT)), "appends": _nullable(_array(_INT)), "grand": _nullable(_BOOL),
            "equips": _nullable(_array(object_schema({"equip": identity, "level": _nullable(_INT),
                                                      "limitBreak": _nullable(_BOOL)})))})),
        "turns": _array(object_schema({"turn": {**_POSITIVE, "maximum": MAX_IMPORTED_TURNS},
                                      "mode": _enum(("append", "replace")), "actions": _array({"anyOf": actions})})),
    })
