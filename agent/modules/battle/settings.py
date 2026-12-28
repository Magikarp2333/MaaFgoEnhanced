"""Native strategy precedence, alias normalization and independent formation evidence."""
import copy
import json
import re

if __package__ and __package__.endswith(".modules.battle"):
    from ...battle.core.advanced_strategy import (
        ADVANCED_STRATEGY_FIELD, advanced_strategy_to_param, validate_advanced_strategy,
    )
    from ...battle.core.models import CONTINUOUS_FORMATION_SOURCE
    from ...battle.data.chaldea_roster import formation_members
else:
    from battle.core.advanced_strategy import (
        ADVANCED_STRATEGY_FIELD, advanced_strategy_to_param, validate_advanced_strategy,
    )
    from battle.core.models import CONTINUOUS_FORMATION_SOURCE
    from battle.data.chaldea_roster import formation_members


def canonical_strategy(param: dict, *, parse_strategy, canonical) -> dict:
    """让可编辑策略 ID 与运行时识别的规范身份一致，不修改原始参数。

    先复用纯 core 解析器筛掉非法 ID/颜色，保留其现有类型和边界回退。
    数据层的别名转换仅发生在入口；目录外正数 ID 仍由 canonical 保留。
    若别名与规范 ID 同时配置了不同颜色，明确的规范 ID 配置优先。
    """
    card = param.get("card_policy")
    native = card.get("native_strategy") if isinstance(card, dict) else None
    if not isinstance(native, dict):
        return param
    has_ids = isinstance(native.get("preferred_servant_ids"), list)
    has_colors = isinstance(native.get("np_colors_by_servant_id"), dict)
    if not has_ids and not has_colors:
        return param
    parsed = parse_strategy(native)
    result = copy.deepcopy(param)
    normalized = result["card_policy"]["native_strategy"]
    if has_ids:
        normalized["preferred_servant_ids"] = list(dict.fromkeys(
            canonical(sid) or sid for sid in parsed.preferred_servant_ids
        ))
    if has_colors:
        colors = {}
        for sid, color in parsed.np_colors_by_servant_id:
            identity = canonical(sid) or sid
            if identity == sid or identity not in colors:
                colors[identity] = color.value
        normalized["np_colors_by_servant_id"] = colors
    return result


def attached_settings(node_data, node_name: str) -> dict:
    if not node_name:
        return {}
    node = node_data(node_name) or {}
    pointer = (node.get("attach") or {}).get("native_battle_config_node")
    if not isinstance(pointer, str) or not pointer.strip():
        return {}
    return (node_data(pointer) or {}).get("attach") or {}


