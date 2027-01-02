"""Minimal read-only desktop dependencies of verified Android Grand jobs."""
from pathlib import Path
import shutil


# An explicit list keeps the desktop server, editors, credentials, user projects
# and generated data out of the APK. No Python code is accepted from a plan.
_EDITOR = (
    "__init__", "adb_identity", "ai_team/training", "ai_team/planner_data", "ai_team/knowledge/compiler",
    "bond_forecast", "bond_optimizer",
    "box_accounts", "box_scan", "box_views", "capture_inventory", "catalog", "common_teams",
    "data_import", "equip_filters", "farm/__init__", "farm/android_grand", "farm/box", "farm/bridge", "farm/grand",
    "farm/android_auto", "farm/laplace", "farm/login", "farm/mobile", "farm/planner", "farm/routes", "instance_lock",
    "inventory_storage", "local_runner", "native_jobs", "run_history", "special_choices",
    "stat_fields", "stat_import", "storage", "tactics_settings", "validation", "weekly_progress",
)
_OPTIONS = ("Chaldea导入手动输入", "原生自动战斗助战方式", "选择冠位职介", "chapter", "迦勒底之门-副本类型")
_FILES = (
    *(f"agent/battle_editor/{name}.py" for name in _EDITOR),
    *(f"agent/battle_editor/data/{name}.json" for name in (
        "catalog", "grand_quests", "equip_filters", "ai_team_planner",
    )),
    *(f"options/{name}.json" for name in _OPTIONS),
)
_RUNTIME = (
    "agent/core/android_session.py", "agent/modules/rewards/android_refills.py",
    "agent/modules/farm/storm_pods.py", "agent/modules/farm/storm_stock.py", "agent/modules/farm/support_recovery.py",
    "agent/modules/farm/lottery.py", "agent/modules/farm/quest_bond_cn.json",
    *(f"agent/custom/{name}.py" for name in (
        "android_grand_action", "auto_battle_repeat_action", "storm_exchange", "storm_navigation",
        "storm_shop", "farm_route_action", "farm_relogin",
    )),
)


def prepare_grand_runtime(root: Path, output: Path):
    """Add the fixed-party runtime after copy_agent has filtered desktop code."""
    for relative in _RUNTIME:
        if not (output / relative).is_file():
            raise ValueError(f"缺少安卓版冠位运行文件 {relative}")
    chapters = sorted(p.relative_to(root / "assets").as_posix()
                      for p in (root / "assets/options/quests").glob("*.json"))
    for relative in (*_FILES, *chapters):
        source = (root / "assets" if relative.startswith("options/") else root) / relative
        if not source.is_file() or source.is_symlink() or source.stat().st_size == 0:
            raise ValueError(f"缺少安卓版冠位核验文件 {relative}")
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
