"""根据回合计划和当前画面选择技能、换人、宝具和普通卡。

按 owner_slot 匹配攻略指定的卡。原生策略只枚举尚未指定的普通卡空位，
对完整的三张牌评分，再比较同一从者同色普通卡的暴击率。
"""
from __future__ import annotations

import logging
from dataclasses import replace
from itertools import permutations, product
from typing import List, Protocol, Tuple

from . import scoring
from .strategy import DecisionFeatures

if __package__ and __package__.endswith(".modules.battle"):
    from ...battle.core.enums import CardColor, PrimitiveKind, Scene
    from ...battle.core.models import (
        BattleAction, BattlePlan, BattleState, CardPick, CommandCard, PlannedCard, TurnPlan, is_slot,
    )
    from ...battle.core.policy import BattlePolicy, CardPolicy, SkillPolicy
else:
    from battle.core.enums import CardColor, PrimitiveKind, Scene
    from battle.core.models import (
        BattleAction, BattlePlan, BattleState, CardPick, CommandCard, PlannedCard, TurnPlan, is_slot,
    )
    from battle.core.policy import BattlePolicy, CardPolicy, SkillPolicy

_LOG = logging.getLogger(__name__)


class Decider(Protocol):
    def decide(self, state: BattleState, turn_index: int = 0) -> BattleAction: ...


