"""Native logging adapter for the controller-independent battle strategy."""
import mfaalog

if __package__ and __package__.endswith(".battle.core"):
    from ...modules.battle import Decider, decision, scoring
else:
    from modules.battle import Decider, decision, scoring


class RuleDecider(decision.RuleDecider):
    logger = mfaalog
    decision_features = decision.RuleDecider.decision_features


# Existing scripts and regression probes use the original helper names.
_uses_native_card_fill = scoring.uses_native_card_fill
_prefer_higher_crit = scoring.prefer_higher_crit
_native_preferred_owners = scoring.native_preferred_owners
_native_card_score = scoring.native_card_score
_auto_servant_skills = scoring.auto_servant_skills
_face_order_score = scoring.face_order_score
_best_face_order = scoring.best_face_order
_complete_wildcard_cards = decision._complete_wildcard_cards
_complete_native_cards = decision._complete_native_cards
_resolve_planned_cards = decision._resolve_planned_cards
_log_plan_turn = decision._log_plan_turn
