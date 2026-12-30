"""原生和离线调用的兼容入口。只在确实需要候选时读取当前账号的库存。"""
from __future__ import annotations

import json

if __package__ and __package__.endswith(".custom"):
    from ..core.accounts import data_root
    from ..core.paths import instance_root
    from ..inventory_lock import inventory_lock
    from ..modules.bond import planner
    from .platform_waits import is_android
else:
    from core.accounts import data_root
    from core.paths import instance_root
    from inventory_lock import inventory_lock
    from modules.bond import planner
    from platform_waits import is_android


_PROJECT = instance_root()
_INVENTORY = _PROJECT / "config/Inventory/player_servants.json"

# 保留主线、单次换人和已有调用方使用的接口。
_canonical = planner.canonical_id
_servant_cost = planner.servant_cost
_select = planner._select
rotation_enabled = planner.rotation_enabled
validate_rotation = planner.validate_rotation
check_cost_change = planner.check_cost_change
matches_rotation = planner.matches_rotation
rotation_order = planner.rotation_order
rotation_slots = planner.rotation_slots
rotation_targets = planner.rotation_targets


def _inventory_path():
    project = _PROJECT
    if is_android():
        # Android 不包含桌面账号管理。发现桌面绑定时不能改读默认库存。
        binding = project / "config/BoxAccounts"
        if (binding / "active-cn.json").exists() or (binding / "initialized-cn").exists():
            raise ValueError("安卓端无法核验桌面账号绑定，已停止读取库存。")
        return _INVENTORY
    profile = data_root(project)
    return _INVENTORY if profile == project else profile / "config/Inventory/player_servants.json"


def _inventory(settings, region):
    path = _inventory_path()
    if not path.is_file():
        return None, set()
    try:
        with inventory_lock(path.parent):
            data = json.loads(path.read_text("utf-8-sig"))
    except TimeoutError as exc:
        raise ValueError("从者库正在更新，无法核对换人候选。请等构建或导入库存完成后重试。") from exc
    except (OSError, ValueError):
        return None, set()
    return planner.filter_inventory(data, settings, region)


def plan_rotation(plan: dict, readings: dict[int, tuple[int, bool]], used: set[int], *,
                  current_cost: tuple[int, int] | None = None, grand_class: str = "", region: str = "",
                  mash_cost: int | None = None) -> dict:
    return planner.plan_rotation(plan, readings, used, inventory=_inventory, current_cost=current_cost,
                                 grand_class=grand_class, region=region, mash_cost=mash_cost)