class RuleDecider:
    logger = _LOG
    decision_features = DecisionFeatures(turn_plan=True, automatic_observation=True)

    def __init__(self, policy: BattlePolicy | CardPolicy | None = None,
                 plan: BattlePlan | None = None, *,
                 frontline_preferred_servant_id: str | None = None) -> None:
        if isinstance(policy, BattlePolicy):
            self.policy = policy
        elif isinstance(policy, CardPolicy):
            self.policy = BattlePolicy(card=policy)
        else:
            self.policy = BattlePolicy()
        self.plan = plan
        self.frontline_preferred_servant_id = frontline_preferred_servant_id
        native = self.card_policy.native_strategy
        if native.enabled:
            self.logger.info(
                "[NativeCardStrategy] enabled: "
                f"brave={native.brave_chain_weight if native.prefer_brave_chain else 0} "
                f"mighty={native.mighty_chain_weight if self.card_policy.prefer_mighty_chain else 0} "
                f"same_color={native.same_color_chain_weight} "
                f"prefer_same_color={native.prefer_same_color} "
                f"fill_priority={native.fill_priority} "
                f"preferred_ids={native.preferred_servant_ids} preferred_slots={native.preferred_slots}; "
                f"configured_np_colors={native.np_colors_by_servant_id}/{native.np_colors_by_slot}; "
                f"np_color_preservation={native.np_color_preservation_weight if native.avoid_np_color_before_np else 0}; "
                "组合评分使用已识别的卡色、归属及宝具颜色配置"
            )

    @property
    def card_policy(self) -> CardPolicy:
        return self.policy.card

    @property
    def skill_policy(self) -> SkillPolicy:
        return self.policy.skill

    def decide(self, state: BattleState, turn_index: int = 0) -> BattleAction:
        turn = self.plan.active_turn(turn_index) if self.plan is not None else None
        return self.decide_turn(state, turn_index, turn)

    def decide_turn(self, state: BattleState, turn_index: int, turn: TurnPlan | None) -> BattleAction:
        """主回合和实际触发的额外回合共用技能与出卡策略，不改写原计划。"""
        card_policy = self._card_policy_for(state)

        if state.scene is Scene.MAIN_BATTLE:
            return self._decide_main_battle(state, turn_index, turn, card_policy)

        # 选卡阶段
        return self._decide_command_selection(state, turn_index, turn, card_policy)

    def _card_policy_for(self, state: BattleState) -> CardPolicy:
        policy = self.card_policy
        preferred = self.frontline_preferred_servant_id
        if preferred and any(servant.servant_id == preferred and is_slot(servant.slot, 1, 3)
                             for servant in state.servants):
            return replace(policy, native_strategy=replace(policy.native_strategy,
                                                           preferred_servant_ids=(preferred,)))
        return policy

    def _pick_enemy_target(self, state: BattleState, turn_index: int) -> int | None:
        if state.scene is not Scene.MAIN_BATTLE or self.plan is None:
            return None
        turn = self.plan.active_turn(turn_index)
        return turn.target_enemy if turn is not None else None

    def _decide_main_battle(self, state: BattleState, turn_index: int,
                            tp: TurnPlan | None, card_policy: CardPolicy) -> BattleAction:
        if tp is None:
            # 无计划或计划已结束：按 SkillPolicy 自动决策可用的从者技能
            servant_skills = scoring.auto_servant_skills(
                state, self.skill_policy, card_policy.native_strategy,
            )
            return BattleAction(
                target_enemy=None,
                picks=(),
                servant_skills=servant_skills,
                master_skills=(),
                order_change=None,
                rationale_tag="v2:main_battle_auto_skills"
            )

        # 敌人目标已按攻略确定。技能状态过滤由 Runtime 的统一安全门处理，
        # 保证 RuleDecider 与未来其他 Decider 使用同一套跳过策略。
        # 日志：输出 Chaldea 计划的本回合技能队列
        _log_plan_turn(turn_index, tp, logger=self.logger)

        return BattleAction(
            target_enemy=tp.target_enemy,
            picks=(),
            servant_skills=tp.servant_skills,
            master_skills=tp.master_skills,
            order_change=tp.order_change,
            skill_sequence=tp.skill_sequence,
            rationale_tag=f"v2:turn{turn_index}_skills"
        )


    def _decide_command_selection(self, state: BattleState, turn_index: int,
                                  tp: TurnPlan | None, card_policy: CardPolicy) -> BattleAction:
        if tp is not None and tp.card_sequence:
            picks = scoring.prefer_higher_crit(_resolve_planned_cards(tp, state, card_policy, logger=self.logger), state.cards)
            self.logger.info(f"[ChaldeaPlan] 选卡阶段 回合{turn_index}: 攻略出卡={tp.card_sequence} 实际={picks}")
            return BattleAction(target_enemy=None, picks=picks,
                                rationale_tag=f"v2:turn{turn_index}_cards" + (
                                    ":native_strategy" if card_policy.native_strategy.enabled else ""))

        # ---- 宝具卡选择 ----
        np_picks: List[CardPick] = []

        if tp is not None and tp.np_order:
            # 固定计划优先按配置点击宝具，不依赖 NP OCR 是否识别成功。
            for slot in tp.np_order:
                if not any(card.servant_slot == slot and card.available for card in state.np_cards):
                    continue
                if slot not in {pick.slot for pick in np_picks} and len(np_picks) < 3:
                    np_picks.append(CardPick(PrimitiveKind.SELECT_NP, slot))
            self.logger.info(f"[ChaldeaPlan] 选卡阶段 回合{turn_index}: 计划宝具顺序={tp.np_order} 实际np_picks={[p.slot for p in np_picks]}")
        elif tp is None and card_policy.np_first:
            # 无计划：有宝具就优先出
            np_picks = [CardPick(PrimitiveKind.SELECT_NP, c.servant_slot)
                        for c in state.np_cards if c.available][:3]

        # ---- 面卡补齐 ----
        need = 3 - len(np_picks)
        face_picks: List[CardPick] = []
        if scoring.uses_native_card_fill(card_policy):
            picks = _complete_native_cards(list(np_picks), state, card_policy, planned_turn=tp is not None, logger=self.logger)
        elif need > 0 and state.cards:
            slots = scoring.best_face_order(
                state.cards,
                min(need, len(state.cards)),
                card_policy,
            )
            face_picks = [CardPick(PrimitiveKind.SELECT_CARD, s) for s in slots]
            picks = tuple((np_picks + face_picks)[:3])
        else:
            picks = tuple(np_picks[:3])

        tag = f"v2:turn{turn_index}" if tp is not None else f"v2:{card_policy.goal.value}"
        if card_policy.native_strategy.enabled:
            tag += ":native_strategy"
        return BattleAction(
            target_enemy=None,
            picks=scoring.prefer_higher_crit(picks, state.cards),
            rationale_tag=tag
        )


