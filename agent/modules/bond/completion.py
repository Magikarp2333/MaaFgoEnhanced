"""羁绊补齐和换人前置判断。调用方提供已读取的编队与回合信息。"""
from copy import deepcopy

from .planner import matches_rotation


STANDARD_SERVANT_CLASSES = frozenset({
    "saber",
    "archer",
    "lancer",
    "rider",
    "caster",
    "assassin",
    "berserker",
})
GRAND_EXTRA_CLASSES = {
    "ex1": frozenset({"ruler", "avenger", "moonCancer", "shielder"}),
    "ex2": frozenset({"alterEgo", "foreigner", "pretender", "beast"}),
}
GRAND_QUEST_CLASSES = STANDARD_SERVANT_CLASSES | frozenset(GRAND_EXTRA_CLASSES)


def truthy(value) -> bool:
    return str(value).strip().lower() not in {"", "0", "false", "no", "off", "否", "none"}


def parse_quest_context(attach):
    quest_type = str(attach.get("quest_type") or "").strip().lower()
    grand_class = str(attach.get("grand_class") or "").strip().lower()
    if quest_type == "grand" and grand_class not in GRAND_QUEST_CLASSES:
        raise ValueError(f"戴冠战职介无效: {grand_class or '未提供'}")
    return quest_type, grand_class


def requires_limit_break(equip):
    return any(
        int(effect.get("strength_status", 0) or 0) == 99
        for effect in (equip.get("bond") or {}).get("atlas_effects") or []
        if isinstance(effect, dict)
    )


def matches_quest_class(servant, quest_type, grand_class):
    """戴冠战只允许与副本职介组匹配的补齐候选。"""
    if quest_type != "grand":
        return True
    servant_class = str(servant.get("class") or "").strip()
    if grand_class in GRAND_EXTRA_CLASSES:
        return servant_class in GRAND_EXTRA_CLASSES[grand_class]
    return servant_class == grand_class


def servant_candidates(database, rarity, *, expected, unspecified, added, unavailable, matches_class, templates):
    """保留候选优先级。只有符合身份、星级、职阶及资料要求的成员才尝试加载图片。"""
    selected = {
        str(item["svt_id"]) for item in expected if item["kind"] == "LOCAL"
    } | {
        str(item["id"]) for item in unspecified.values()
    } | {str(item["id"]) for item in added.values()}
    result = []
    for item in database.values():
        item_id = str(item.get("id"))
        if (
            int(item.get("rarity", -1)) != rarity
            or item_id in selected
            or item_id in unavailable
            or not matches_class(item)
        ):
            continue
        if "cost" not in item or not (item.get("bond") or {}).get("tags"):
            continue
        if not templates(item["id"], for_list=True):
            continue
        result.append(item)
    return result


def empty_expected():
    return [
        {
            "kind": "EMPTY",
            "svt_id": None,
            "equip_id": None,
            "equip_limit_break": False,
            "grand_svt": False,
            "slot": slot,
        }
        for slot in range(6)
    ]


def fillable_current_slots(detected, own_count):
    available = max(0, 5 - int(own_count))
    return [
        slot for slot, item in enumerate(detected)
        if item["kind"] == "EMPTY"
    ][:available]


def member_group(plan, slot):
    key = "onFieldSvts" if slot <= 3 else "backupSvts"
    return plan["team"][key]


def replace_one(plan, proposal, slot):
    """仅应用当前复核的一格，其余候选等待重新实测 COST 后再规划。"""
    updated = deepcopy(plan)
    index = (slot - 1) % 3
    member_group(updated, slot)[index] = member_group(proposal, slot)[index]
    return updated


def pending_replacements(settings, readings, targets, *, partial):
    if not readings.keys() <= targets.keys() or (not partial and readings.keys() != targets.keys()):
        raise ValueError("所选号位的羁绊未能全部确认。请在游戏内核对这些位置的从者和助战标记后重试。")
    return {slot for slot, info in readings.items() if matches_rotation(settings, *info)}


def check_bound_actions(battle, roster, order, targets, canonical_id):
    # 对应 laplace_replay_slots：只有候补开场补入时，战斗前排才会重新排紧。
    # 剩余候补仍用原槽号。助战可能与自有从者同名，不能按 ID 反查号位。
    promoted = dict(enumerate(order[0])) if order and order[0][-1] >= 3 else {}
    for parent in battle.turns:
        for turn in (parent, *parent.extra_turns):
            for step in (*turn.skill_sequence, *turn.card_sequence):
                actor = getattr(step, "actor", None)
                if not actor:
                    continue
                index = promoted.get(actor.initial_slot, actor.initial_slot)
                if roster is None or roster[index] != canonical_id(actor.servant_id):
                    raise ValueError(
                        f"编队第{index + 1}号位与「回合逻辑」绑定的从者不一致，无法确认换人后能否执行原操作。"
                        "请在编队编辑器中核对前排和候补位置，重新设置该从者的操作并保存方案。"
                    )
                if index + 1 in targets:
                    raise ValueError(
                        f"第{index + 1}号位需要换人，但「回合逻辑」中有操作绑定了原从者，"
                        "无法交给新从者执行。请在编队编辑器中调整这些操作，或关闭「满羁绊自动换人」后保存方案。"
                    )
