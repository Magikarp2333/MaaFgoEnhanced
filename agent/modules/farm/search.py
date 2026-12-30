"""Bounded BOX search. These are suggestions; only Laplace can accept a route.

All references are one-based initial slots, including after Order Change.
Charge arithmetic is only used to prioritize trials, never to certify a kill.
"""
from dataclasses import dataclass
from itertools import combinations, product, zip_longest
from typing import Callable

from .team import class_pool


@dataclass(frozen=True)
class SearchData:
    """Read-only public data providers. No account access, compilation or simulator calls."""
    servant_data: Callable[[int], dict | None]
    planner_data: Callable[[], dict]
    battle_formula: Callable[[], dict]
    equip_filters: Callable[[], dict]
    order_change_ids: frozenset[int]


_COLOR = {1: "A", 2: "B", 3: "Q"}
_DAMAGE = {"upAtk", "upCommandall", "upCommandatk", "upNpdamage", "upDamage", "upDropnp"}
_UNSAFE = {"forceInstantDeath", "instantDeath", "replaceMember", "changeServant", "changeServantFrom", "changeServantTo"}
_OBERON = 2800100


def _number(value, level):
    if isinstance(value, dict):
        if "overcharge" in value:
            return value["overcharge"][0]
        series = value.get("skill_level") or value.get("np_level")
        return series[level - 1] if series and 1 <= level <= len(series) else 0
    return value or 0


def _unsafe(effects):
    return any(e.get("type") in _UNSAFE or e.get("original_type") in _UNSAFE
               or ("rate" in e and _number(e["rate"], 1) < 100)
               for e in effects)


@dataclass(frozen=True)
class _Skill:
    num: int
    cd: int
    targeted: bool
    effects: tuple

    def amount(self, effect, own, color):
        return sum(n for kind, scope, card, n, _ in self.effects
                   if kind == effect and (not card or card == color)
                   and (scope in ("ptAll", "ptOne") or
                        (scope == "self" if own else scope in ("ptOther", "ptOneOther", "ptAllOther"))))

    def buffs(self, own, color):
        return sum(self.amount(k, own, color) for k in _DAMAGE)

    def duration(self):
        return max((turns for kind, _, _, _, turns in self.effects if kind in _DAMAGE), default=0)


def _skills(facts, member):
    versions = member.get("skillIds") or [0] * 3
    for default in facts.get("skills", ()):
        num = default["num"]
        level = member["skillLvs"][num - 1]
        if not level or member["limitCount"] < (0, 1, 3)[num - 1]:
            continue
        identity = versions[num - 1] or default["id"]
        skill = next((s for s in facts["skillVariants"] if s["id"] == identity), None)
        if not skill or skill.get("interaction", {}).get("kind") not in (None, "none", "ally"):
            continue
        effects = skill.get("effects", [])
        if _unsafe(effects):
            continue
        values = tuple((e["type"], e["target"], e.get("card"), _number(e.get("value"), level),
                        e.get("turns") or 1)
                       for e in effects if e["type"] in _DAMAGE | {"gainNp", "shortenSkill"})
        if values:
            cd = skill.get("coolDown") or [99] * 10
            yield _Skill(num, cd[level - 1], skill["target"] == "ally", values)


@dataclass(eq=False)
class _Unit:
    member: dict
    cost: int
    job: str
    attack: float
    area: str
    color: str
    skills: tuple
    refund: float

    @property
    def sid(self):
        return self.member["svtId"]

    @property
    def friend(self):
        return self.member["supportType"] == "friend"

    def charge(self, own):
        return sum(s.amount("gainNp", own, self.color) for s in self.skills)

    def synergy(self, color):
        return sum(s.amount("gainNp", False, color) * 2 + s.buffs(False, color)
                   + s.amount("shortenSkill", False, color) * 20 for s in self.skills)


