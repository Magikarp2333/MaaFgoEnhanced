"""Bounded damage estimates for a verified CN free-quest turn. No controller calls."""
from dataclasses import dataclass
from itertools import combinations, permutations

from ..core.enums import CardColor, PrimitiveKind
from ..core.models import CardPick, ServantSkillAction, is_slot
from . import free_facts


# Atlas repeatLast phase 3, HUD order. Use only after the corresponding HP
# tuple and current target have been verified. The final Lyon wave has its
# own guard; it must never inherit an automatic face-only authorization.
ENEMIES = {
    93000003: ((None, ('saber', 'human'), ('saber', 'human')),
               (None, ('lancer', 'human'), ('saber', 'human')),
               (('saber', 'human'), ('lancer', 'human'), ('lancer', 'human'))),
    93000004: ((None, ('archer', 'human'), ('saber', 'human')),
               (('archer', 'human'), ('saber', 'human'), ('saber', 'human')),
               (('archer', 'human'), ('archer', 'human'), ('saber', 'human'))),
    93000005: ((('archer', 'human'), ('archer', 'human'), ('saber', 'human')),
               (('saber', 'human'), ('saber', 'human'), ('saber', 'human'))),
    93000006: ((('archer', 'human'), ('archer', 'human'), ('archer', 'human')),
               (('saber', 'human'), ('saber', 'human'), ('saber', 'human')),
               (None, ('lancer', 'human'), ('assassin', 'human'))),
    93000008: ((('assassin', 'earth'), ('assassin', 'earth'), ('assassin', 'earth')),
               (('archer', 'earth'), ('saber', 'earth'), ('assassin', 'earth'))),
    93000101: ((None, ('lancer', 'human'), ('lancer', 'human')),
               (None, ('saber', 'human'), ('saber', 'human')),
               (('saber', 'human'), ('saber', 'human'), ('saber', 'human'))),
    93000103: ((('rider', 'earth'), ('lancer', 'human'), ('lancer', 'human')),
               (None, ('rider', 'earth'), ('rider', 'earth')),
               (('rider', 'earth'), ('rider', 'earth'), ('rider', 'earth'))),
    93000104: ((None, ('saber', 'earth'), ('saber', 'earth')),
               (('assassin', 'earth'), ('lancer', 'earth'), ('lancer', 'earth'))),
    93000105: ((None, ('saber', 'human'), ('saber', 'human')),
               (('saber', 'human'), ('lancer', 'human'), ('lancer', 'human')),
               (('assassin', 'earth'), ('saber', 'human'), ('saber', 'human'))),
    93000106: ((('rider', 'earth'), ('rider', 'earth'), ('rider', 'earth')),
               (('rider', 'earth'), ('rider', 'earth'), ('rider', 'earth'))),
    93000107: ((('rider', 'earth'), ('lancer', 'human'), ('lancer', 'human')),
               (None, ('rider', 'earth'), ('rider', 'earth'))),
    93000109: ((('saber', 'human'), ('saber', 'human'), ('saber', 'human')),
               (('lancer', 'human'), ('lancer', 'human'), ('lancer', 'human')),
               (('saber', 'human'), ('lancer', 'human'), ('lancer', 'human'))),
    93000110: ((('lancer', 'earth'), ('lancer', 'earth'), ('lancer', 'earth')),
               (None, ('lancer', 'earth'), ('saber', 'earth')),
               (('assassin', 'earth'), ('assassin', 'earth'), ('assassin', 'earth'))),
}


@dataclass(frozen=True)
class Choice:
    picks: tuple
    remaining: int
    survivors: int
    skill: ServantSkillAction | None = None
    charge_slot: int | None = None

    @property
    def score(self):
        return -self.survivors, -self.remaining


def lineup(state):
    by_slot = {s.slot: s for s in state.servants}
    if len(state.servants) != 3 or set(by_slot) != {1, 2, 3}:
        return None
    if any(not s.servant_id or not s.confidence.passes(.80) for s in state.servants):
        return None
    return tuple(by_slot[i].servant_id for i in (1, 2, 3))


def usable_boosts(state, party, policy, profile):
    for member in state.servants:
        for boost in party[member.slot].skills:
            if not policy.allows_auto_skill(member.slot, boost.index, 0):
                continue
            skill = member.skills[boost.index-1]
            if (skill.available is not True or not skill.confidence.passes(profile.min_skill_confidence)
                    or skill.confidence.source != "template:no_cd"):
                continue
            targets = party if boost.target == "ally" else (None,)
            for target in targets:
                affects = (target,) if target else (member.slot,) if boost.target == "self" else tuple(party)
                yield ServantSkillAction(member.slot, boost.index, target), boost, affects


