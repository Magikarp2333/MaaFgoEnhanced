"""Offline card scoring and automatic skill selection over observed battle state."""
from __future__ import annotations

from itertools import permutations
from typing import List, Tuple

if __package__ and __package__.endswith(".modules.battle"):
    from ...battle.core.enums import CardColor, PrimitiveKind
    from ...battle.core.models import BattleState, CardPick, CommandCard, ServantSkillAction, is_slot
    from ...battle.core.policy import CardPolicy, Goal, NativeCardStrategy, SkillPolicy
else:
    from battle.core.enums import CardColor, PrimitiveKind
    from battle.core.models import BattleState, CardPick, CommandCard, ServantSkillAction, is_slot
    from battle.core.policy import CardPolicy, Goal, NativeCardStrategy, SkillPolicy


_GOAL_COLOR = {
    Goal.FINISH_WAVE: CardColor.BUSTER,
    Goal.BUILD_NP: CardColor.ARTS,
    Goal.BUILD_STARS: CardColor.QUICK,
}
_DEFAULT_COLOR_WEIGHTS = {CardColor.BUSTER: 3, CardColor.ARTS: 2, CardColor.QUICK: 1}
# 三色链已享受全部首卡加成。保留原默认最高位置分 19（绿蓝红的 10 + 4 + 3 + 2），
# 只调整排列偏好，不与普通首尾卡加分叠加。蓝卡固定在首位时留红卡收尾。
_MIGHTY_POSITION_SCORE = {
    (CardColor.BUSTER, CardColor.QUICK, CardColor.ARTS): 19,
    (CardColor.QUICK, CardColor.ARTS, CardColor.BUSTER): 18,
    (CardColor.QUICK, CardColor.BUSTER, CardColor.ARTS): 17,
    (CardColor.ARTS, CardColor.QUICK, CardColor.BUSTER): 16,
    (CardColor.BUSTER, CardColor.ARTS, CardColor.QUICK): 14,
    (CardColor.ARTS, CardColor.BUSTER, CardColor.QUICK): 13,
}


def uses_native_card_fill(policy: CardPolicy) -> bool:
    native = policy.native_strategy
    return (native.enabled or native.fill_priority == "servant"
            or bool(native.preferred_servant_ids or native.preferred_slots))


def prefer_higher_crit(
    picks: Tuple[CardPick, ...], cards: Tuple[CommandCard, ...],
) -> Tuple[CardPick, ...]:
    """在既定出卡位置内，优先选同一从者、同色且可攻击的高暴击率面卡。"""
    positions = {pick.slot: index for index, pick in enumerate(picks)
                 if pick.kind is PrimitiveKind.SELECT_CARD}
    groups: dict[tuple[int, str | None, CardColor], list[CommandCard]] = {}
    for card in cards:
        if (card.can_attack and card.color is not CardColor.UNKNOWN
                and is_slot(card.owner_slot, 1, 3) and is_slot(card.crit_percent, 0, 100)):
            groups.setdefault((card.owner_slot, card.owner_servant_id, card.color), []).append(card)

    ordered = list(picks)
    for group in groups.values():
        if len(group) < 2:
            continue
        selected_positions = sorted(positions[card.ui_slot] for card in group if card.ui_slot in positions)
        # 同暴击率时优先保留既定牌，未识别到暴击率的出卡位置不参与替换。
        group.sort(key=lambda card: (-(card.crit_percent or 0), positions.get(card.ui_slot, len(picks))))
        for index, card in zip(selected_positions, group):
            ordered[index] = CardPick(PrimitiveKind.SELECT_CARD, card.ui_slot)
    return tuple(ordered)


def native_preferred_owners(state: BattleState, policy: CardPolicy) -> tuple[tuple[str, ...], tuple[int, ...]]:
    """An automatic target is one actual frontline instance, never every equal ID."""
    native = policy.native_strategy
    if native.preferred_servant_ids or native.preferred_slots or native.fill_priority != "servant":
        return native.preferred_servant_ids, native.preferred_slots
    attackers = [servant for servant in state.servants if is_slot(servant.slot, 1, 3) and servant.has_attack_np]
    return ((), (min(attackers, key=lambda servant: servant.slot).slot,)) if attackers else ((), ())


