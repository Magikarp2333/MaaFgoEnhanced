"""November 2026 Trial runtime, enabled only by both explicit entry/source flags.

Enemy-class OCR observes ARCHER/ASSASSIN/RIDER/CASTER as bars 1/2/3/4. A turn
number is never treated as a bar number. This adapter retains normal skill and
formation execution, replacing only command-card decisions for this Trial.
It predicts neither HP/damage nor Scorch resistance. In particular, a manually
fixed phase-3 Britomart NP after an Alter Ego NP is safe only if the latter
actually Breaks the bar; card ordering alone cannot guarantee that damage.

Source example (top level of the imported editor/Chaldea JSON)::

  "maaTrialStrategy": {"enabled": true, "phase": 1,
    "remainingColorAttacks": 2, "requireCleanseBeforeFinish": true,
    "finalBarPreparationTurns": [5],
    "npMetadata": [{"servantId": "304800", "color": "B",
      "role": "lancer_finisher", "damaging": true}]}

``phase`` and ``remainingColorAttacks`` are explicit recovery seeds, not an
instruction to override OCR. A resumed task must match its first observed bar.
They do not seek a skill-plan turn: when resuming, supply only the remaining
``actions`` (the normal plan still starts at index zero), or omit the turn plan.
``finalBarPreparationTurns`` is an optional list of one-based *plan* turns. On
the observed fourth bar only, its default ``strict`` mode submits exactly three explicitly
fixed, reliably identified cards without the normal finisher/cleanse rule. No
automatic fill or Alter Ego attack NP is permitted. This can express a planned
Melusine AoE/count-and-charge turn, or three explicit ordinary charge cards.
It does not predict whether a non-AE preparation attack might kill the boss.
After trimming actions for recovery, these plan-turn numbers start at one again.
Optional ``phasePlanTurns`` maps the four observed bars to ordered one-based
plan rows, for example ``[[1], [2, 3], [4], [5, 6]]``. Each row's skills run once;
extra colour/NP collection turns do not consume later rows. A real class change
selects the new bar's rows and logs any skipped old rows. Collection waits commit
only after the normal three-input/animation contract and stop at the configured
``maxWaitTurnsPerStep`` (default three, range zero to ten).
With that mapping, explicit ``finalBarPreparationMode="charge_cleanser"`` allows
one listed non-final fourth-bar row to retain its fixed non-AE attacking NP and
fill two faces, preferring the cleanser's Arts. The following final row can wait
using three reliably identified non-AE ordinary cards, never an attack NP. This
does not predict ordinary-card lethal damage or that Scorch is absent. The
normal final row still requires the visible cleanse NP before all attacks.
Optional stage-only ``chargePriorityServantIds`` prefers those servants' Arts
after colour/NP constraints and before finisher face-card preferences. A visible
ready NP cancels that owner's charge priority unless it is selected this turn.
``useCleanseNpWhileWaiting`` defaults false; when explicitly enabled, a reliably
identified pure support cleanse NP may lead a waiting turn without sacrificing
the available colour goal. It is never counted as an Arts attack. A blocked
fixed NP instead prioritises its verified/actor-bound owner's Arts for charging;
unavailability alone does not distinguish low charge from a seal.
Stage-only ``avoidMightyChains`` defaults false and excludes every complete
B/A/Q combination, including NP colours, from normal/wait/preparation paths;
the last input gate repeats the check. In stage mode, an ordinary proposal
with an explicit auto hole may hold its attacking NP and wait with safe cards
when only Mighty completions exist. Fixed triples and the last input gate still
stop; the waiting budget and final-bar exclusion of AE faces do not change.
``selfCleanseFinishers=["1001600"]``
requires that flag plus ``requireCleanseBeforeFinish`` and verified Buster AE
metadata. Only Tiamat's reliably visible first NP may then replace external
cleansing (JP NP self-subState before Buster-up/damage). This avoids Grand AE
board 15's Mighty-triggered self-cleanse failure; other AEs cannot opt in by
changing role labels.
``repeatReadySkillServantIds`` defaults empty. On later main frames of the
same mapped row only, reliable listed identities may use truly ready skills
on themselves. Repeated rows disable the usual plan availability patch; first
visits to a new row retain ordinary planned execution. This does not infer HP,
NP percentages or skill benefit/cost, and U-Olga Marie skill 3 is never repeated.
Stage-only ``finisherFacePhases`` defaults empty. On listed bars, a submitted
group containing the permitted main finisher NP can use ordinary cards only
from verified legal breaker classes (Lancer; Caster/AE; Assassin/AE; Rider/AE).
The runtime supplies IDs from real local class data, not editable NP roles.
An illegal fixed face stops; insufficient legal automatic faces holds the
attacking NP for bounded collection/protection. Collection without a main NP
retains ordinary charging choices and makes no prediction of lethal damage.
Plans with queued special skill-menu choices are rejected in stage mode: their
global choice queues cannot be reordered or silently skipped with phase rows.
An ordinary card fixes its current frontline slot and colour; a supplied actor
binding additionally fixes the servant identity. No missing actor is invented.
NP metadata overrides verified defaults by servant ID; unknown NPs (including
form-dependent Melusine) are never assigned a colour from their screen slot.
Only three fully executed selections followed by a successful return from the
parent animation wait commit projected colour counts. This is not proof that
an in-game mission has completed; that still requires the activity mission UI.
"""
from __future__ import annotations