def manual_strategy(attach: dict) -> dict:
    """Read independent MXU fields; hidden values are only read in manual mode."""
    config = {}
    if "native_battle_fill_priority" in attach:
        config["fillPriority"] = attach["native_battle_fill_priority"]
    if "native_battle_max_turns" in attach:
        config["maxTurns"] = attach["native_battle_max_turns"]
    if "native_battle_auto_servant_skills" in attach:
        config["autoServantSkills"] = attach["native_battle_auto_servant_skills"]
    overrides = attach.get("native_strategy_overrides", {})
    if isinstance(overrides, str):
        try:
            overrides = json.loads(overrides.strip() or "{}")
        except json.JSONDecodeError as exc:
            raise ValueError("补牌策略微调必须为 JSON 对象") from exc
    config["nativeStrategyOverrides"] = overrides
    opening = {}
    for external, internal in (("native_battle_opening_hand_enabled", "enabled"),
                               ("native_battle_opening_hand_max_wait_turns", "maxWaitTurns")):
        if external in attach:
            opening[internal] = attach[external]
    # Only picture selections provide an explicit identity. Retired inherit
    # selections are empty too; the removed hand-entered ID is never read.
    raw_id = attach.get("native_battle_opening_hand_selected_servant", "")
    if raw_id == "inherit":
        raw_id = ""
    if not isinstance(raw_id, str) or (raw_id != "" and not re.fullmatch(r"[1-9][0-9]{0,11}", raw_id)):
        raise ValueError("开局等牌的目标从者无法识别，无法确认要等待谁的牌。请在「高级策略 → 手动 → 开局等待关键牌」下重新选择「目标从者职阶」和「目标从者」。")
    if raw_id is not None and str(raw_id).strip():
        opening["servantId"] = str(raw_id).strip()
    raw_slot = attach.get("native_battle_opening_hand_servant_slot")
    if raw_slot is not None and not (type(raw_slot) is int and raw_slot == 0):
        opening["servantSlot"] = raw_slot
    colors = attach.get("native_battle_opening_hand_required_colors")
    if isinstance(colors, str):
        colors = list(colors.replace(",", "").replace(" ", "").strip())
    if colors is not None:
        opening["requiredColors"] = colors
    if opening:
        config["openingHand"] = opening
    result = advanced_strategy_to_param(config)
    preset_card = attach.get("native_battle_card_policy", {})
    if not isinstance(preset_card, dict):
        raise ValueError("补牌预设必须为 JSON 对象")
    if "native_strategy" in preset_card:
        errors = validate_advanced_strategy({"nativeStrategyOverrides": preset_card["native_strategy"]})
        if errors:
            raise ValueError(errors[0]["path"] + ": " + errors[0]["message"])
    # The preset supplies weights; the editable JSON and independent opening
    # controls must have precedence over them.
    for key, value in preset_card.items():
        if key != "native_strategy":
            result["card_policy"][key] = copy.deepcopy(value)
    preset_native = preset_card.get("native_strategy", {})
    result["card_policy"]["native_strategy"] = _deep_merge(
        _deep_merge(advanced_strategy_to_param()["card_policy"]["native_strategy"], preset_native),
        {**copy.deepcopy(overrides), "opening_hand": result["card_policy"]["native_strategy"]["opening_hand"]},
    )
    if "fillPriority" in config:
        result["card_policy"]["native_strategy"]["fill_priority"] = config["fillPriority"]
    # The select cases write one scalar: an integer position or a string ID.
    # An empty selection preserves preferences from existing strategy JSON.
    preferred = attach.get("native_battle_preferred_attacker", "")
    if preferred != "":
        native = result["card_policy"]["native_strategy"]
        if type(preferred) is int and 1 <= preferred <= 3:
            native.update(preferred_slots=[preferred], preferred_servant_ids=[])
        elif isinstance(preferred, str) and re.fullmatch(r"[1-9][0-9]{0,11}", preferred):
            native.update(preferred_slots=[], preferred_servant_ids=[preferred])
        else:
            raise ValueError("主输出偏好无法识别。请在「高级策略 → 手动 → 主输出偏好」重新选择前排位置或从者。")
    return result


def _deep_merge(base, override):
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def without_formation_strategy(param: dict) -> dict:
    result = copy.deepcopy(param)
    native = result.get("card_policy", {}).get("native_strategy", {})
    for key in ("preferred_servant_ids", "preferred_slots"):
        native[key] = []
    for key in ("np_colors_by_servant_id", "np_colors_by_slot"):
        native[key] = {}
    native["opening_hand"] = {"enabled": False}
    return result


