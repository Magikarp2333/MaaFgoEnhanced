"""Export a verified fixed Grand team into a portable Chaldea JSON project."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
from battle_editor.farm.mobile import export_grand
from battle_editor.storage import BattleStorage, atomic_write


def main():
    parser = argparse.ArgumentParser(description="导出 Android 固定冠位方案，包含本队核验资料，不含消费授权。")
    parser.add_argument("--root", type=Path, required=True, help="本机已绑定国服账号的实例目录")
    parser.add_argument("--name", required=True, help="config/Battle 下已保存的方案名")
    parser.add_argument("--output", type=Path, required=True, help="新建的 .json 文件，已有文件不覆盖")
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    if args.output.suffix.lower() != ".json" or args.output.exists() or args.output.is_symlink():
        parser.error("请指定尚不存在的 .json 文件")
    project = BattleStorage(root).read_battle(args.name)
    data = export_grand(root, project["name"], project["hash"])
    atomic_write(args.output, data, prefix=".grand-", create_only=True)
    print(f"已导出 {args.output}。含本队练度和账号校验标识，请仅传到自己的设备。")


if __name__ == "__main__":
    main()
