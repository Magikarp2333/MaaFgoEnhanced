"""One-shot system chooser. Only the selected path is returned to Flutter."""
import json
import sys

FILTERS = {"capture": "*.json;*.txt;*.gz;*.gzip", "image": "*.png;*.jpg;*.jpeg;*.webp", "png": "*.png", "json": "*.json", "zip": "*.zip"}


def choose(kind, save=None):
    pattern = FILTERS[kind]
    if sys.platform != "win32":
        import tkinter as tk
        from tkinter import filedialog

        window = tk.Tk()
        window.withdraw()
        options = {"filetypes": [(kind, pattern.replace(";", " "))]}
        if save:
            return filedialog.asksaveasfilename(**options, initialfile=save, defaultextension="." + kind) or None
        return filedialog.askopenfilename(**options) or None

    from ctypes import Structure, byref, create_unicode_buffer, sizeof, windll, c_void_p, cast
    from ctypes.wintypes import DWORD, WORD, LPWSTR, LPCWSTR
    class Dialog(Structure):
        _fields_ = [
            ("size", DWORD), ("owner", c_void_p), ("instance", c_void_p), ("filters", LPCWSTR),
            ("custom", LPWSTR), ("customSize", DWORD), ("index", DWORD), ("file", LPWSTR),
            ("capacity", DWORD), ("fileTitle", LPWSTR), ("titleSize", DWORD), ("initial", LPCWSTR),
            ("caption", LPCWSTR), ("flags", DWORD), ("offset", WORD), ("extension", WORD),
            ("ext", LPCWSTR), ("data", c_void_p), ("hook", c_void_p), ("template", LPCWSTR),
            ("reserved", c_void_p), ("reservedDword", DWORD), ("extra", DWORD),
        ]

    buffer = create_unicode_buffer(save or "", 32768)
    opts = Dialog(size=sizeof(Dialog), filters=f"{kind.upper()} ({pattern})\0{pattern}\0\0", index=1,
                  file=cast(buffer, LPWSTR),
                  capacity=len(buffer), flags=0x80000 | 0x808 | (2 if save else 0x1000), ext=kind if save else None)
    dialog = windll.comdlg32
    if (dialog.GetSaveFileNameW if save else dialog.GetOpenFileNameW)(byref(opts)):
        return buffer.value
    if dialog.CommDlgExtendedError():
        raise OSError("File dialog unavailable")


if __name__ == "__main__":
    print(json.dumps(choose(*sys.argv[1:])))
