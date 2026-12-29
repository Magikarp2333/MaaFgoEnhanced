"""Optional public combat facts for the ordinary free-quest strategy.

Public estimates use standard max level and minimum effects. Only verified
owned rows may refine these, without assuming upgrades or equipment.
"""
from dataclasses import dataclass, replace
from functools import lru_cache
from math import isfinite


@dataclass(frozen=True)
class Noble:
    color: str
    aoe: bool
    multiplier: float  # percent, without trait bonuses


@dataclass(frozen=True)
class Boost:
    index: int
    target: str
    attack: float = 0.0
    color: str = ""
    card: float = 0.0
    charge: int = 0  # NP points
    charge_levels: tuple[int, ...] = ()


@dataclass(frozen=True)
class Fighter:
    sid: str
    atk: int
    class_name: str
    attribute: str
    np: Noble | None
    skills: tuple[Boost, ...]


# The compact effects omit some field, gender and form restrictions. Only
# admit skill IDs whose unconditional targets have also been checked against
# the public descriptions. Unknown versions disqualify the entire skill slot.
_REVIEWED = {
    "ptOne": {
        108650, 108655, 127015, 159550, 179650, 179655, 231350, 323650, 498451,
        590551, 762350, 762550, 840550, 840551, 907550, 940450, 2009650, 2104450,
        2111550, 2113551, 2124650, 2602450,
    },
    "ptAll": {
        3450, 3550, 3800, 4550, 5150, 5350, 5351, 5450, 5551, 35450, 35550, 35551,
        143551, 175450, 176550, 182350, 215550, 220450, 220550, 305450, 321550,
        343450, 375550, 406650, 487550, 507450, 627550, 697650, 705550, 761450,
        841650, 842550, 858650, 862350, 902650, 2012551, 2032449, 2115650, 2129549,
        2132350, 2201550, 2614550,
    },
    "self": {
        17250, 17350, 39349, 39350, 39451, 39550, 39551, 47650, 89450, 89550, 90150,
        90451, 90550, 92549, 92550, 94350, 94450, 115350, 127010, 142650, 142655,
        149450, 150000, 155550, 192450, 193450, 195551, 200650, 212450, 213450,
        217550, 221550, 226550, 230550, 232550, 234350, 240550, 248350, 259450,
        272550, 281550, 289550, 298250, 312650, 318450, 370650, 397550, 408650,
        447551, 477551, 520650, 560650, 591551, 618650, 625550, 625551, 637650,
        669550, 682350, 682450, 694650, 720450, 773451, 778550, 783650, 792550,
        814450, 824550, 850550, 896550, 922450, 927451, 936550, 959550, 2029650,
        2058550, 2092350, 2137450, 2164450, 2229550, 2232550, 2247000, 2248650,
        2288350, 2296550, 2308451, 2314650, 2332550, 2356650, 2391450, 2533550,
        2562350, 2569350, 2649550, 2718350,
    },
}
_TARGET = {"ptOne": "ally", "ptAll": "party", "self": "self"}
_COLORS = {1: "A", 2: "B", 3: "Q"}
_CARD_TRAIT = {"A": "cardArts", "B": "cardBuster", "Q": "cardQuick"}
_UNITS = {"gainNp": "np_points", "upAtk": "percent", "upCommandall": "percent"}
_BENIGN = {
    "upCriticaldamage", "addMaxhp", "upDropnp", "upNpdamage", "upDefence",
    "gainHp", "invincible", "gainStar", "upCriticalpoint", "upStarweight",
}
_SKILL_FIELDS = {
    "type", "value", "unit", "timing", "target", "turns", "progress_self_turn", "self_traits", "card",
}
_NP_ALLY = _BENIGN | _UNITS.keys() | {"pierceInvincible", "breakAvoidance", "pierceDefence", "upDamage"}
_NP_ENEMY = {
    "downDefence", "downCriticalrate", "downDefencecommandall", "downAtk", "downTolerance",
    "donotSkill", "donotNoble", "donotAct", "delayNpturn",
}
_INVALID = (ImportError, OSError, AttributeError, KeyError, TypeError, IndexError, ValueError, OverflowError)