def finish_subset(forecast, state, policy, profile, original, gauges, healthy):
    """Find a sufficient AoE using only an ordered subset of the original queue.

    Require a 10% margin even at the low damage roll. No trait bonuses,
    face-card damage or NP pre-buffs are needed to justify the reduction.
    """
    candidates = {}
    for action, boost, affects in usable_boosts(state, forecast.party, policy, profile):
        candidates[action.servant_slot, action.skill_index, action.target_ally] = boost, affects
    pool = []
    for action in original:
        slot, index = action.servant_slot, action.skill_index
        if action.actor or action.target_enemy is not None:
            return None
        entry = candidates.get((slot, index, action.target_ally)) or candidates.get((slot, index, None))
        if entry:
            pool.append((action, *entry, False))
        elif (forecast.party[slot].sid == "604200" and index == 1 and action.target_ally == slot
              and policy.allows_auto_skill(slot, index, 0)):
            # Light Koyanskaya S1 also costs 1,000 party HP. Never add or
            # retarget it. Retain this native action only if already requested,
            # the whole frontline is healthy and the minimum 30 charge suffices.
            skill = next(s for s in state.servants if s.slot == slot).skills[0]
            if (skill.available is True and skill.confidence.source == "template:no_cd"
                    and skill.confidence.passes(profile.min_skill_confidence)):
                pool.append((action, free_facts.Boost(1, "self", charge=30), (slot,), True))
    for size in range(min(4, len(original))):
        options = []
        for slot, actor in forecast.party.items():
            noble, gauge = actor.np, gauges.get(slot)
            if not noble or not noble.aoe or type(gauge) is not int or not 0 <= gauge <= 300:
                continue
            for seq in combinations([item for item in pool if slot in item[2]], size):
                if gauge + sum(b.charge for _, b, _, _ in seq) < 100:
                    continue
                atk = sum(b.attack for _, b, _, _ in seq)
                card = sum(b.card for _, b, _, _ in seq if b.color == noble.color)
                boost = free_facts.Boost(0, "self", attack=atk, color=noble.color, card=card)
                hits = forecast._hits(slot, noble.color, 1, False, False, noble, boost)
                ratio = min(hits[e] / hp for e, hp in forecast.hp.items())
                costs_hp = any(cost for _, _, _, cost in seq)
                if ratio >= 1.1 and (not costs_hp or healthy()):
                    options.append((costs_hp, -ratio, slot, tuple(a for a, *_ in seq), hits))
        if options:
            _, _, slot, actions, hits = min(options, key=lambda opt: opt[:3])
            return slot, actions, hits
    return None