def _unit(row, friend, meta, data):
    sid = row["svtId"]
    facts = data.servant_data(sid)
    if not facts or not meta or (not friend and meta.get("cost") is None):
        return None
    np_id = row.get("tdId") or (facts.get("np") or {}).get("id")
    np = next((n for n in facts["npVariants"] if n["id"] == np_id), {})
    effects = np.get("effects", [])
    area = None if _unsafe(effects) else np.get("npType")
    refund = sum(_number(e.get("value"), row["tdLv"]) for e in effects
                 if e["type"] == "gainNp" and e["target"] in ("self", "ptAll"))
    power = max((_number(e.get("value"), row["tdLv"]) for e in effects
                 if e.get("unit") == "multiplier_percent"), default=300)
    growth = data.planner_data()["servants"].get(str(sid), {}).get("atkGrowth", [])
    attack = growth[row["lv"] - 1] if 1 <= row["lv"] <= len(growth) else row["lv"] * 100
    color = _COLOR.get(np.get("cardType"))
    attack = (attack + row.get("atkFou", 0) + (1000 if row.get("grandSvt") else 0)) * power * {"B": 1.5, "Q": 0.8}.get(color, 1)
    return _Unit(dict(row, supportType="friend" if friend else "none"), 0 if friend else meta["cost"],
                 meta["classKey"], attack, area, color, tuple(_skills(facts, row)), refund)


def _rank(unit, waves, data):
    if unit.area not in ("aoe", "single") or not unit.color:
        return 0
    if unit.area == "single" and any(len(w) > 1 for w in waves):
        return 0
    table = data.battle_formula()["classRelation"].get(unit.job, {})
    affinity = min(table.get((e.get("svt") or {}).get("className"), 1000) for w in waves for e in w)
    return unit.attack * affinity * (1 + min(100, unit.charge(True)) / 100)


def _initial(member, equips):
    append = member["appendLvs"][1]
    # Magic Load. Exact gauge including special passives is left to the verifier.
    start = (0, 10, 11, 12, 13, 14, 15, 16, 17, 18, 20)[append] + member.get("_boardNp", 0)
    for key in (("equip1", "equip2", "equip3") if member.get("grandSvt") else ("equip1",)):
        ce = member.get(key)
        if not ce:
            continue
        if key == "equip2" and member.get("classBoardData", {}).get("grandBondEquipSkillChange") is True:
            start += 50
            continue
        filters = equips.get(ce["id"], {}).get("filters") or {}
        start += (filters.get("mlb" if ce.get("limitBreak") else "base") or {}).get("initialNp") or 0
    return start


def _gear(team, shooters, equips, owned, limit):
    """Try unbound CEs first. A single confirmed copy cannot occupy two slots."""
    base = [u.member for u in team]
    budget = limit - sum(u.cost for u in team)
    if budget < 0:
        return
    yield base
    free = [i for i in dict.fromkeys(shooters) if not team[i].friend and not base[i].get("equip1")]
    if not free:
        return
    ranked, damage = [], []
    for ce in owned.values():
        record = equips.get(ce["id"]) or {}
        cost = record.get("cost")
        if cost is None or cost > budget or record.get("recognizable") is False:
            continue
        charge = _initial({"appendLvs": [0] * 5, "equip1": ce}, equips)
        if charge:
            ranked.append((-charge, cost, -ce["lv"], ce["id"]))
        facts = (record.get("filters") or {}).get("mlb" if ce.get("limitBreak") else "base") or {}
        for effect in facts.get("effects", []):
            if "npDamage" in effect.get("tags", []) and not effect.get("conditional") and effect.get("value"):
                damage.append((-effect["value"], cost, -ce["lv"], ce["id"]))
    ranked.sort()
    # Distinct initial NP thresholds are more useful than many equivalent CEs.
    thresholds = set()
    for charge, cost, _, eid in ranked:
        if charge in thresholds:
            continue
        thresholds.add(charge)
        equipped = base.copy()
        equipped[free[0]] = dict(base[free[0]], equip1=owned[eid])
        yield equipped
        if len(thresholds) == 2:
            break
    if damage:
        equipped = base.copy()
        equipped[free[0]] = dict(base[free[0]], equip1=owned[min(damage)[-1]])
        yield equipped
    if len(free) > 1:
        equipped = base.copy()
        for slot, (_, cost, _, eid) in zip(sorted(free, key=lambda i: team[i].charge(True)), ranked):
            if cost <= budget:
                equipped[slot] = dict(base[slot], equip1=owned[eid])
                budget -= cost
        if equipped != base:
            yield equipped


