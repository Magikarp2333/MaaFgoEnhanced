"""Compatibility for callers that compile native events through battle.core."""
if __package__ and __package__.endswith(".battle.core"):
    from ...modules.events.plan import EventPlan, MODES
else:
    from modules.events.plan import EventPlan, MODES

__all__ = ("EventPlan", "MODES")