def native_card_score(
    picks: Tuple[CardPick, ...], state: BattleState, policy: CardPolicy,
    *, automatic_face_slots: frozenset[int] | None = None,
    preferred_owners: tuple[tuple[str, ...], tuple[int, ...]] | None = None,
    planned_turn: bool = False,
    wildcard_picks: Tuple[CardPick, ...] = (),
) -> tuple[float, ...]:
    """Safety first, then lexicographic servant/chain objectives in selected order."""
    native = policy.native_strategy
    preferred_ids, preferred_slots = preferred_owners or native_preferred_owners(state, policy)
    faces = {card.ui_slot: card for card in state.cards}
    nps = {card.servant_slot: card for card in state.np_cards if card.available}
    automatic = tuple(faces[pick.slot] for pick in picks if pick.kind is PrimitiveKind.SELECT_CARD
                      and (automatic_face_slots is None or pick.slot in automatic_face_slots))

    def priority(value, ordered) -> float:
        return (len(ordered) - ordered.index(value)) / len(ordered) if value in ordered else 0.0

    def owner_priority(servant_id: str | None, slot: int | None) -> float:
        return max(priority(servant_id, preferred_ids),
                   priority(slot if is_slot(slot, 1, 3) else None, preferred_slots))

    owner_score = sum(owner_priority(card.owner_servant_id, card.owner_slot)
                      for card in automatic if card.can_attack)
    wildcard_owner_score = sum(
        owner_priority(nps[pick.slot].owner_servant_id, pick.slot) if pick.kind is PrimitiveKind.SELECT_NP
        else owner_priority(faces[pick.slot].owner_servant_id, faces[pick.slot].owner_slot)
        for pick in wildcard_picks
    )
    owner_scores = (wildcard_owner_score, owner_score) if wildcard_picks else (owner_score,)
    if not native.enabled:
        # Disabling enhanced chains preserves the original ordinary-card score,
        # while an explicitly selected servant-first ordering still applies.
        attackable, known_colors, chain_score = face_order_score(automatic, policy)
        return ((attackable, known_colors, *owner_scores, chain_score) if native.fill_priority == "servant"
                else (attackable, known_colors, chain_score, *owner_scores))
    weights = {c: len(policy.color_priority) - i for i, c in enumerate(policy.color_priority)}
    weights.update(native.color_weights)
    np_id_colors = dict(native.np_colors_by_servant_id)
    np_slot_colors = dict(native.np_colors_by_slot)
    colors: list[CardColor | None] = []
    owners: list[int | None] = []
    identities: list[str | None] = []
    attackable = known_colors = 0
    for pick in picks:
        if pick.kind is PrimitiveKind.SELECT_CARD:
            card = faces[pick.slot]
            colors.append(card.color if card.color is not CardColor.UNKNOWN else None)
            owners.append(card.owner_slot if is_slot(card.owner_slot, 1, 3) else None)
            identities.append(card.owner_servant_id)
            attackable += int(card.can_attack)
            known_colors += int(card.color is not CardColor.UNKNOWN)
        else:
            card = nps[pick.slot]
            # 变色宝具以当前卡面为准，未识别时再按从者 ID、前排位置回退。
            use_observed = native.prefer_same_color or policy.prefer_mighty_chain
            observed = card.color if use_observed and card.color is not CardColor.UNKNOWN else None
            colors.append(observed or np_id_colors.get(card.owner_servant_id, np_slot_colors.get(card.servant_slot)))
            owners.append(card.servant_slot)
            identities.append(card.owner_servant_id)

    n = len(picks)
    color_set = set(colors)
    chain_priorities: tuple[int, ...] = ()
    goal = policy.goal
    if native.prefer_quick_cards:
        quick_count = sum(card.can_attack and card.color is CardColor.QUICK for card in automatic)
        chain_priorities = (quick_count,)
        if quick_count:
            goal = Goal.BUILD_STARS
    if native.prefer_same_color:
        same_color_priority = 0
        if planned_turn:
            np_color = next((color for pick, color in zip(picks, colors)
                             if pick.kind is PrimitiveKind.SELECT_NP and color is not None), None)
            same_color_priority = sum(card.can_attack and card.color is np_color for card in automatic)
        elif n == 3 and len(color_set) == 1 and all(
                faces[pick.slot].can_attack for pick in picks if pick.kind is PrimitiveKind.SELECT_CARD):
            same_color_priority = _DEFAULT_COLOR_WEIGHTS.get(colors[0], 0)
        chain_priorities = (same_color_priority, *chain_priorities)

    goal_color = _GOAL_COLOR.get(goal)
    mighty_position = _MIGHTY_POSITION_SCORE.get(tuple(colors)) if policy.prefer_mighty_chain else None
    if mighty_position is not None and goal is Goal.FINISH_WAVE and weights == _DEFAULT_COLOR_WEIGHTS:
        score = mighty_position + native.mighty_chain_weight
    else:
        score = sum(weights.get(color, 0) * (n - pos) for pos, color in enumerate(colors))
        if n == 3 and len(color_set) == 1 and None not in color_set:
            score += native.same_color_chain_weight
        elif mighty_position is not None:
            score += native.mighty_chain_weight
            if colors[-1] is goal_color:
                score += 4.0
            first_for_goal = {CardColor.BUSTER: CardColor.QUICK,
                              CardColor.ARTS: CardColor.BUSTER,
                              CardColor.QUICK: CardColor.ARTS}.get(goal_color)
            if colors[0] is first_for_goal:
                score += 3.0
        if colors and goal_color is not None:
            score += 3.0 if colors[0] is goal_color else 0.0
            score += 2.0 if colors[-1] is goal_color else 0.0
    # Equal servant IDs can be two separate party members: Brave Chain needs
    # the same actual frontline instance (slot), never only equal IDs.
    if n == 3 and native.prefer_brave_chain and owners[0] is not None and len(set(owners)) == 1:
        score += native.brave_chain_weight

    if native.avoid_np_color_before_np:
        for np_index, pick in enumerate(picks):
            if (pick.kind is not PrimitiveKind.SELECT_NP or colors[np_index] is None
                    or identities[np_index] is None or not is_slot(owners[np_index], 1, 3)):
                continue
            # Matching IDs alone are insufficient when two party instances are
            # the same servant. Both the known identity and current owner slot
            # must match. Never infer an NP colour or an unknown owner.
            for face_index, before in enumerate(picks[:np_index]):
                if (before.kind is PrimitiveKind.SELECT_CARD
                        and faces[before.slot].can_attack
                        and colors[face_index] is colors[np_index]
                        and owners[face_index] == owners[np_index]
                        and identities[face_index] == identities[np_index]):
                    score -= native.np_color_preservation_weight
    chain_scores = (*chain_priorities, score)
    return ((attackable, known_colors, *owner_scores, *chain_scores) if native.fill_priority == "servant"
            else (attackable, known_colors, *chain_scores, *owner_scores))