def _act(actor, number, target=None):
    if actor == -1:
        return {"kind": "master", "skill": number, "target": target}
    return {"kind": "skill", "actor": actor + 1, "skill": number, "target": target, "enemy": None}


def _route(team, slots, initial, mc, hardest, refund):
    """Branch over useful battery subsets per wave, backtracking on NP shortfall.

    Keep both Koyanskaya charges available for cooldown cuts, and schedule
    Oberon's delayed demerits on the final wave only. Gains are rough bounds.
    """
    final = len(slots) - 1
    skills = [(i, skill) for i, unit in enumerate(team) for skill in unit.skills]
    remaining = 100

    def visit(t, meters, cooldowns):
        nonlocal remaining
        if not remaining:
            return None
        remaining -= 1
        shooter = slots[t]
        color = team[shooter].color
        swap = t == final and len(team) == 4
        front = (0, 1, 3 if swap else 2)
        actions, batteries = [], []
        ready = cooldowns.copy()
        if swap:
            # An outgoing support can still buff or charge the attacker.
            meters = meters.copy()
            for s in team[2].skills:
                if ready.get((2, s.num), 0) > t:
                    continue
                gain = s.amount("gainNp", False, color)
                if gain or s.buffs(False, color):
                    actions.append(_act(2, s.num, shooter + 1 if s.targeted else None))
                    meters[shooter] += gain
                    for key in ready:
                        if key[0] == shooter:
                            ready[key] -= s.amount("shortenSkill", False, color)
            actions.append({"kind": "swap", "out": 3, "in": 4})
        if t == hardest:
            if mc in (20, 210):
                actions.append(_act(-1, 1))
            if mc == 1:
                actions.append(_act(-1, 2, shooter + 1))
        if mc == 40 and t == final and any(ready.get((shooter, s.num), 0) > t for s in team[shooter].skills):
            actions.append(_act(-1, 3, shooter + 1))
            for key in ready:
                if key[0] == shooter:
                    ready[key] -= 2
        # Use long buffs early, and hold single-turn buffs for the hardest wave.
        for i, s in skills:
            if i not in front or ready.get((i, s.num), 0) > t:
                continue
            if team[i].sid == _OBERON and s.num in (2, 3) and t < final:
                continue
            gain = s.amount("gainNp", i == shooter, color)
            if gain:
                batteries.append((i, s, gain))
            elif s.buffs(i == shooter, color) and (
                (i == shooter and slots.count(shooter) == 1) or t + s.duration() > hardest
                or (i == 2 and len(team) == 4 and s.duration() > 1)
            ):
                actions.append(_act(i, s.num, shooter + 1 if s.targeted else None))
                ready[i, s.num] = t + s.cd
        if mc == 30 and (-1, 2) not in ready:
            batteries.append((-1, _Skill(2, 99, True, ()), 20))

        need = 100 - meters[shooter]
        if sum(b[2] for b in batteries) < need:
            return None
        # Order the attacker's own skills before allies' cooldown reductions.
        batteries.sort(key=lambda row: (row[0] != shooter, row[0], row[1].num))
        choices = []
        for size in range(len(batteries) + 1):
            for pick in combinations(batteries, size):
                extra = sum(b[2] for b in pick) - need
                if extra < 0:
                    continue
                buffs = sum(s.buffs(i == shooter, color) for i, s, _ in pick)
                if t == final:
                    # Final wave can spend all remaining buffs, including batteries.
                    score = (-buffs, size, extra)
                else:
                    score = (extra, -buffs, size)
                choices.append((score, pick))
        for _, pick in sorted(choices, key=lambda row: row[0])[:16]:
            next_ready = ready.copy()
            next_meters = meters.copy()
            sequence = actions.copy()
            for i, s, _ in pick:
                sequence.append(_act(i, s.num, shooter + 1 if s.targeted else None))
                for ally in front:
                    if ally != shooter:
                        next_meters[ally] += sum(n for kind, scope, _, n, _ in s.effects
                                                 if kind == "gainNp" and scope == "ptAll")
                reduction = s.amount("shortenSkill", i == shooter, color)
                for key in next_ready:
                    if key[0] == shooter:
                        next_ready[key] -= reduction
                # With append 5 maxed the first use of each skill can
                # benefit from a one-turn cut. Let Laplace check the reset.
                extra_cut = i >= 0 and team[i].member["appendLvs"][4] == 10 and (i, s.num) not in ready
                next_ready[i, s.num] = t + s.cd - int(extra_cut)
            sequence.append({"kind": "np", "actor": shooter + 1})
            row = {"turn": t + 1, "mode": "replace", "actions": sequence}
            if t == final:
                return [row]
            next_meters[shooter] = team[shooter].refund + refund[t]
            later = visit(t + 1, next_meters, next_ready)
            if later:
                return [row, *later]
        return None

    return visit(0, initial, {})


