"""Expose the same bounded, single-item refill mode on all MaaFwApp battle tasks."""
if __package__:
    from agent.modules.rewards.refill import add_refill_limits as _add_limits
else:
    from modules.rewards.refill import add_refill_limits as _add_limits


def add_refill_limits(data):
    _add_limits(data["option"], android=True)