from dataclasses import dataclass

import mfaalog

from ..core.decider import RuleDecider
from ..core.enums import CardColor, PrimitiveKind, Scene
from ..core.models import BattleAction, BattleState, CardPick, ServantSkillAction
from ..data.servant_identity import _servant_lookup, servant_name
from ..perception import perception
from ..strategies.hellish_trial import (
    DEFAULT_NP_INFO, SELF_CLEANSE_FINISHER_COLORS, NpInfo, NpRole, TrialProgress,
    confirm_submission, propose_cards,
)
from .runtime import AutoBattleRuntime, BattleResult


if __package__ and __package__.endswith(".battle.runtime"):
    from ...modules.battle import trial
else:
    from modules.battle import trial


TRIAL_PROFILE = trial.TRIAL_PROFILE
PHASE_NODE = trial.PHASE_NODE
CLASS_PHASES = trial.CLASS_PHASES
FINISHER_FACE_CLASSES = trial.FINISHER_FACE_CLASSES
TrialStrategyError = trial.TrialStrategyError
TrialStrategyConfig = trial.TrialStrategyConfig
trial_config_from_source = trial.trial_config_from_source
_SUGGESTION_ERRORS = trial._SUGGESTION_ERRORS


class HellishTrialDecider(trial.HellishTrialDecider):
    """Bind the native logger and the installed servant catalog."""
    def __init__(self, inner: RuleDecider, config: TrialStrategyConfig):
        super().__init__(inner, config, servant_lookup=_servant_lookup, logger=mfaalog)


@dataclass(frozen=True)
class _Submission:
    state: BattleState
    picks: tuple[CardPick, ...]
    phase: int
    submission_id: str