def _valid(team):
    ids = [u.sid for u in team if not u.friend]
    return len(ids) == len(team) - 1 and len(ids) == len(set(ids))


def _single(units, waves, attacker, swap, data):
    """Per attacker, alternate no-swap and last-wave Oberon formations."""
    main = [u for u in units if not attacker or u.sid == attacker]
    ranked = sorted(((u, _rank(u, waves, data)) for u in main),
                    key=lambda item: (not (item[0].member.get("grandSvt") and not item[0].friend), -item[1]))
    pools = []
    for hero, score in ranked[:10]:
        if not score:
            continue
        supports = [u for u in units if u is not hero and not (u.friend and hero.friend)]
        supports.sort(key=lambda u: (-u.synergy(hero.color), u.cost))
        # Reserve room for each source even with a large friend list.
        others = [u for u in supports if not u.friend][:6] + [u for u in supports if u.friend][:5]
        reserve = [u for u in others if u.sid == _OBERON] if swap else []
        pairs = sorted(combinations(others, 2), key=lambda pair: -sum(u.synergy(hero.color) for u in pair))
        teams = []
        for a, b in pairs:
            if _valid((hero, a, b)):
                teams.append((hero, a, b))
            for last in reserve:
                if _valid((hero, a, b, last)) and not any(u.sid == _OBERON for u in (hero, a, b)):
                    teams.append((hero, a, b, last))
            if len(teams) >= 8:
                break
        pools.append(teams)
    for rows in zip_longest(*pools):
        for team in rows:
            if team:
                yield team, [0] * len(waves)


def _multi(units, waves, attacker, data):
    """Separate damage dealers per wave, including a single-target last wave."""
    if len(waves) < 2:
        return
    pools = []
    for wave in waves:
        ranked = sorted((u for u in units if _rank(u, [wave], data)),
                        key=lambda u: -_rank(u, [wave], data) * (1 + u.charge(True) / 50))
        picks = [u for u in ranked if not u.friend][:5] + [u for u in ranked if u.friend][:3]
        if attacker:
            picks = [u for u in ranked if u.sid == attacker][:2] + [u for u in picks if u.sid != attacker]
        pools.append(picks)
    if len(waves) == 2:
        ranked = sorted(units, key=lambda u: (-u.synergy(None), u.cost))
        pools.append([u for u in ranked if not u.friend][:4] + [u for u in ranked if u.friend][:3])
    for team in product(*pools):
        if _valid(team) and (not attacker or any(u.sid == attacker for u in team[:len(waves)])):
            yield team, list(range(len(waves)))


