"""Compatibility exports for modules.workshop.plan."""
if __package__ and __package__.endswith(".battle_editor.ai_team"):
    from ...modules.workshop.plan import (
        EMPTY_PLAN, MAX_IMPORTED_TURNS, _optional_id, plan_summary
    )
else:
    from modules.workshop.plan import (
        EMPTY_PLAN, MAX_IMPORTED_TURNS, _optional_id, plan_summary
    )
