"""Validated, JSON-compatible tactics. Members are 1-based initial positions, slots are live."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from itertools import permutations
import re

from .enums import PrimitiveKind
from .models import CardPick, is_slot
from ..data.chaldea_roster import ORDER_CHANGE_IDS


def require(ok, reason):
    if not ok:
        raise ValueError(f"maaTactics: {reason}")


def fields(value, names):
    require(isinstance(value, dict) and not value.keys() - set(names.split()), f"字段无效 {str(value)[:120]}")


def array(value, maximum, minimum=0):
    require(isinstance(value, list) and minimum <= len(value) <= maximum, f"需要 {minimum}～{maximum} 项")
    return value


def label(value):
    require(isinstance(value, str) and re.fullmatch(r"[\w.+-]{1,64}", value) and value not in (".", ".."),
            "模板名只能使用文字、数字、点、加号、减号和下划线")
    return value


def _selector(sel):
    fields(sel, "kind slot member role color code minCrit maxCrit")
    require(sel.get("kind", "face") in ("face", "np", "any"), "卡种无效")
    require(sel.get("color", "B") in ("B", "A", "Q"), "卡色无效")
    require(sel.get("role", "main") in ("main", "second", "grand"), "冠位角色无效")
    require(is_slot(sel.get("slot", 1), 1, 3) and is_slot(sel.get("member", 1), 1, 6), "卡牌位置无效")
    if "code" in sel:
        label(sel["code"])
    low, high = sel.get("minCrit", 0), sel.get("maxCrit", 100)
    require(is_slot(low, 0, 100) and is_slot(high, low, 100), "暴击率无效")


def _rows(rows):
    for row in array(rows, 100):
        fields(row, "slots different chain colorFirst include exclude")
        for choices in array(row.get("slots"), 3, 3):
            for sel in array(choices, 40, 1):
                _selector(sel)
        for key in ("include", "exclude"):
            for sel in array(row.get(key, []), 8):
                _selector(sel)
        require(row.get("chain", "any") in ("same", "BAQ", "any"), "连携类型无效")
        require(type(row.get("colorFirst", True)) is bool and
                all(type(x) is bool for x in array(row.get("different", [False, False]), 2, 2)), "断链配置无效")


def _condition(cond):
    fields(cond, "np ready statuses cards invert")
    require(type(cond.get("invert", False)) is bool, "反向条件无效")
    for entry in array(cond.get("np", []), 6):
        slot, op, num = array(entry, 3, 3)
        require(is_slot(slot, 1, 3) and op in (">=", "<=") and is_slot(num, 0, 300), "NP 条件无效")
    for entry in array(cond.get("ready", []), 3):
        slot, mode, expected = array(entry, 3, 3)
        require(is_slot(slot, 1, 3) and mode in ("card", "gauge", "number") and type(expected) is bool,
                "宝具就绪条件无效")
    for entry in array(cond.get("statuses", []), 12):
        slot, name, expected = array(entry, 3, 3)
        require(is_slot(slot, 1, 3) and type(expected) is bool, "状态条件无效")
        label(name)
    _rows(cond.get("cards", []))


def _steps(steps, mystic, depth=1):
    require(depth <= 8, "条件块最多嵌套 8 层")
    for step in array(steps, 100):
        if isinstance(step, dict) and "when" in step:
            fields(step, "when steps")
            _condition(step["when"])
            _steps(step.get("steps"), mystic, depth + 1)
            continue
        fields(step, "skill master target targetMember member enemy swap spell")
        require(len(step.keys() & {"skill", "master", "enemy", "swap", "spell"}) == 1, "每项只能有一种动作")
        require(is_slot(step.get("target", 1), 1, 3) and is_slot(step.get("targetMember", 1), 1, 6)
                and not ("target" in step and "targetMember" in step), "技能目标无效")
        if "skill" in step:
            require(is_slot(step["skill"], 1, 3 if "member" in step else 9)
                    and is_slot(step.get("member", 1), 1, 6), "从者技能无效")
        elif "master" in step:
            require(mystic and is_slot(step["master"], 1, 3)
                    and not (mystic in ORDER_CHANGE_IDS and step["master"] == 3), "御主技能或换人无效")
        elif "enemy" in step:
            require(is_slot(step["enemy"], 1, 9), "敌方目标无效")
        elif "swap" in step:
            a, b = array(step["swap"], 2, 2)
            require(mystic in ORDER_CHANGE_IDS and is_slot(a, 1, 3) and is_slot(b, 4, 6), "需要换人服及前后排槽位")
        else:
            require(step["spell"] in ("np", "heal") and ("target" in step or "targetMember" in step),
                    "令咒类型或目标无效")
        require("member" not in step or "skill" in step, "只有从者技能允许绑定施放者")
        require(not (step.keys() & {"enemy", "swap"} and step.keys() & {"target", "targetMember"}), "多余的目标")


def validate_tactics(data, count, mystic):
    if data is None:
        return None
    fields(data, "waves turns extra borrowLast grand")
    require(0 < count <= 1000, "请为策略配置攻击回合")
    waves = array(data.get("waves", []), 30)
    require(all(is_slot(n, 0, 100) for n in waves) and (not waves or sum(waves) == count), "波次回合数与攻击数不符")
    require(type(data.get("borrowLast", False)) is bool, "末面配置无效")
    grand = data.get("grand")
    if grand is not None:
        fields(grand, "class main second")
        require(grand.get("class") in ("saber", "archer", "lancer", "rider", "caster", "assassin",
                                        "berserker", "extra"), "冠位职阶无效")
        require(is_slot(grand.get("main"), 1, 6) and is_slot(grand.get("second", 1), 1, 6)
                and grand["main"] != grand.get("second"), "冠位成员无效")
    turns = array(data.get("turns", []), count)
    extras = array(data.get("extra", []), len(waves))
    for turn in turns + extras:
        fields(turn, "blocks cards wait autoSwap mode relaxCrit")
        require(turn.get("mode", "normal") in ("normal", "grand") and
                (turn.get("mode") != "grand" or grand), "缺少冠位配置")
        require(type(turn.get("autoSwap", False)) is bool and type(turn.get("relaxCrit", False)) is bool,
                "布尔配置无效")
        if turn.get("autoSwap"):
            require(grand and mystic in ORDER_CHANGE_IDS, "自动换人需要冠位及换人服")
        if "wait" in turn:
            wait = turn["wait"]
            fields(wait, "when limit controls")
            _condition(wait.get("when"))
            require(is_slot(wait.get("limit"), 0, 30), "等待回合数无效")
            for group in array(wait.get("controls", []), wait["limit"]):
                _steps(group, mystic)
        for block in array(turn.get("blocks", []), 100):
            fields(block, "when steps")
            if "when" in block:
                _condition(block["when"])
            _steps(block.get("steps"), mystic)
        _rows(turn.get("cards", []))
    return deepcopy(data)


@dataclass(frozen=True)
class Candidate:
    pick: CardPick
    slot: int | None
    member: int | None
    color: str | None
    crit: int | None
    codes: tuple[str, ...] = ()

    @property
    def np(self):
        return self.pick.kind == PrimitiveKind.SELECT_NP


def candidates(state, order):
    for card in state.cards:
        if card.can_attack and card.confidence.passes(.80):
            slot = card.owner_slot if card.owner_confidence.passes(.80) else None
            yield Candidate(CardPick(PrimitiveKind.SELECT_CARD, card.ui_slot), slot,
                            order[slot - 1] if slot else None, card.color.value, card.crit_percent, card.codes)
    for card in state.np_cards:
        if (card.available and card.confidence.passes(.80)
                and not any(s.startswith(f"np[{card.servant_slot}]") for s in state.unknown_fields)):
            slot = card.servant_slot
            yield Candidate(CardPick(PrimitiveKind.SELECT_NP, slot), slot, order[slot - 1],
                            card.color.value if card.color else None, None)


def _matches(card, sel, grand, relax=False):
    kind = sel.get("kind", "face")
    if kind != "any" and (kind == "np") != card.np:
        return False
    if "role" in sel:
        roles = ("main", "second") if sel["role"] == "grand" else (sel["role"],)
        if card.member is None or not any(card.member == grand.get(k) for k in roles):
            return False
    if any(key in sel and sel[key] != getattr(card, key) for key in ("slot", "member", "color")):
        return False
    if "code" in sel and sel["code"] not in card.codes:
        return False
    if not relax and ("minCrit" in sel or "maxCrit" in sel):
        return card.crit is not None and sel.get("minCrit", 0) <= card.crit <= sel.get("maxCrit", 100)
    return True


def _could_match(card, sel, grand):
    """A missing owner, colour or percentage cannot prove an exclusion false."""
    unknown = set()
    if card.member is None:
        unknown.update(("member", "role"))
    if card.slot is None:
        unknown.add("slot")
    if card.color in (None, "unknown"):
        unknown.add("color")
    if not card.np and card.crit is None:
        unknown.update(("minCrit", "maxCrit"))
    return _matches(card, {k: v for k, v in sel.items() if k not in unknown}, grand)


def choose(pool, rows, grand=None, *, relax=False):
    """First complete row wins. No greedy reservation of a card needed by a later position."""
    grand = grand or {}
    for row in rows:
        options = []
        for selectors in row["slots"]:
            ranks = {}
            for card in pool:
                for i, sel in enumerate(selectors):
                    if _matches(card, sel, grand, relax):
                        ranks[card] = (i, -1 if "maxCrit" in sel else 1)
                        break
            options.append(ranks)
        if not all(options):
            continue
        best = score = None
        for hand in permutations(pool, 3):
            if any(c not in r for c, r in zip(hand, options)):
                continue
            if any(flag and not a.np and not b.np and (not a.slot or not b.slot or a.slot == b.slot)
                   for flag, a, b in zip(row.get("different", ()), hand, hand[1:])):
                continue
            colors = {c.color for c in hand}
            chain = row.get("chain")
            if chain == "same" and (len(colors) != 1 or not colors <= {"B", "A", "Q"}):
                continue
            if chain == "BAQ" and colors != {"B", "A", "Q"}:
                continue
            if any(not any(_matches(c, s, grand) for c in hand) for s in row.get("include", ())):
                continue
            if any(any(_could_match(c, s, grand) for c in hand) for s in row.get("exclude", ())):
                continue
            ranks = [r[c] for r, c in zip(options, hand)]
            priority = -sum(weight * rank[0] for weight, rank in zip((10, 1, 3), ranks))
            crit = sum((c.crit or 0) * rank[1] for c, rank in zip(hand, ranks))
            key = (priority, crit) if row.get("colorFirst", True) else (crit, priority)
            if score is None or key > score:
                best, score = hand, key
        if best:
            return tuple(c.pick for c in best)
    return ()


def check_condition(cond, *, numbers, statuses, ready, pool, grand=None, order=None):
    """None means insufficient evidence, including for inverted predicates."""
    results = []
    for slot, op, value in cond.get("np", ()):
        number = numbers.get(slot)
        results.append(None if number is None else (number >= value if op == ">=" else number <= value))
    for key, mapping in (("statuses", statuses), ("ready", ready)):
        for slot, name, expected in cond.get(key, ()):
            flag = mapping.get((slot, name))
            results.append(None if flag is None else flag == expected)
    if cond.get("cards"):
        hit = choose(pool, cond["cards"], grand)
        selectors = [s for row in cond["cards"] for options in
                     (*row["slots"], row.get("include", ()), row.get("exclude", ())) for s in options]
        uncertain = any(_could_match(c, s, grand or {}) and not _matches(c, s, grand or {})
                        for c in pool for s in selectors)
        if not hit:
            for slot in (1, 2, 3):
                if ready.get((slot, "card"), False) is not None:
                    continue
                possible = Candidate(CardPick(PrimitiveKind.SELECT_NP, slot), slot,
                                     order[slot-1] if order else None, None, None)
                if any(_could_match(possible, s, grand or {}) for s in selectors):
                    uncertain = True
                    break
            if any(any(row.get("different", ())) or row.get("chain", "any") != "any" for row in cond["cards"]):
                uncertain |= any(c.slot is None or c.color in (None, "unknown") for c in pool)
        results.append(True if hit else None if uncertain or not pool else False)
    if None in results:
        return None
    return all(results) != cond.get("invert", False)


@dataclass
class WaveCursor:
    """Only a settled attack advances the within-wave clock."""
    wave: int = 0
    total: int = 0
    played: int = 0

    def locate(self, data, reading):
        waves = data["waves"]
        require(reading is not None, "轮次读取失败")
        wave, total = reading
        require(1 <= wave <= total and wave >= self.wave and (not self.total or self.total == total),
                "轮次倒退或总场次改变")
        if wave != self.wave:
            self.played = 0
            self.wave, self.total = wave, total
        index = sum(waves[:wave-1]) + self.played
        limit = sum(waves) if wave == total and data.get("borrowLast") else sum(waves[:wave])
        return index if index < limit else None
