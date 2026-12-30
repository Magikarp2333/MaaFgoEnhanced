"""羁绊结算规则。只使用传入的队伍、任务记录和读数，不操作游戏。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .planner import canonical_id, matches_rotation, rotation_enabled, rotation_slots, rotation_targets
from .state import BondRotation

ALL_SLOTS = (1, 2, 3, 4, 5, 6)
Identity = Callable[[int], int | str | None]


def max_settings(attach) -> tuple[str, int | tuple[int, ...]]:
    mode = attach.get("native_bond_stop_mode", "off")
    slot = attach.get("native_bond_stop_slot", 1)
    if not isinstance(mode, str) or mode not in {"off", "all", "slot", "slots"}:
        raise ValueError("无法读取羁绊停止设置。请重新选择“羁绊满时停止”开关后重试。")
    if mode == "slots":
        flags = tuple(attach.get(f"native_bond_stop_slot_{i}", False) for i in range(1, 7))
        if any(type(value) is not bool for value in flags):
            raise ValueError("无法读取检查号位。请在“羁绊满时停止”的“检查号位”中重新勾选从者后重试。")
        targets = tuple(i for i, selected in enumerate(flags, 1) if selected)
        if not targets:
            raise ValueError("尚未选择检查号位，无法判断应在哪位从者满羁绊时停止。请在“检查号位”中至少勾选一个号位，或关闭“羁绊满时停止”。")
        return ("all", 0) if len(targets) == 6 else ("slots", targets)
    if mode == "slot" and (type(slot) is not int or not 1 <= slot <= 6):
        raise ValueError("羁绊停止目标号位无效")
    return mode, slot


def action_slots(rotation: BondRotation, flame_targets: set[int]) -> tuple[set[int], set[int]]:
    rules = rotation.plan.get("maaBondRotation")
    maximum, nine = set(flame_targets), set()
    if rotation_enabled(rules):
        selected = rules.get("slots", ALL_SLOTS)
        if rules["replaceMax"]:
            maximum.update(selected)
        if rules["replaceNine"]:
            nine.update(selected)
    return maximum, nine


def settlement_targets(mode, target, nine: bool, rotation: BondRotation, *,
                       flame_targets: set[int], order: tuple[int, ...]):
    """综合任务停止选项、待换人和梦火号位，返回结算页实际需要检查的范围。"""
    rotation.stop_slots = {"all": ALL_SLOTS, "slot": (target,), "slots": target}.get(mode, ())
    rotation.stop_nine = nine
    maximum, replace_nine = action_slots(rotation, flame_targets)
    nine = nine or bool(replace_nine.intersection(order or ALL_SLOTS))
    selected = tuple(sorted(maximum.union(rotation.stop_slots)))
    if not selected or (order and not set(order).intersection(selected)):
        return "off", 0, nine
    if order:
        return "slots" if len(order) == 5 else "short", selected, nine
    return "all", 0, nine


@dataclass
class BondBatch:
    feed: list[int] = field(default_factory=list)
    replace: list[int] = field(default_factory=list)
    stop_max: list[int] = field(default_factory=list)
    stop_nine: list[int] = field(default_factory=list)

    @property
    def stop_reason(self):
        return "bond_max" if self.stop_max else "bond_nine" if self.stop_nine else ""

    def message(self):
        reasons = []
        for slots, label in ((self.stop_max, "羁绊已满"), (self.stop_nine, "本场有从者升至 9 级，以下位置未安排换人")):
            if slots:
                reasons.append(label + "（" + "、".join(f"{i}号位" for i in slots) + "）")
        return "，".join(reasons) + "。仍有从者符合停止条件，整队先停，本轮未使用梦火、未换人。"


def inspection_slots(plan: dict, rotation: BondRotation, *, identity: Identity = canonical_id) -> list[int]:
    own = rotation_slots(plan)
    # 升级弹窗可能挡住 MAX。无法还原所有对应位置时，统一在编队按实际读数判断。
    maxima = rotation.flame_targets(rotation.previous_ids).union(rotation.stop_slots)
    settings = plan.get("maaBondRotation")
    targets = rotation_targets(plan)
    if targets and settings["replaceMax"]:
        maxima.update(targets)
    if rotation.max_slots and not rotation.nine_seen:
        maxima.intersection_update(rotation.max_slots)
    relevant = set(maxima)
    if targets and settings["replaceNine"]:
        relevant.update(targets)
    if rotation.stop_nine and rotation.nine_seen:
        relevant.update(own)
    for slot in relevant:
        previous = rotation.previous_ids.get(slot)
        if previous and (slot not in own or identity(previous) != identity(own[slot])):
            raise ValueError(f"{slot}号位的从者与上场不一致，无法安全处理羁绊。请检查所选队伍和助战位置后重试。")
    return [slot for slot in own if slot in relevant]


def decide_batch(plan: dict, rotation: BondRotation, readings: dict, *,
                 identity: Identity = canonical_id) -> BondBatch:
    """整批决定动作。保留本次任务已确认的上限记录，停止时调用方不得执行任何动作。"""
    if set(inspection_slots(plan, rotation, identity=identity)) != readings.keys():
        raise ValueError("没有读全需要核对的羁绊号位。请确认队伍和助战位置后重试。")
    batch = BondBatch()
    targets = rotation_targets(plan)
    for slot, (level, full) in readings.items():
        if rotation.max_slots and slot in rotation.max_slots and not full:
            raise ValueError(f"{slot}号位结算时已满羁绊，但编队记录未满。请核对队伍与当前上限后重试。")
        if level is None and slot in rotation.flame_slots:
            raise ValueError(f"{slot}号位已满羁绊但等级不明，请更新对应账号库存，未使用梦火。")
        eligible = level is not None and rotation.can_feed(slot, rotation.previous_ids.get(slot), level)
        if full and eligible and 10 <= level < 15:
            batch.feed.append(slot)
        elif full and slot in rotation.flame_slots and not eligible:
            rotation.capped_ids[slot] = rotation.previous_ids.get(slot)
            if slot in targets and matches_rotation(plan["maaBondRotation"], level, full):
                batch.replace.append(slot)
            elif slot in rotation.stop_slots:
                batch.stop_max.append(slot)
        elif slot in targets and matches_rotation(plan["maaBondRotation"], level, full):
            batch.replace.append(slot)
        elif full and slot in rotation.stop_slots:
            batch.stop_max.append(slot)
        elif rotation.nine_seen and rotation.stop_nine and level == 9:
            batch.stop_nine.append(slot)
    if rotation.nine_seen and rotation.stop_nine and not any(level == 9 for level, _ in readings.values()):
        raise ValueError("结算显示羁绊升到 9 级，但未在当前队伍找到对应从者。整队已停，未喂梦火、未换人。请核对队伍和助战位置。")
    return batch
