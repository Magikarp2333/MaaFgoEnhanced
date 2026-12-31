"""Project a local Chaldea backup or toplogin file onto the farm BOX allowlist."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))

from battle_editor.farm.chaldea_box import project_chaldea
from battle_editor.farm.login import project_login
from battle_editor.catalog import build_initial_catalog
from battle_editor.farm.box import normalize_box, read_snapshot
from battle_editor.storage import BattleStorage, EditorError, encode_json, within


def project_snapshot(raw, region, catalog, levels, user_index=None):
    notices = []
    if "users" in raw:
        users = raw["users"]
        if user_index is None:
            if len(users) != 1:
                raise ValueError("多账号备份需指定 --user-index")
            user_index = 0
        if type(user_index) is not int or not 0 <= user_index < len(users):
            raise ValueError("账号序号无效")
        raw = users[user_index]
    elif user_index is not None:
        raise ValueError("单账号文件不能使用 --user-index")
    if "cache" in raw:
        projected = project_login(raw, catalog, notices)
    elif "craftEssences" in raw:
        projected = project_chaldea(raw, catalog, levels, notices)
    else:
        if "region" not in raw:
            raise ValueError("区服未知")
        projected = raw
    result = normalize_box(projected, region)
    return result, notices + result.pop("warnings")


def main(argv=None):
    parser = argparse.ArgumentParser(description="本地导入 Chaldea userdata.json、toplogin JSON 或手写 BOX。")
    parser.add_argument("source", type=Path)
    parser.add_argument("--project", default=ROOT, type=Path)
    parser.add_argument("--region", choices=("CN", "JP"), default="CN")
    parser.add_argument("--user-index", type=int, help="多账号备份中的数组序号，从 0 开始")
    parser.add_argument("--list", action="store_true", help="只列出备份中的账号序号、区服和记录数")
    parser.add_argument("--dry-run", action="store_true", help="只检查，不保存")
    parser.add_argument("--replace", action="store_true", help="明确覆盖已有 BOX")
    args = parser.parse_args(argv)
    try:
        source = read_snapshot(args.source)
        if args.list:
            for index, user in enumerate(source["users"]):
                region = user["region"].upper()
                if region not in ("CN", "JP", "TW", "NA", "KR"):
                    region = "?"
                print(index, region, len(user["servants"]))
            return
        root = args.project.resolve()
        levels = json.loads((ROOT / "agent/battle_editor/data/ai_team_planner.json").read_bytes())["servants"]
        box, warnings = project_snapshot(source, args.region, build_initial_catalog(ROOT), levels, args.user_index)
        print(args.region, "自有从者", len(box["servants"]), "礼装", len(box["equips"]), "御主礼装", len(box["mysticCodes"]))
        for warning in warnings:
            print(warning)
        if not args.dry_run:
            from battle_editor.box_accounts import require_capture_owner
            root = require_capture_owner(root, source)
            target = within(root / "config/Farm" / args.region / "box.json", root)
            if target == args.source.resolve():
                parser.error("源文件与输出路径相同。")
            target.parent.mkdir(parents=True, exist_ok=True)
            BattleStorage(root)._atomic(target, encode_json(box), create=not args.replace)
            print("已生成", target)
    except EditorError as exc:
        parser.error(exc.message)
    except (AttributeError, TypeError, ValueError, KeyError, IndexError, OSError):
        parser.error("无法导入，请检查快照格式、账号序号、区服及目录权限。多账号请先用 --list，再指定 --user-index。")


if __name__ == "__main__":
    main()
