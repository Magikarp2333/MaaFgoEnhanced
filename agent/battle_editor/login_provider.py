"""External Windows exporter. No access to its application parameters or session."""
from hashlib import file_digest
from pathlib import Path

VERSION = "0.4.20"
CLIENT_SHA256 = "3759bdaaad65c781bb9b52eeafd2990ecff072765810c202b04eb2e363ac7a13"
CLIENT = "FGOStatDesktop.exe"


def runtime(root):
    from .box_accounts import current
    from .storage import EditorError

    root = Path(root).resolve()
    home, account = current(root)
    local = root / "config/BoxExporter" / VERSION
    shared = account and home.parent == root.parent / "BoxAccounts/CN"
    folder = root.parent / "BoxExporter" / VERSION if shared and not (local / CLIENT).exists() else local
    if folder.resolve() != folder or (folder / CLIENT).resolve() != folder / CLIENT:
        raise EditorError("exporter_path", "外置抓包工具路径异常，请重新安装。", 409)
    return folder


def verify_client(path):
    with Path(path).open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != CLIENT_SHA256:
            raise ValueError("客户端与已核对的 Windows 发行版不一致，请检查版本与文件摘要。")
