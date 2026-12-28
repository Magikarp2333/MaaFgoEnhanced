"""Optional capabilities for deciders. Plain decide() implementations require full observation."""
from dataclasses import dataclass


@dataclass(frozen=True)
class DecisionFeatures:
    # Requires plan and decide_turn() for extra turns.
    turn_plan: bool = False
    # Opt in only if skill_policy describes every cooldown the strategy needs.
    automatic_observation: bool = False


_DEFAULT = DecisionFeatures()
_PLANNED = DecisionFeatures(turn_plan=True)


def features_for(decider) -> DecisionFeatures:
    cls = type(decider)
    features = getattr(cls, "decision_features", None)
    if not isinstance(features, DecisionFeatures):
        return _DEFAULT
    # A derived strategy may read more than its parent's skill policy. It must
    # declare this optimization itself, even when it inherits plan handling.
    if features.automatic_observation and "decision_features" not in vars(cls):
        return _PLANNED if features.turn_plan else _DEFAULT
    return features


@dataclass(frozen=True)
class BattleResult:
    ok: bool
    reason: str = ""
    turns: int = 0

    @staticmethod
    def success(turns: int) -> "BattleResult":
        return BattleResult(True, "victory", turns)

    @staticmethod
    def fail(reason: str, turns: int = 0) -> "BattleResult":
        return BattleResult(False, reason, turns)
