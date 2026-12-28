"""Editor compatibility and ownership validation for imported login documents."""
from .storage import EditorError

if __package__ and __package__.endswith(".battle_editor"):
    from ..core.accounts import PERSONAL_FILES, POINTER, bind, current, data_root, identity, inventory_lock, normalize_code
else:
    from core.accounts import PERSONAL_FILES, POINTER, bind, current, data_root, identity, inventory_lock, normalize_code


def require_capture_owner(root, raw):
    """A bound project must not accept an unrelated or anonymous login export."""
    home, info = current(root)
    if not info:
        return home
    from .capture_inventory import _load_capture_json
    try:
        doc = _load_capture_json(raw) if isinstance(raw, bytes) else raw
        code = doc["cache"]["replaced"]["userGame"][0]["friendCode"]
        if identity(code) == home.name:
            return home
    except (KeyError, IndexError, ValueError, TypeError, EditorError):
        pass
    raise EditorError("box_owner_mismatch", "登录资料与当前好友 ID 不匹配或无法核实，未导入。", 409)