def _source():
    # Android builds can omit the editor and its data entirely.
    if __package__ and __package__.endswith(".battle.runtime"):
        from ...battle_editor.ai_team import planner_data
    else:
        from battle_editor.ai_team import planner_data
    return planner_data


@lru_cache(maxsize=1)
def formula() -> dict | None:
    try:
        data = _source().battle_formula()
        keys = ("classAttackRate", "classRelation", "attributeRelation", "card", "constants")
        if all(isinstance(data[k], dict) and data[k] for k in keys):
            return data
    except _INVALID:
        pass
    return None


def _levels(value, axis: str, size: int) -> tuple:
    if isinstance(value, dict):
        values = value.get(axis)
        if set(value) != {axis} or not isinstance(values, list) or len(values) != size:
            return ()
    else:
        values = [value] * size
    if all(type(n) in (float, int) and isfinite(n) and n > 0 for n in values):
        return tuple(values)
    return ()


def _boost(skill, level=None) -> Boost | None:
    amounts = {}
    scope = color = ""
    for effect in skill["effects"]:
        kind, target = effect["type"], effect["target"]
        if (effect.keys() - _SKILL_FIELDS or effect["timing"] != "on_cast"
                or target not in (*_TARGET, "party")):
            return None
        if kind in _BENIGN:
            continue
        if (kind not in _UNITS or effect.get("unit") != _UNITS[kind] or kind in amounts
                or skill["id"] not in _REVIEWED.get(target, ()) or scope and scope != target):
            return None
        scope = target
        if kind == "upCommandall":
            color = effect.get("card")
            if color not in _CARD_TRAIT or effect.get("self_traits") != [_CARD_TRAIT[color]]:
                return None
        elif "card" in effect or "self_traits" in effect:
            return None
        levels = _levels(effect["value"], "skill_level", 10)
        if not levels:
            return None
        amounts[kind] = levels if level is None else (levels[level-1],) * 10
    interaction = "ally" if scope == "ptOne" else "none"
    if (not scope or skill.get("target") != interaction
            or skill.get("interaction") != {"kind": interaction}):
        return None
    charges = tuple(int(n) for n in amounts.get("gainNp", ()))
    return Boost(skill["num"], _TARGET[scope], min(amounts.get("upAtk", (0,))) / 100, color,
                 min(amounts.get("upCommandall", (0,))) / 100, min(charges, default=0), charges)


def _skills(variants, levels=None):
    for index in (1, 2, 3):
        versions = [_boost(v, levels[index-1] if levels else None) for v in variants if v["num"] == index]
        if not versions or None in versions or len({v.target for v in versions}) != 1:
            continue
        attack = min(v.attack for v in versions)
        charges = tuple(map(min, zip(*(v.charge_levels for v in versions))))
        charge = min(charges, default=0)
        card = min(v.card for v in versions) if len({v.color for v in versions}) == 1 else 0.0
        if attack or charge or card:
            yield Boost(index, versions[0].target, attack, versions[0].color if card else "", card, charge, charges)


def _noble(variants, level=None) -> Noble | None:
    result = None
    for version in variants:
        color = _COLORS.get(version["cardType"])
        target = {"single": "enemy", "aoe": "enemyAll"}.get(version["npType"])
        if not color or not target:
            return None
        power = None
        for effect in version["effects"]:
            kind, scope = effect["type"], effect["target"]
            if effect["timing"] == "damage":
                if (power is not None or scope != target or effect.get("unit") != "multiplier_percent"
                        or kind not in {"damageNp", "damageNpPierce", "damageNpIndividual"}
                        or effect.keys() - {"type", "timing", "target", "value", "unit",
                                            "super_effective_trait", "super_effective_percent"}):
                    return None
                levels = _levels(effect["value"], "np_level", 5)
                power = float(levels[level-1] if level and levels else min(levels, default=0))
                if not power:
                    return None
            elif (version.get("id") == 2300501 and kind == "unparsed" and scope == "self"
                  and effect["timing"] == "before_damage" and effect.get("original_type") == "addFieldChangeToField"):
                # Archetype: Earth changes the field to Millennium Castle. It
                # contributes no damage or charge to this estimate.
                continue
            elif (effect["timing"] not in ("before_damage", "after_damage")
                  or not ((scope in (*_TARGET, "party", "ptOther") and kind in _NP_ALLY)
                          or (scope in ("enemy", "enemyAll") and kind in _NP_ENEMY))):
                return None
        aoe = target == "enemyAll"
        if not power or result and (result.color != color or result.aoe != aoe):
            return None
        result = Noble(color, aoe, min(result.multiplier, power) if result else power)
    return result


