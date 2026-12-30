"""Chaldea → BBchannel 命令行入口，保留旧脚本的转换和校验导入名。"""

from pathlib import Path
import sys

# 直接运行脚本时没有经过 Agent 启动器，需提供 mfaalog 所在的目录。
_agent_dir = Path(__file__).resolve().parent
for directory in (_agent_dir, _agent_dir / "custom"):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))

if __package__:
    from .chaldea import fetch_and_convert, validate_bbc_config
else:
    from chaldea import fetch_and_convert, validate_bbc_config


if __name__ == "__main__":
    import json
    import logging
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    parser = argparse.ArgumentParser(
        description="Chaldea → BBchannel 队伍配置转换器",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python chaldea_converter.py --source 94061640
  python chaldea_converter.py --source 17300
  python chaldea_converter.py --source "https://chaldea.center/team?id=17300"
  python chaldea_converter.py --source "data=GH4sI..." --outd ./settings
        """
    )
    parser.add_argument("--source", type=str, required=True, help="关卡ID/队伍ID/URL/压缩数据")
    parser.add_argument("--outd", type=str, default=".", help="输出目录")
    parser.add_argument("--validate", action="store_true", help="转换后验证配置")
    args = parser.parse_args()

    result = fetch_and_convert(args.source, args.outd)

    if result:
        print(f"\n✓ 转换成功: {result}")

        if args.validate:
            filepath = Path(args.outd) / result
            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    config = json.load(f)
                errors = validate_bbc_config(config)
                if errors:
                    print("\n⚠ 配置验证警告:")
                    for err in errors:
                        print(f"  - {err}")
                else:
                    print("\n✓ 配置验证通过")
            except Exception as e:
                print(f"\n✗ 验证失败: {e}")
    else:
        print("\n✗ 转换失败")
        sys.exit(1)
