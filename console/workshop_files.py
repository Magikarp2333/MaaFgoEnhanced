"""Native file/clipboard adapters kept outside the Flutter widget tree."""
import base64
import io
from pathlib import Path
import sys

from battle_editor.ai_team.settings import THINKING_LEVELS
from battle_editor.storage import decode_json, within

PREFERENCES = Path("flutter-preferences.json")
OPTIONS = {
    "dark": (False, True), "autoDraft": (False, True), "cardRegion": ("CN", "JP"),
    "eventRegion": ("CN", "JP"), "thinking": THINKING_LEVELS,
}


def preferences(storage, values=None):
    if values is None:
        file = within(storage.editor_dir / PREFERENCES, storage.root)
        if not file.is_file() or file.stat().st_size > 8192:
            return {}
        values = decode_json(file.read_bytes())
        if not isinstance(values, dict):
            return {}
        return _options(values)
    prefs = _options(values)
    storage.write_editor_json(PREFERENCES, prefs)
    return prefs


def _options(values):
    clean = {k: v for k, v in values.items() if k in OPTIONS and type(v) is type(OPTIONS[k][0]) and v in OPTIONS[k]}
    if type(values.get("limit")) is int and 1 <= values["limit"] <= 300:
        clean["limit"] = values["limit"]
    return clean


def paste_image(limit):
    from PIL import Image, ImageGrab
    image = ImageGrab.grabclipboard()
    if isinstance(image, list) and len(image) == 1:
        file = Path(image[0])
        if file.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") and file.stat().st_size <= limit:
            return {"bytes": base64.b64encode(file.read_bytes()).decode()}
    if not isinstance(image, Image.Image) or image.width * image.height > 20_000_000:
        raise ValueError("请先复制一张不超过 2000 万像素的静态图片")
    out = io.BytesIO()
    image.save(out, format="PNG")
    if out.tell() > limit:
        raise ValueError("剪贴板图片过大")
    return {"bytes": base64.b64encode(out.getvalue()).decode()}


def copy_image(png):
    """CF_DIB, only following an explicit copy of a rendered share page."""
    if sys.platform != "win32":
        raise ValueError("当前系统请使用保存 PNG")
    import ctypes as ct
    from PIL import Image
    from ctypes.wintypes import HANDLE, HWND, UINT
    out = io.BytesIO()
    with Image.open(io.BytesIO(png)) as image:
        if image.format != "PNG" or image.width != 1200 or image.width * image.height > 20_000_000:
            raise ValueError("无法复制此图片")
        image.convert("RGB").save(out, format="BMP")
    dib = out.getvalue()[14:]
    kernel, user = ct.windll.kernel32, ct.windll.user32
    kernel.GlobalAlloc.argtypes = [UINT, ct.c_size_t]
    kernel.GlobalAlloc.restype = HANDLE
    kernel.GlobalLock.argtypes = [HANDLE]
    kernel.GlobalLock.restype = ct.c_void_p
    kernel.GlobalUnlock.argtypes = [HANDLE]
    kernel.GlobalFree.argtypes = [HANDLE]
    user.OpenClipboard.argtypes = [HWND]
    user.CreateWindowExW.restype = HWND
    user.DestroyWindow.argtypes = [HWND]
    user.SetClipboardData.argtypes = [UINT, HANDLE]
    user.SetClipboardData.restype = HANDLE
    handle = kernel.GlobalAlloc(2, len(dib))
    owner = None
    try:
        if not handle:
            raise MemoryError
        address = kernel.GlobalLock(handle)
        if not address:
            raise OSError
        try:
            ct.memmove(address, dib, len(dib))
        finally:
            kernel.GlobalUnlock(handle)
        # Windows requires a non-null owner for EmptyClipboard + SetClipboardData.
        owner = user.CreateWindowExW(0, "STATIC", "", 0, 0, 0, 0, 0, None, None, None, None)
        if not owner or not user.OpenClipboard(owner):
            raise ValueError("剪贴板正忙，请重试")
        try:
            if not user.EmptyClipboard() or not user.SetClipboardData(8, handle):
                raise ValueError("复制失败，请保存 PNG")
            handle = None  # Ownership transferred to the OS.
        finally:
            user.CloseClipboard()
    finally:
        if handle:
            kernel.GlobalFree(handle)
        if owner:
            user.DestroyWindow(owner)
    return {"copied": True}