def auto_servant_skills(
    state: BattleState, skill_policy: SkillPolicy, native: NativeCardStrategy,
) -> Tuple[ServantSkillAction, ...]:
    """无计划时按 SkillPolicy 自动决策可用的从者技能。

    规则：
    - auto_servant_skills=False → 不自动放技能
    - servant_slots 非空 → 只放指定从者的技能
    - skip_skill_indexes → 跳过指定技能索引
    - max_skills_per_turn > 0 → 每回合最多放 N 个技能
    - available is True → 加入技能序列；False（CD）或 None（未知）→ 跳过
    - 需要选择队友时优先匹配当前前排的主输出，未匹配时优先选最靠左的攻击宝具从者，再选最靠左的前排从者
    技能可用性过滤由 Runtime 的统一安全门（skip_unusable_servant_skills）兜底。
    """
    if not skill_policy.auto_servant_skills:
        return ()

    frontline = tuple(servant for servant in state.servants if is_slot(servant.slot, 1, 3))
    if not frontline:
        return ()
    # 微调同时列出从者和位置时，先匹配从者身份，再匹配位置。
    preferred_ids = {sid: rank for rank, sid in enumerate(native.preferred_servant_ids)}
    preferred_slots = {slot: rank for rank, slot in enumerate(native.preferred_slots)}
    target_ally = min(frontline, key=lambda servant: (
        preferred_ids.get(servant.servant_id, len(preferred_ids)),
        preferred_slots.get(servant.slot, len(preferred_slots)),
        not servant.has_attack_np,
        servant.slot,
    )).slot
    skills: List[ServantSkillAction] = []
    for servant in frontline:
        for idx, skill_state in enumerate(servant.skills, start=1):
            if skill_state.available is True and skill_policy.allows_auto_skill(servant.slot, idx, len(skills)):
                skills.append(ServantSkillAction(
                    servant_slot=servant.slot,
                    skill_index=idx,
                    target_ally=target_ally,
                ))
    return tuple(skills)