class HellishTrialRuntime(AutoBattleRuntime):
    """Observe phase on cached frames, confirm old-bar progress after settlement."""

    _reads_cooldowns_after_observation = True

    def __init__(self, context, controller, decider: HellishTrialDecider, *args, **kwargs):
        if not isinstance(decider, HellishTrialDecider):
            raise TypeError("HellishTrialRuntime requires an explicitly configured Trial decider")
        super().__init__(context, controller, decider, *args, **kwargs)
        self._trial_pending: _Submission | None = None
        self._trial_deferred_phase: int | None = None
        self._trial_selection_state: BattleState | None = None
        self._trial_confirmed_turns = 0
        self._trial_seen_cleanser_slots: dict[str, int] = {}

    def run(self) -> BattleResult:
        try:
            return super().run()
        except TrialStrategyError as exc:
            mfaalog.error(f"[试炼策略] {exc}")
            return BattleResult.fail(exc.code, self._trial_confirmed_turns)

    def _plan_turn_after_observation(self, plan_turn, state):
        if state.scene not in (Scene.MAIN_BATTLE, Scene.COMMAND_SELECTION):
            return plan_turn
        return self.decider.plan_turn_for_phase(plan_turn)

    def _should_read_skill_cooldowns(self):
        # The phase is mapped after observing the current frame. Until then the
        # previous row cannot prove that this is a fresh fixed-plan execution.
        # Defer stage cooldowns until that mapping; waiting rows read the same
        # frame below, while fresh fixed rows need no cooldown recognition.
        return not self.decider.phase_plan_enabled and super()._should_read_skill_cooldowns()

    def _plan_turn_after_settlement(self, plan_turn):
        if self.decider.phase_plan_enabled:
            return self.decider.plan_turn_for_phase(plan_turn)
        return super()._plan_turn_after_settlement(plan_turn)

    def _read_phase(self) -> int:
        image = self.controller.cached_image
        if image is None:
            raise TrialStrategyError("trial_phase_image_missing", "当前战斗截图不可用，无法确认敌人职阶。请保持主战斗或选卡页面并重试。")
        detail = self.ctx.run_recognition(PHASE_NODE, image)
        hits = []
        if detail and detail.hit:
            results = getattr(detail, "filtered_results", None) or [getattr(detail, "best_result", None)]
            for result in results:
                text = str(getattr(result, "text", "")).strip().upper()
                score = getattr(result, "score", 0)
                if text in CLASS_PHASES and isinstance(score, (int, float)) and score >= .85:
                    hits.append(CLASS_PHASES[text])
        if len(set(hits)) != 1:
            raise TrialStrategyError("trial_phase_unknown", "无法可靠识别当前敌人职阶，不能确认血条进度，已停止。请保持主战斗或选卡界面，确认敌人职阶无遮挡后重试。")
        return hits[0]

    def _observe(self, *, settle_main=False, enemy_slots=None, verify_frontline=False, settled_cards=False):
        state = super()._observe(settle_main=settle_main, enemy_slots=enemy_slots,
                                 verify_frontline=verify_frontline, settled_cards=settled_cards)
        self._check_cleanser_survival(state)
        if state.scene in (Scene.MAIN_BATTLE, Scene.COMMAND_SELECTION):
            phase = self._read_phase()
            if self._trial_pending is None:
                self.decider.observe_phase(phase)
            else:
                old = self._trial_pending.phase
                if phase not in (old, old + 1) or self._trial_deferred_phase == old + 1 and phase == old:
                    raise TrialStrategyError("trial_phase_discontinuity", "出卡后的敌人职阶变化不连续，无法确认血条进度，已停止。请核对实际血条，在方案 maaTrialStrategy 中修正恢复起点后重新导入。")
                self._trial_deferred_phase = phase
            if self.decider.phase_plan_enabled and self._trial_pending is None:
                mapped = self.decider.plan_turn_for_phase(self._turn_index)
                self._turn_index = mapped
            if self.decider.phase_plan_enabled and state.scene is Scene.MAIN_BATTLE:
                fixed_row = (self._trial_pending is None and self._has_active_plan()
                             and self._turn_index not in self.decider._started_skill_turns
                             and not getattr(self, "_opening_hand_pending", False))
                if not fixed_row:
                    # The parent only populated plan availability. Refresh it
                    # from that exact frame for opening/stage waits and pending
                    # submissions; never take another screenshot or reuse CD.
                    state = perception.read_skill_cooldowns(self.ctx, self._observation_image, state)
        if state.scene is Scene.COMMAND_SELECTION:
            self._trial_selection_state = state
        return state

    def _check_cleanser_survival(self, state):
        """Stop on positive replacement evidence, not absence from one hand."""
        if (not self.decider.phase_plan_enabled or not self.decider.config.require_cleanse_before_finish
                or state.scene is not Scene.MAIN_BATTLE or not state.scene_confidence.passes(.95)):
            return
        if any(sid in self.roster_servant_ids for sid in self.decider.config.self_cleanse_finishers):
            return  # The explicitly verified self-cleansing finisher replaces external cleansing.
        cleanse_ids = {info.servant_id for info in self.decider.config.np_info
                       if info.role is NpRole.CLEANSE}
        visible = {servant.slot: servant for servant in state.servants
                   if servant.confidence.passes(max(.80, self.profile.min_skill_confidence))
                   and servant.servant_id and _servant_lookup().get(servant.servant_id)}
        for slot, servant in visible.items():
            if servant.servant_id in cleanse_ids:
                self._trial_seen_cleanser_slots[servant.servant_id] = slot
        for sid, previous_slot in self._trial_seen_cleanser_slots.items():
            if sid in self.roster_servant_ids:
                continue  # An explicit order change may keep the cleanser in reserve.
            replacement = visible.get(previous_slot)
            if replacement is not None and replacement.servant_id != sid:
                raise TrialStrategyError("trial_required_cleanser_replaced", f"负责解弱化的{servant_name(sid)}原位置已确认换成其他从者，当前队伍也没有这位从者，无法按本方案完成无焦热收尾，已在后续技能前停止。请撤退重试并提前安排保护技能；如要换解弱化方案，请在编辑器重新编排后再导入。")

    def _execute_selection(self, action) -> bool:
        picks = tuple(action.picks)
        blocked = {card.ui_slot for card in self._selection_cards if not card.can_attack}
        normalized = tuple(self._normalize_picks_for_execution(picks, blocked_face_slots=blocked))
        if len(picks) != 3 or normalized != picks or self._trial_selection_state is None:
            raise TrialStrategyError("trial_selection_not_exact", "本回合没有形成三张有效且顺序明确的卡，无法安全提交。请检查该回合“宝具与色卡”及卡牌封印状态后重试。")
        self.decider.validate_chain(self._trial_selection_state, picks)
        pending = _Submission(self._trial_selection_state, picks, self.decider.progress.phase,
                              f"hellish-turn-{self._trial_confirmed_turns + 1}")
        if not super()._execute_selection(action):
            return False
        self._trial_pending = pending
        self._trial_deferred_phase = None
        return True

    def _opening_wait_action(self, state, target_id, target_slot):
        # Opening waits freeze the skill-plan turn, but still accumulate the
        # actually submitted colour attacks on the observed Trial bar.
        result = propose_cards(state, self.decider.progress, allow_attack_np=False,
                               np_info=self.decider.config.np_info,
                               avoid_mighty_chains=(self.decider.config.avoid_mighty_chains
                                                   if self.decider.phase_plan_enabled else False))
        if result.waiting:
            raise TrialStrategyError(f"trial_{result.reason}", _SUGGESTION_ERRORS[result.reason])
        self.decider._selection_mode = "opening_wait"
        return BattleAction(self.decider.inner._pick_enemy_target(state, self._turn_index),
                            result.picks, rationale_tag="hellish_202611:opening_wait_without_np")

    def _wait_turn_settled(self) -> bool:
        settled = super()._wait_turn_settled()
        pending, observed = self._trial_pending, self._trial_deferred_phase
        self._trial_pending, self._trial_deferred_phase = None, None
        if settled and pending is not None:
            self.decider.confirm(pending.state, pending.picks, pending.phase, pending.submission_id)
            self._trial_confirmed_turns += 1
            if observed is not None:
                self.decider.observe_phase(observed)
        return settled
