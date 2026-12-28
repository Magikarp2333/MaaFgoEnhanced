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
_native_card_score = scoring.native_card_score
_best_face_order = scoring.best_face_order