def battle_params(node_data, node_name: str, param: dict, share_data: dict | None = None) -> dict:
    """读取所有原生入口共用的策略节点，保留固定来源与逐回合动作。

    新节点按 default/editor/manual 选用独立来源，替换运行上限、技能与补牌
    设置。旧外部集成没有来源字段时继续走原白名单合并分支；没有指针时本
    helper 不改参数，实际 action 入口另外提供统一默认策略。
    """
    if not node_name:
        return param
    node = node_data(node_name) or {}
    config_node = (node.get("attach") or {}).get("native_battle_config_node")
    if not isinstance(config_node, str) or not config_node.strip():
        return param
    config_data = node_data(config_node) or {}
    attach = config_data.get("attach") or {}
    if "native_battle_strategy_source" in attach:
        mode = attach["native_battle_strategy_source"]
        if type(mode) is not str or mode not in {"default", "editor", "manual"}:
            raise ValueError("未知的高级策略来源")
        if mode == "manual":
            strategy = manual_strategy(attach)
        elif mode == "editor" and isinstance(share_data, dict) and ADVANCED_STRATEGY_FIELD in share_data:
            value = share_data[ADVANCED_STRATEGY_FIELD]
            errors = validate_advanced_strategy(value)
            if errors:
                raise ValueError(errors[0]["path"] + ": " + errors[0]["message"])
            strategy = advanced_strategy_to_param(value)
        else:
            strategy = advanced_strategy_to_param()
        # Replacing these three whitelisted fields prevents old hidden values,
        # trial-specific identities, or another source from leaking in.
        return {**copy.deepcopy(param), **strategy}
    config = attach.get("native_battle_config")
    if not isinstance(config, dict):
        raise ValueError(f"{config_node} 缺少 native_battle_config 对象")

    allowed = {key: value for key, value in config.items()
               if key in {"strategy_profile", "max_turns", "card_policy", "skill_policy"}}
    result = _deep_merge(param, allowed)
    # 选项各写入平级 attach 键，避免多个选项覆盖同一个嵌套配置对象。
    if "native_battle_max_turns" in attach:
        result["max_turns"] = attach["native_battle_max_turns"]
    if "native_battle_card_policy" in attach:
        if not isinstance(attach["native_battle_card_policy"], dict):
            raise ValueError("补牌预设必须为 JSON 对象")
        result = _deep_merge(result, {"card_policy": attach["native_battle_card_policy"]})
    if "native_battle_auto_servant_skills" in attach:
        result = _deep_merge(result, {"skill_policy": {
            "auto_servant_skills": attach["native_battle_auto_servant_skills"],
        }})
    overrides = attach.get("native_strategy_overrides", {})
    if isinstance(overrides, str):
        try:
            overrides = json.loads(overrides.strip() or "{}")
        except json.JSONDecodeError as exc:
            raise ValueError("补牌策略微调必须为 JSON 对象") from exc
    if not isinstance(overrides, dict):
        raise ValueError("补牌策略微调必须为 JSON 对象")
    if overrides:
        result = _deep_merge(result, {"card_policy": {"native_strategy": overrides}})
    # 独立UI开关/预算最后应用；微调仍可编辑目标从者与所需卡色。
    opening_override = {}
    if "native_battle_opening_hand_enabled" in attach:
        opening_override["enabled"] = attach["native_battle_opening_hand_enabled"]
    if "native_battle_opening_hand_max_wait_turns" in attach:
        opening_override["max_wait_turns"] = attach["native_battle_opening_hand_max_wait_turns"]
    if opening_override:
        result = _deep_merge(result, {"card_policy": {"native_strategy": {
            "opening_hand": opening_override,
        }}})
    return result


def roster_from_share(share: dict, *, canonical) -> tuple[str | None, ...] | None:
    """Extract six semantic formation slots from Chaldea BattleShareData."""
    members = formation_members(share)
    if members is None:
        return None
    return tuple(
        canonical(member.get("svtId")) if isinstance(member, dict) else None
        for member in members
    )


def merge_rosters(
    initial_formation,
    chaldea_roster: tuple[str | None, ...] | None,
    *, canonical, warn,
) -> tuple[str | None, ...]:
    """Merge visual and Chaldea evidence without hiding identity conflicts."""
    visual = None
    if initial_formation is not None:
        visual = tuple(
            canonical(slot.servant_id) if slot.status == "identified" else None
            for slot in initial_formation.slots
        )
    if chaldea_roster is not None:
        chaldea_roster = tuple(canonical(sid) for sid in chaldea_roster)
    if visual is None:
        return chaldea_roster or (None,) * 6
    if chaldea_roster is None:
        return visual

    merged: list[str | None] = []
    for index, (seen, planned) in enumerate(zip(visual, chaldea_roster), start=1):
        if (getattr(initial_formation, "source", "") == CONTINUOUS_FORMATION_SOURCE
                and initial_formation.slots[index - 1].is_support and seen is None):
            # 本场未识别的助战不能从旧攻略回填；其余自有成员照常合并。
            merged.append(None)
            continue
        if seen is not None and planned is not None and seen != planned:
            warn(
                f"[auto_battle] roster conflict at slot {index}: "
                f"formation={seen} chaldea={planned}; owner mapping disabled for this slot"
            )
            merged.append(None)
        else:
            merged.append(seen or planned)
    return tuple(merged)