def _resolve_planned_cards(tp: TurnPlan, state: BattleState, policy: CardPolicy, *, logger=_LOG) -> Tuple[CardPick, ...]:
    """将攻略的从者/卡色映射到此回合位置，保留宝具穿插在面卡间的顺序。"""
    picks: list[CardPick | None] = []
    used_faces: set[int] = set()
    used_np: set[int] = set()
    wildcards: dict[int, PlannedCard] = {}
    for index, request in enumerate(tp.card_sequence[:3]):
        if request.any_servant:
            wildcards[index] = request
            picks.append(None)
            continue
        pick = None
        if request.kind is PrimitiveKind.SELECT_NP:
            if request.servant_slot not in used_np and any(
                card.servant_slot == request.servant_slot and card.available
                for card in state.np_cards
            ):
                pick = CardPick(PrimitiveKind.SELECT_NP, request.servant_slot)
                used_np.add(request.servant_slot)
        else:
            card = next((card for card in state.cards
                         if card.ui_slot not in used_faces and card.can_attack
                         and card.owner_slot == request.servant_slot
                         and card.color is request.color), None)
            if card is not None:
                pick = CardPick(PrimitiveKind.SELECT_CARD, card.ui_slot)
                used_faces.add(card.ui_slot)
            elif request.actor is not None or any(
                c.can_attack and c.color is request.color and c.owner_slot is None
                and c.owner_reason in ("duplicate_owner_badge_unconfirmed",
                                       "duplicate_frontline_identity", "fusion_unconfirmed")
                for c in state.cards
            ):
                # 明确绑定的成员不能由通用补牌代选，尤其是同名队员仍有歧义时。
                logger.warning(f"[ChaldeaPlan] 无法确认指定的 {request.servant_slot} 号位"
                                f"普通卡 {request.color}，不执行本组出卡")
                return ()
        picks.append(pick)

    if wildcards:
        return _complete_wildcard_cards(picks, wildcards, state, policy)
    if scoring.uses_native_card_fill(policy):
        return _complete_native_cards(picks, state, policy, planned_turn=True, logger=logger)

    remaining = tuple(card for card in state.cards if card.ui_slot not in used_faces)
    need = min(3 - len(used_faces) - len(used_np), len(remaining))
    fallback = iter(CardPick(PrimitiveKind.SELECT_CARD, slot) for slot in (scoring.best_face_order(
        remaining, need, policy,
    ) if need else ()))
    picks = [pick if pick is not None else next(fallback, None) for pick in picks]
    picks.extend(fallback)
    return tuple(pick for pick in picks if pick is not None)[:3]


def _complete_wildcard_cards(
    fixed: list[CardPick | None], wildcards: dict[int, PlannedCard],
    state: BattleState, policy: CardPolicy,
) -> Tuple[CardPick, ...]:
    """Preserve explicitly bound cards, then match and rank the remaining positions."""
    template = fixed + [None] * (3 - len(fixed))
    reserved = set(fixed)
    faces = {CardPick(PrimitiveKind.SELECT_CARD, card.ui_slot): card for card in state.cards}
    automatic_faces = frozenset(pick.slot for pick in faces if pick not in reserved)
    fill_options = tuple(pick for pick in faces if pick not in reserved) + (None,)
    nps = tuple(pick for card in state.np_cards
                if card.available and is_slot(card.servant_slot, 1, 3)
                and (pick := CardPick(PrimitiveKind.SELECT_NP, card.servant_slot)) not in reserved)
    preferred = scoring.native_preferred_owners(state, policy)
    np_positions = {index for index, request in wildcards.items() if request.kind is PrimitiveKind.SELECT_NP}
    options = [(pick,) if pick is not None else (nps if index in np_positions else ()) + fill_options
               for index, pick in enumerate(template)]

    def score(candidate):
        matched = {}
        for index, request in wildcards.items():
            pick = candidate[index]
            if pick is not None and pick.kind is request.kind and (
                pick.kind is PrimitiveKind.SELECT_NP or faces[pick].can_attack and faces[pick].color is request.color
            ):
                matched[index] = pick
        picks = tuple(pick for pick in candidate if pick is not None)
        return (len(matched), tuple(index in matched for index in wildcards), len(picks),
                scoring.native_card_score(picks, state, policy, automatic_face_slots=automatic_faces,
                                   preferred_owners=preferred, planned_turn=True, wildcard_picks=tuple(matched.values())),
                tuple(pick is not None for pick in candidate))

    best = max((candidate for candidate in product(*options)
                if len(set(candidate) - {None}) == sum(pick is not None for pick in candidate)), key=score)
    return tuple(pick for pick in best if pick is not None)


