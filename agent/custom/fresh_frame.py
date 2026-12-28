"""Compatibility exports for controller capture jobs."""
if __package__ and __package__.endswith(".custom"):
    from ..core.device import CaptureFailed, EmptyFrame, capture
else:
    from core.device import CaptureFailed, EmptyFrame, capture

__all__ = ("CaptureFailed", "EmptyFrame", "capture")
