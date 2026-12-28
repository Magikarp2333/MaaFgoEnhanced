"""Plan positions and evidence checks. Re-reading a frame remains the runtime's responsibility."""
if __package__ and __package__.endswith(".modules.battle"):
    from ...battle.core.enums import PrimitiveKind
else:
    from battle.core.enums import PrimitiveKind


def fixed_positions(turn, state, roster, *, canonical, observed):
    """Map zero-based command positions to required one-based NP slots."""
    return resolve_positions(turn, state, roster, canonical=canonical, observed=observed)[0]


def resolve_positions(turn, state, roster, *, canonical, observed):
    """Return required positions and the confirmed NP owner slot eligible for auto fill."""
    if not turn.card_sequence:
        return dict(enumerate(turn.np_order)), None
    cards = turn.card_sequence[:3]
    fixed = {index: card.servant_slot for index, card in enumerate(cards)
             if card.kind is PrimitiveKind.SELECT_NP and not card.any_servant}
    # 旧作业允许单个未绑定宝具与 isAuto 混排，明确不可用时交给补牌。
    # 缺席、低分、点名成员或多个宝具均不适用。
    if state is not None and len(fixed) == 1 and len(cards) > 1:
        index, slot = next(iter(fixed.items()))
        automatic = all(c.kind is PrimitiveKind.SELECT_CARD and c.servant_slot == 0 and c.color is None
                        for i, c in enumerate(cards) if i != index)
        expected = canonical(roster[slot - 1])
        if automatic and cards[index].actor is None:
            for card in state.np_cards:
                if (card.servant_slot == slot and not card.available and observed(card)
                        and (not expected or canonical(card.owner_servant_id) == expected)):
                    # 原来的无阵容补牌仍可用，但不能据此推断需要复核的成员。
                    return {}, slot if expected and card.available is False else None
    return fixed, None


def owner_observed(card, roster, *, canonical, minimum):
    # 旧感知仅给出一个卡面分数。有独立归属分数时也必须达标。
    if (card.owner_confidence.source or card.owner_confidence.value) and not card.owner_confidence.passes(
            minimum):
        return False
    return (card.confidence.passes(minimum)
            and (canonical(card.owner_servant_id) is not None
                 or not roster[card.servant_slot - 1]))


def inspect_required(state, required, roster, *, canonical, observed):
    """Return expected owners, slots needing a second read, and any confirmed mismatch."""
    expected = {slot: canonical(roster[slot - 1]) for slot in required}
    missing = set(required)
    for card in state.np_cards:
        slot = card.servant_slot
        if slot not in missing:
            continue
        seen = canonical(card.owner_servant_id)
        if not observed(card):
            continue
        if expected[slot] and seen and expected[slot] != seen:
            return expected, missing, True
        if card.available and not card.blocked_reason:
            missing.remove(slot)
    return expected, missing, False