def _complete_native_cards(
    fixed: list[CardPick | None], state: BattleState, policy: CardPolicy,
    *, planned_turn: bool, logger=_LOG,
) -> Tuple[CardPick, ...]:
    """保留明确出卡及其位置，只枚举剩余普通卡，最多 5P3=60 种。

    NP 是否释放由固定计划/np_first 决定。
    """
    template = fixed[:3] + [None] * max(0, 3 - len(fixed))
    reserved = {pick.slot for pick in template if pick and pick.kind is PrimitiveKind.SELECT_CARD}
    remaining = tuple(card for card in state.cards if card.ui_slot not in reserved)
    holes = [index for index, pick in enumerate(template) if pick is None]
    need = min(len(holes), len(remaining))

    def complete(faces: Tuple[CommandCard, ...]) -> Tuple[CardPick, ...]:
        picks = list(template)
        for index, card in zip(holes, faces):
            picks[index] = CardPick(PrimitiveKind.SELECT_CARD, card.ui_slot)
        return tuple(pick for pick in picks if pick is not None)

    preferred = scoring.native_preferred_owners(state, policy)
    native = policy.native_strategy
    if need and native.fill_priority == "servant" and not (native.preferred_servant_ids or native.preferred_slots):
        if preferred[1]:
            logger.info(f"[NativeCardStrategy] 自动主输出=当前前排{preferred[1][0]}（最靠前的已确认攻击宝具从者）")
        else:
            logger.warning("当前前排没有已确认的攻击宝具从者，无法自动指定主输出。本次按连携策略补牌；可在「主输出偏好」指定前排位置或从者。")
    automatic_faces = frozenset(card.ui_slot for card in remaining)

    def score(picks):
        return scoring.native_card_score(picks, state, policy, automatic_face_slots=automatic_faces,
                                  preferred_owners=preferred, planned_turn=planned_turn)

    best = max((complete(faces) for faces in permutations(remaining, need)), key=score)
    logger.info(f"[NativeCardStrategy] 优先级={native.fill_priority} 固定位置={template} 补齐={best} "
                 f"评分={score(best)}")
    return best


def _log_plan_turn(turn_index: int, tp: TurnPlan, *, logger=_LOG) -> None:
    """输出 Chaldea 计划的本回合技能队列日志。"""
    if not tp:
        return

    parts = []
    for sk in tp.servant_skills:
        target = f"->从者{sk.target_ally}" if sk.target_ally else ""
        parts.append(f"从者{sk.servant_slot}技能{sk.skill_index}{target}")
    for sk in tp.master_skills:
        target = f"->从者{sk.target_ally}" if sk.target_ally else ""
        parts.append(f"御主技能{sk.skill_index}{target}")
    if tp.np_order:
        parts.append(f"宝具顺序={'→'.join(str(s) for s in tp.np_order)}")
    if tp.order_change:
        parts.append(f"换人: {tp.order_change.starting_member_idx}↔{tp.order_change.sub_member_idx}")
    if tp.target_enemy is not None:
        parts.append(f"目标敌人={tp.target_enemy}")

    if parts:
        logger.info(f"[ChaldeaPlan] 回合{turn_index}: {' | '.join(parts)}")
    else:
        logger.info(f"[ChaldeaPlan] 回合{turn_index}: 无技能/宝具（平A）")
