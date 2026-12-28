"""编队核心。图鉴、截图、操作与日志由调用方提供。"""
from .identity import FormationCalibration, merge_formation_frames, verified_slots
from .planner import (
    FormationPlanError, LocalCoverage, SupportDecision, build_expected, can_move_from, extract_equip,
    first_mismatch, local_coverage, matches, next_swap, support_relocation, support_target, validate_manual,
)

__all__ = (
    "FormationCalibration", "FormationPlanError", "LocalCoverage", "SupportDecision", "build_expected",
    "can_move_from", "extract_equip", "first_mismatch", "local_coverage", "matches", "merge_formation_frames",
    "next_swap", "support_relocation", "support_target", "validate_manual", "verified_slots",
)