@lru_cache(maxsize=512)
def fighter(sid: str) -> Fighter | None:
    if not isinstance(sid, str) or not sid.isascii() or not sid.isdecimal():
        return None
    try:
        source = _source()
        facts = source.servant_data(int(sid))
        growth = source.planner_data()["servants"][sid]
        level = growth["lvMax"]
        if not facts or type(level) is not int or level <= 0:
            return None
        atk = growth["atkGrowth"][level - 1]
        job, attribute = facts["combat"]["class"], facts["combat"]["attribute"]
        if (type(atk) is not int or atk <= 0 or not isinstance(job, str) or not job
                or not isinstance(attribute, str) or not attribute):
            return None
        return Fighter(sid, atk, job, attribute, _noble(facts["npVariants"]),
                       tuple(_skills(facts["skillVariants"])))
    except _INVALID:
        return None


def trained(sid: str, row: dict) -> Fighter | None:
    """Apply a caller-supplied load_box member without caching account data."""
    base = fighter(sid)
    if not base or not isinstance(row, dict) or str(row.get("svtId")) != sid:
        return base
    uncertain = row.get("uncertain", [])
    if not isinstance(uncertain, (list, tuple)):
        return base
    atk = base.atk
    level = row.get("lv")
    if "lv" not in uncertain and type(level) is int and 1 <= level <= 120:
        try:
            growth = _source().planner_data()["servants"][sid]["atkGrowth"][level - 1]
        except _INVALID:
            return base
        if type(growth) is int and growth > 0:
            fou = row.get("atkFou")
            atk = growth
            if "atkFou" not in uncertain and type(fou) is int and 0 <= fou <= 3000:
                atk += fou
    levels = row.get("skillLvs")
    known = ("skillLvs" not in uncertain and isinstance(levels, (list, tuple)) and len(levels) == 3
             and all(type(n) is int and 0 <= n <= 10 for n in levels))
    limit = row.get("limitCount")
    skills = []
    for boost in base.skills:
        index = boost.index - 1
        if ("limitCount" not in uncertain and type(limit) is int and 0 <= limit < (0, 1, 3)[index]):
            continue
        if known:
            if not levels[index]:
                continue
            if boost.charge_levels:
                boost = replace(boost, charge=boost.charge_levels[levels[index] - 1])
        skills.append(boost)
    return replace(base, atk=atk, skills=tuple(skills))


def finisher(sid, row):
    """Require a complete owned actor for shortening a normal boss rotation."""
    if (not row or str(row.get("svtId")) != sid or row.get("limitCount") != 4
            or {"lv", "limitCount", "tdLv", "skillLvs"} & set(row.get("uncertain", ()))
            or type(row.get("lv")) is not int or not 1 <= row["lv"] <= 120
            or type(row.get("tdLv")) is not int or not 1 <= row["tdLv"] <= 5):
        return None
    levels = row.get("skillLvs", ())
    if len(levels) != 3 or not all(type(n) is int and 1 <= n <= 10 for n in levels):
        return None
    base = trained(sid, row)
    if not base:
        return None
    facts = _source().servant_data(int(sid))
    return replace(base, np=_noble(facts["npVariants"], row["tdLv"]),
                   skills=tuple(_skills(facts["skillVariants"], levels)))
