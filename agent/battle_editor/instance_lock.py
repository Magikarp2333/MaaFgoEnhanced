"""Desktop installation binding and compatibility exports for native leases."""
from pathlib import Path

if __package__ and __package__.endswith(".battle_editor"):
    from ..core.leases import LeaseError, acquire, desktop_markers, device_key, occupancy
else:
    from core.leases import LeaseError, acquire, desktop_markers, device_key, occupancy

__all__ = ("LeaseError", "acquire", "desktop_markers", "device_key", "occupancy", "standalone_binding")


def standalone_binding(root, fallback):
    """Use the same device lease as the scheduler for a registered installation."""
    installation = Path(root).resolve()
    manifest = installation.parent / "enhanced-instances.json"
    try:
        manifest.stat()
    except FileNotFoundError:
        # Legacy standalone installations still have an exclusive project lease.
        return fallback, None
    except OSError as exc:
        raise LeaseError("lock_unavailable", "device", "无法读取实例清单") from exc
    from .instances import load_instances
    profiles, _ = load_instances(manifest)
    match = next((v for v in profiles.values() if v.root == installation), None)
    if match is None or not match.device and match.window is None:
        raise LeaseError("lock_unavailable", "device", "无法核对此安装的设备绑定")
    return match.device, match.window