class Forecast:
    """Search 60 face orders and at most one confirmed offensive NP per hand."""

    def __init__(self, quest, wave, hp, target, party):
        self.party = party
        self.target = target
        self.hp = hp
        self.data = free_facts.formula()
        enemies = ENEMIES[quest][wave-1]
        # Only the current target is known. Score remaining enemies in both
        # possible orders so a projected clear never needs a lucky switch.
        self.orders = [(target, *tail) for tail in permutations(sorted(set(hp) - {target}))]
        self.base = {}
        for slot, member in party.items():
            for pos in hp:
                cls, attr = enemies[pos-1]
                rate = self.data["classAttackRate"][member.class_name]
                matchup = self.data["classRelation"][member.class_name][cls]
                affinity = self.data["attributeRelation"][member.attribute][attr]
                constants = self.data["constants"]
                self.base[slot, pos] = (member.atk * rate * matchup * affinity * constants["ATTACK_RATE"]
                                        * constants["ATTACK_RATE_RANDOM_MIN"] / 1000**5)

    def _hits(self, owner, color, index, red_first, critical, noble, buff):
        # Atlas damage formula and NiceCard.addAtk. No speculative critical,
        # special trait, extra attack, previous buff or unverified CE damage.
        rate = self.data["card"][color]["1" if noble else str(index)]["adjustAtk"] / 1000
        if buff and buff.color == color:
            rate *= 1 + buff.card
        if noble:
            rate *= noble.multiplier / 100
        else:
            rate = (rate + (.5 if red_first else 0)) * (2 if critical else 1)
        if buff:
            rate *= 1 + buff.attack
        return {e: int(self.base[owner, e] * rate) for e in self.hp}

    def _simulate(self, attacks, order):
        hp = dict(self.hp)
        previous = None
        pos = order[0]
        for owner, noble, hits in attacks:
            # Face cards by the same servant keep hitting a fallen target.
            if noble or previous != owner:
                pos = next((e for e in order if hp[e] > 0), None)
                if pos is None:
                    break
            for e in (order if noble and noble.aoe else (pos,)):
                hp[e] = max(0, hp[e] - hits[e])
            previous = None if noble else owner
        return sum(v > 0 for v in hp.values()), sum(hp.values())

    def _best(self, cards, np_slot=None, boost=None, affects=()):
        noble = self.party[np_slot].np if np_slot else None
        prefix = ()
        if noble:
            hits = self._hits(np_slot, noble.color, 1, False, False, noble,
                              boost if np_slot in affects else None)
            prefix = ((np_slot, noble, hits),)
        best = None
        # Use power and known critical chances as tie breakers.
        for order in permutations(cards, 3-len(prefix)):
            red = noble.color == "B" if noble else order[0].color is CardColor.BUSTER
            attacks = prefix + tuple(
                (c.owner_slot, None, self._hits(c.owner_slot, c.color.value, i, red,
                                              c.crit_percent == 100, None, boost if c.owner_slot in affects else None))
                for i, c in enumerate(order, len(prefix)+1))
            alive, remaining = max(self._simulate(attacks, route) for route in self.orders)
            power = sum(min(h.values()) for _, _, h in attacks)
            score = (-alive, -remaining, power, sum(c.crit_percent or 0 for c in order))
            if best is None or score > best[0]:
                best = score, order, remaining, alive
        _, order, remaining, alive = best
        picks = (CardPick(PrimitiveKind.SELECT_NP, np_slot),) if noble else ()
        picks += tuple(CardPick(PrimitiveKind.SELECT_CARD, c.ui_slot) for c in order)
        return Choice(picks, remaining, alive)

    def choose(self, state, profile, np_first, boosts=(), gauges=None, applied=(None, ())):
        cards = state.cards
        if (len(cards) != 5 or {c.ui_slot for c in cards} != set(range(1, 6))
                or any(not c.can_attack or c.color is CardColor.UNKNOWN
                       or not c.confidence.passes(max(.8, profile.min_card_confidence))
                       or not c.owner_confidence.passes(.86) or not is_slot(c.owner_slot, 1, 3)
                       or c.owner_servant_id != self.party[c.owner_slot].sid for c in cards)):
            return None
        best = self._best(cards, None, *applied)
        if not best.remaining:
            return best
        visible = set()
        eligible = []
        for card in state.np_cards:
            slot = card.servant_slot
            if not is_slot(slot, 1, 3) or slot in visible:
                return None
            visible.add(slot)
            actor = self.party[slot]
            if (np_first and actor.np and card.available and not card.blocked_reason
                    and card.confidence.passes(.8) and card.owner_confidence.passes(.8)
                    and card.owner_servant_id == actor.sid
                    and (card.color is None or card.color.value == actor.np.color)):
                eligible.append(slot)
        for slot in eligible:
            proposal = self._best(cards, slot, *applied)
            if proposal.score > best.score:
                best = proposal
        if not best.remaining or applied[0]:
            return best
        # Only pay for returning to the skill page if one allowed skill
        # changes the predicted result to a clear. Never submit a forecast NP.
        # At the same skill cost prefer ordinary cards, then a visible NP,
        # then a predicted unlock. Never assume a charge produced a card.
        boosts = tuple(boosts)
        for slot in (None, *eligible):
            for action, boost, affects in boosts:
                if (boost.attack or boost.card) and not self._best(cards, slot, boost, affects).remaining:
                    return Choice(best.picks, best.remaining, best.survivors, action)
        for action, boost, affects in boosts:
            if np_first and gauges and boost.charge:
                for slot in affects:
                    value = gauges.get(slot)
                    if (self.party[slot].np and slot not in visible and type(value) is int
                            and 0 <= value < 100 <= value + boost.charge
                            and not self._best(cards, slot, boost, affects).remaining):
                        return Choice(best.picks, best.remaining, best.survivors, action, slot)
        return best
