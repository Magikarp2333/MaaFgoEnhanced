"""Platform wait budgets shared by battle, inventory and formation actions."""
if __package__ and __package__.endswith(".custom"):
    from ..core.device import is_android, platform_timeout
else:
    from core.device import is_android, platform_timeout

__all__ = ("is_android", "platform_timeout")
