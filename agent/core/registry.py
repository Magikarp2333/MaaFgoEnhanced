"""Agent 自定义动作、识别器和事件回调的固定注册顺序。"""
from dataclasses import dataclass
from importlib import import_module


@dataclass(frozen=True)
class RegistrationGroup:
    name: str
    modules: tuple[str, ...]
    desktop_only: bool = False
    android_only: bool = False


# 只列出注册入口。其余辅助模块由入口自行导入，不扫描目录或读取外部模块名。
# 同一文件在运行时必须始终使用 custom 目录下的顶层名称，避免重复执行 Maa 装饰器。
AGENT_GROUPS = (
    RegistrationGroup("desktop_tools", (
        "bbc_action", "bbc_start", "bbc_stop", "chaldea_import_action",
        "bbc_to_chaldea_action", "battle_editor_action",
    ), desktop_only=True),
    RegistrationGroup("desktop_guards", (
        "bond_flame_once", "bond_replace_once", "merlin_skill_guard", "raid_loot_guard", "farm_route_action",
    ), desktop_only=True),
    RegistrationGroup("rewards", (
        "box_action", "material_exchange_action", "expball_action", "ticket_summon_action",
    )),
    RegistrationGroup("formation", ("formation_action", "teapot_action")),
    RegistrationGroup("bond", (
        "bond_completion_action", "bond_rotation_action", "current_bond_completion_action",
    )),
    RegistrationGroup("inventory", ("inventory_scan_action", "box_scan_action", "servant_up_action")),
    RegistrationGroup("navigation", ("general_navigation_action", "ocr_logger")),
    RegistrationGroup("battle", (
        "support_action", "auto_battle_action", "auto_battle_repeat_action", "apple_refill_action",
    )),
    RegistrationGroup("events", ("event_entry_action", "event_tools", "finale_recognition")),
    RegistrationGroup("settlement", ("bond_stop_action",)),
    RegistrationGroup("story", ("main_story_recognition", "main_story_action", "main_interlude_action")),
    RegistrationGroup("interlude", ("interlude_recognition", "interlude_action")),
    RegistrationGroup("strengthening", ("strengthening_recognition", "strengthening_action")),
    RegistrationGroup("quests", ("free_quest_recognition", "free_quest_action", "ordeal_call_action")),
    RegistrationGroup("android_tools", ("current_quest_action", "android_grand_action"), android_only=True),
)


def registration_plan(*, android: bool) -> tuple[str, ...]:
    """在首次导入前检查完整清单，避免清单错误导致部分动作已注册。"""
    groups = set()
    seen = set()
    plan = []
    for group in AGENT_GROUPS:
        if group.name in groups:
            raise ValueError(f"重复的 Agent 注册组：{group.name}")
        groups.add(group.name)
        for name in group.modules:
            if not name.isidentifier() or name in seen:
                raise ValueError(f"无效或重复的 Agent 注册入口：{group.name}/{name}")
            seen.add(name)
        if not (group.desktop_only if android else group.android_only):
            plan.extend(group.modules)
    return tuple(plan)


def register_agent_modules(*, android: bool) -> None:
    """按原生导入顺序执行 Maa 装饰器。任一入口加载失败时由调用方终止启动。"""
    for name in registration_plan(android=android):
        import_module(name)