def _orders(team, slots, waves, codes, equips, box, limit, data):
    hardest = max(range(len(waves)), key=lambda n: max(e["hp"] for e in waves[n]))
    choices = [c for c in codes if len(team) == 3 or c in data.order_change_ids]
    estimates = [[0] * len(waves)]
    if slots.count(0) > 1 and team[0].color in ("A", "Q"):
        # Different approximations merely generate different timings for
        # recharging. Actual refunds are exclusively decided by Laplace.
        estimates += [[min(100, n * len(w)) for w in waves] for n in (12, 18, 26, 35)]
    seen = set()
    for party in _gear(team, slots, equips, box["equips"], limit):
        initial = [_initial(member, equips) for member in party]
        for code in choices:
            for estimate in estimates:
                turns = _route(team, slots, initial, code, hardest, estimate)
                if not turns:
                    continue
                key = (code, tuple((m.get("equip1") or {}).get("id") for m in party), str(turns))
                if key in seen:
                    continue
                seen.add(key)
                family = "多核轮换" if len(set(slots)) > 1 else "单核" if len(waves) == 1 else "单核连发"
                yield {"label": family + ("·换人" if len(team) == 4 else ""),
                       "team": party, "mysticCodeId": code, "turns": turns}


def candidates(box, quest, catalog, options, *, data: SearchData, lineup_fallback=False):
    """Yield up to maxTrials distinct routes from the user's confirmed pool."""
    waves = [stage.get("enemies", []) for stage in quest["stages"]]
    if not 1 <= len(waves) <= 3 or any(not w for w in waves):
        return
    exclude = set(options.get("exclude", ()))
    attacker = options.get("attacker")
    limit = options.get("costLimit", 117)
    max_trials = options.get("maxTrials", 24)
    metadata = {s["id"]: s for s in catalog["servants"]}
    box = class_pool(box, metadata, options.get("grandClass"))
    # The initial (headless) catalog intentionally omits CE effects.
    index = data.equip_filters().get("equips", {})
    equips = {ce["id"]: {"filters": index.get(str(ce["id"])), **ce} for ce in catalog["equips"]}
    if grand_id := options.get("_grandId"):
        grand = box["servants"][grand_id]
        locked = {grand[k]["id"] for k in ("equip1", "equip2", "equip3") if grand.get(k)}
        box = {**box, "equips": {i: ce for i, ce in box["equips"].items() if i not in locked}}
        if grand.get("equip1"):
            limit -= equips.get(grand["equip1"]["id"], {}).get("cost") or 0
    units = [_unit(m, False, metadata.get(i), data) for i, m in box["servants"].items() if i not in exclude]
    units += [_unit(m, True, metadata.get(m["svtId"]), data) for m in box["supports"]]
    units = [u for u in units if u]
    available = box["mysticCodes"]
    codes = [k for k in (210, 20, 30, 40, 1) if k in available]
    if not codes and available:
        codes = [min(available)]
    if options.get("mysticCodeId"):
        codes = [options["mysticCodeId"]] if options["mysticCodeId"] in available else []
    if not codes or not any(u.friend for u in units) or max_trials < 1:
        return
    single = _single(units, waves, attacker, bool(data.order_change_ids.intersection(codes)), data)
    multi = _multi(units, waves, attacker, data)
    variants = []
    lineups = []
    # First visit different lineups, then try different skill orders and CEs.
    # Give looping teams a larger share of the budget. A triple-attack
    # rotation has many permutations that would otherwise crowd them out.
    for n, pair in enumerate(zip_longest(single, single, multi)):
        if n >= 40:
            break
        for entry in pair:
            if entry:
                team, slots = entry
                variants.append(_orders(team, slots, waves, codes, equips, box, limit, data))
                if lineup_fallback and len(team) == 3 and sum(u.cost for u in team) <= limit:
                    lineups.append(team)
    seen = set()
    while variants:
        alive = []
        for choices in variants:
            item = next(choices, None)
            if item is None:
                continue
            alive.append(choices)
            key = str(item)
            if key not in seen:
                seen.add(key)
                yield item
                if len(seen) >= max_trials:
                    return
        variants = alive
    # Missing registration allows a class preview without inventing NP gains.
    if not seen:
        for trio in lineups[:max_trials]:
            yield {"label": "仅阵容 · 需核对宝具充能", "team": [u.member for u in trio],
                   "mysticCodeId": codes[0], "turns": []}