def face_order_score(seq: Tuple[CommandCard, ...], policy: CardPolicy) -> tuple[int, int, float]:
    if not seq:
        return 0, 0, 0.0
    weights = {c: len(policy.color_priority) - i for i, c in enumerate(policy.color_priority)}
    goal_color = _GOAL_COLOR.get(policy.goal)

    s = 0.0
    n = len(seq)
    for pos, card in enumerate(seq):
        s += weights.get(card.color, 0) * (n - pos)      # 靠前的卡权重更高
    colors = {c.color for c in seq}
    if len(colors) == 1 and CardColor.UNKNOWN not in colors:  # 已识别的同色链
        s += 5.0
    elif colors == {CardColor.BUSTER, CardColor.ARTS, CardColor.QUICK} and policy.prefer_mighty_chain:
        # 三色连锁（红蓝绿各一张）：全卡享受三种首卡染色加成，
        # 顺序偏好取决于目标：
        #   FINISH_WAVE → QAB（绿垫刀，红末位吃最高倍率）
        #   BUILD_NP    → BQA（红首位压血线，蓝末位吃140%）
        #   BUILD_STARS → ABQ（蓝首位，绿末位吃112%）
        s += 8.0
        if goal_color is not None:
            # 目标色卡放末位（吃最高位置加成）
            if seq[-1].color is goal_color:
                s += 4.0
            # 根据目标推荐首位
            if goal_color is CardColor.BUSTER:
                # FINISH_WAVE: 绿卡首位垫刀
                if seq[0].color is CardColor.QUICK:
                    s += 3.0
            elif goal_color is CardColor.ARTS:
                # BUILD_NP: 红卡首位压血线
                if seq[0].color is CardColor.BUSTER:
                    s += 3.0
            elif goal_color is CardColor.QUICK:
                # BUILD_STARS: 蓝卡首位
                if seq[0].color is CardColor.ARTS:
                    s += 3.0
    if goal_color is not None:
        # 通用：首卡/末卡目标色加分（同色链、三色链、杂色均适用）
        if seq[0].color is goal_color:
            s += 3.0
        if seq[-1].color is goal_color:
            s += 2.0
    return (sum(card.can_attack for card in seq),
            sum(card.color is not CardColor.UNKNOWN for card in seq), s)


def best_face_order(
    cards: Tuple[CommandCard, ...],
    need: int,
    policy: CardPolicy,
) -> List[int]:
    best = max(permutations(cards, need), key=lambda seq: face_order_score(seq, policy))
    return [card.ui_slot for card in best]
