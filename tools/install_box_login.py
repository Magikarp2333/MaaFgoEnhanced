"""Install an unchanged Windows exporter. No source download or secondary Python environment."""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
from battle_editor import login_provider as provider


def install(root, client):
    provider.verify_client(client)
    folder = provider.runtime(root)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / provider.CLIENT
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=folder) as staging:
            copy = Path(staging) / provider.CLIENT
            shutil.copyfile(client, copy)
            provider.verify_client(copy)
            copy.rename(target)
    provider.verify_client(target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", type=Path, required=True, help="作者发布的 Windows 版 EXE")
    parser.add_argument("--project", type=Path, default=ROOT, help="MaaFgo 安装目录")
    args = parser.parse_args()
    print(f"FGO Stat Exporter {provider.VERSION} ready: {install(args.project, args.client)}")
