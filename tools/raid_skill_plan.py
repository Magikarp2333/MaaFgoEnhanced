"""Read-only QP reduction planning. No game input, network calls or journal writes.

load_catalog() reads a local Laplace testdata/game directory. The reference
costs are never player evidence. Supply two independently verified Observations
covering all owned native 5- and 4-star copies, then two fresh Quotes read
from the ordinary-skill confirmation panel. A quote must enumerate every
material and the available quantities. No runner is connected to this module.

    planner = SkillPlanner("mumu0", load_catalog(game_dir))
    step = planner.plan(first, second)
    if step:
        planner.review(confirmation_a, confirmation_b)
        # External actions are outside this module. Never retry a lost acknowledgement.
        planner.verify(after_a, after_b)

A verification error freezes that session. The first step requires >= 9.8B.
Once started, a new step is possible only while the verified balance exceeds
9B. The final single level may cross 9B. Never switch to 4-star copies while
even one 5-star ordinary skill is below 9, including locked or unaffordable ones.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, replace
import json
from pathlib import Path


START_QP = 9_800_000_000
STOP_QP = 9_000_000_000
MAX_QP = 9_999_999_999
# Many unrelated items, including lore #6999, share the "skillLvUp" type.
# Require a known ordinary gem/material ID as well as the type.
ORDINARY_ITEMS = frozenset((*range(6001, 6008), *range(6101, 6108), *range(6201, 6208),
                            *range(6501, 6504), *range(6505, 6566)))
# Index is the current level. No 9 -> 10 entry exists.
FEES = {
    5: (0, 200000, 400000, 1200000, 1600000, 4000000, 5000000, 10000000, 12000000),
    4: (0, 100000, 200000, 600000, 800000, 2000000, 2500000, 5000000, 6000000),
}


class Unverified(ValueError):
    """Stop and reconcile. Do not infer success or resubmit an uncertain step."""


def _require(condition, reason):
    if not condition:
        raise Unverified(reason)


def _int(value, low=1, high=MAX_QP):
    return type(value) is int and low <= value <= high


def _unique(pairs):
    result = {}
    for k, v in pairs:
        _require(k not in result, "资料库字段重复")
        result[k] = v
    return result


def _indexed(rows):
    result = {}
    _require(isinstance(rows, list) and rows, "缺少本地条目")
    for row in rows:
        _require(isinstance(row, dict) and _int(row.get("id")) and row["id"] not in result,
                 "资料库 ID 无效或重复")
        result[row["id"]] = row
    return result


@dataclass(frozen=True)
class Cost:
    qp: int
    items: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class Reference:
    rarity: int
    # Keyed by current ordinary skill level, never by append slot or target level.
    costs: dict[int, Cost]


def build_catalog(servants, items):
    """Restrict reference rows to known regular servants and complete ordinary upgrade steps."""
    materials = _indexed(items)
    result = {}
    for sid, row in _indexed(servants).items():
        stars = row.get("rarity")
        if (not _int(stars, 4, 5) or row.get("type") not in (None, "normal")
                or {s.get("num") for s in row.get("skills", ()) if isinstance(s, dict)
                    and s.get("svtId") == sid and _int(s.get("num"), 1, 3)} != {1, 2, 3}):
            continue
        levels = row.get("skillMaterials")
        if not isinstance(levels, dict):
            continue
        costs = {}
        for level in range(1, 9):
            raw = levels.get(str(level))
            if (not isinstance(raw, dict) or set(raw) != {"qp", "items"}
                    or not _int(raw["qp"]) or raw["qp"] != FEES[stars][level]
                    or not isinstance(raw["items"], list) or not raw["items"]):
                continue
            counts = {}
            for entry in raw["items"]:
                if not isinstance(entry, dict) or set(entry) != {"itemId", "amount"}:
                    break
                item, count = entry["itemId"], entry["amount"]
                if (not _int(item) or item not in ORDINARY_ITEMS or item in counts
                        or materials.get(item, {}).get("type") != "skillLvUp" or not _int(count)):
                    break
                counts[item] = count
            else:
                costs[level] = Cost(raw["qp"], tuple(sorted(counts.items())))
        if len(costs) == 8:
            result[sid] = Reference(stars, costs)
    return result


def load_catalog(game_dir):
    """Use a trusted local Laplace directory. No download or generated cache."""
    root = Path(game_dir)
    def read(path):
        return json.loads(path.read_text("utf-8-sig"), object_pairs_hook=_unique)
    files = sorted(root.glob("servants.[0-9]*.json"))
    return build_catalog([row for path in files for row in read(path)], read(root / "items.json"))


@dataclass(frozen=True)
class Owned:
    copy_id: str
    servant_id: int
    native_rarity: int
    normal_levels: tuple[int, int, int]
    unlocked: tuple[bool, bool, bool]


@dataclass(frozen=True)
class Observation:
    account: str
    sample_id: str
    qp: int
    roster: tuple[Owned, ...]
    inventory: dict[int, int]
    complete: bool  # Explicitly verified coverage of native 4/5-star owned copies.


@dataclass(frozen=True)
class Step:
    account: str
    copy_id: str
    servant_id: int
    native_rarity: int
    slot: int  # Ordinary skills 1, 2 or 3
    level: int
    target: int
    cost: Cost


@dataclass(frozen=True)
class Quote:
    """Actual live panel fields, separately read. Do not copy them from a Step."""
    account: str
    sample_id: str
    copy_id: str
    servant_id: int
    native_rarity: int
    kind: str
    slot: int
    level: int
    target: int
    unlocked: bool
    qp: int
    fee: int
    required: dict[int, int]
    available: dict[int, int]
    complete: bool


def _counts(items, minimum):
    return isinstance(items, dict) and all(_int(k) and _int(v, minimum) for k, v in items.items())


def _observed(row, catalog):
    _require(isinstance(row, Observation) and row.complete is True, "持有清单或读数未确认完整")
    _require(_int(row.qp, 0) and _counts(row.inventory, 0), "QP 或库存读数无效")
    _require(type(row.roster) is tuple and row.roster, "未确认自有四、五星从者清单")
    copies = set()
    for member in row.roster:
        _require(isinstance(member, Owned) and isinstance(member.copy_id, str) and member.copy_id.strip()
                 and member.copy_id not in copies, "个体身份不唯一")
        copies.add(member.copy_id)
        _require(_int(member.servant_id) and member.servant_id in catalog
                 and _int(member.native_rarity, 4, 5)
                 and member.native_rarity == catalog[member.servant_id].rarity,
                 "从者原生星级、身份或普通技能材料表不明")
        _require(type(member.normal_levels) is tuple and len(member.normal_levels) == 3 and
                 all(_int(level, 1, 10) for level in member.normal_levels), "三项普通技能等级不明")
        _require(type(member.unlocked) is tuple and len(member.unlocked) == 3 and all(
            type(flag) is bool and (flag or level == 1)
            for flag, level in zip(member.unlocked, member.normal_levels)), "技能解锁状态不明或矛盾")


def _choose(state, catalog):
    for stars in (5, 4):
        incomplete = False
        for member in state.roster:
            if member.native_rarity != stars:
                continue
            for slot, (level, unlocked) in enumerate(zip(member.normal_levels, member.unlocked), 1):
                if level >= 9:
                    continue
                incomplete = True
                if not unlocked:
                    continue
                cost = catalog[member.servant_id].costs.get(level)
                _require(cost and cost.qp == FEES[stars][level] and cost.items and
                         len(dict(cost.items)) == len(cost.items) and _counts(dict(cost.items), 1)
                         and all(k in ORDINARY_ITEMS for k, _ in cost.items), "费用或普通素材不明")
                _require(all(k in state.inventory for k, _ in cost.items), "缺少技能所需素材的当前持有数")
                if any(state.inventory[k] <= n for k, n in cost.items):
                    continue
                return Step(state.account, member.copy_id, member.servant_id, stars, slot, level, level+1, cost)
        _require(not incomplete, f"{stars}星仍有未达 9 级的技能，均未解锁或素材不足以保留至少一份")
    return None


class SkillPlanner:
    """A single account, one verified level at a time. Never executes an action."""
    def __init__(self, account, catalog):
        _require(isinstance(account, str) and account.strip(), "缺少账号绑定")
        self.account = account
        self._catalog = deepcopy(catalog)
        self._seen = set()
        self._last = self._step = None
        self.stage = "idle"

    def _pair(self, first, second, validate):
        for row in (first, second):
            validate(row)
            _require(row.account == self.account and isinstance(row.sample_id, str)
                     and row.sample_id.strip() and row.sample_id not in self._seen, "账号不符或重复使用旧读数")
            self._seen.add(row.sample_id)
        _require(replace(first, sample_id=second.sample_id) == second, "两次核验读数不一致")

    def plan(self, first: Observation, second: Observation) -> Step | None:
        _require(self.stage in ("idle", "verified"), "上一等级尚未复核，或本次已停止")
        self.stage = "blocked"
        self._pair(first, second, lambda row: _observed(row, self._catalog))
        if self._last is not None:
            _require(replace(self._last, sample_id=second.sample_id) == second, "核验后余额、库存或从者有变动")
        elif second.qp < START_QP:
            self.stage = "below_trigger"
            return None
        if second.qp <= STOP_QP:
            self.stage = "target_reached"
            return None
        self._step = _choose(second, self._catalog)
        self._last = deepcopy(second)
        self.stage = "planned" if self._step else "all_complete"
        return self._step

    def review(self, first: Quote, second: Quote) -> Step:
        """Confirm exact cost, holdings and identity twice before a prospective level."""
        _require(self.stage == "planned", "没有待复核的单级计划")
        self.stage = "blocked"
        step, old = self._step, self._last

        def check(q):
            _require(isinstance(q, Quote) and q.complete is True and q.unlocked is True
                     and q.kind == "normal", "禁止追加、未解锁技能或不完整的确认页")
            _require(_int(q.servant_id) and _int(q.native_rarity, 4, 5) and _int(q.slot, 1, 3)
                     and _int(q.level, 1, 8) and _int(q.target, 2, 9)
                     and (q.copy_id, q.servant_id, q.native_rarity, q.slot, q.level, q.target)
                     == (step.copy_id, step.servant_id, step.native_rarity, step.slot, step.level, step.target),
                     "目标从者、普通技能或单级提升不一致")
            _require(_int(q.qp) and q.qp == old.qp and q.qp > STOP_QP
                     and _int(q.fee) and q.fee == step.cost.qp, "持有或所需 QP 不一致")
            _require(_counts(q.required, 1) and _counts(q.available, 0)
                     and q.required == dict(step.cost.items)
                     and q.available == {k: old.inventory[k] for k in q.required}
                     and all(q.available[k] > n for k, n in q.required.items()), "材料清单、库存或用量不一致")

        self._pair(first, second, check)
        self.stage = "awaiting_result"
        return step

    def verify(self, first: Observation, second: Observation) -> str:
        """Compare the complete post-state. A lost or inconsistent result can never be replayed."""
        _require(self.stage == "awaiting_result", "未完成确认页复核或已核销")
        self.stage = "blocked"
        self._pair(first, second, lambda row: _observed(row, self._catalog))
        step, old = self._step, self._last
        expected = dict(old.inventory)
        for k, n in step.cost.items:
            expected[k] -= n
        _require(second.qp == old.qp-step.cost.qp and second.inventory == expected,
                 "实际 QP 或材料变动与本级计划不一致")
        roster = []
        for member in old.roster:
            if member.copy_id == step.copy_id:
                levels = list(member.normal_levels)
                levels[step.slot-1] = step.target
                member = replace(member, normal_levels=tuple(levels))
            roster.append(member)
        _require(tuple(roster) == second.roster, "未确认指定个体和技能恰好升一级，或其他技能发生变化")
        self._last, self._step = deepcopy(second), None
        self.stage = "target_reached" if second.qp <= STOP_QP else "verified"
        return self.stage
