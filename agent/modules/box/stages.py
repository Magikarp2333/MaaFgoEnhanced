"""Allowed CN import steps. Shared by the UI and the native scanner."""

REPORT = "config/Inventory/box_import_cn.json"
FIRST_PASS = ("levels", "np_list", "atkFou", "hpFou", "equips", "skills", "append", "mystic")
# These are the only permitted steps. A saved report never supplies executable nodes.
SCOPES = {
    "main": ("完整导入（只扫一轮）", FIRST_PASS),
    "append": ("仅追加技能", ("append",)),
    "skills": ("仅主动技能", ("skills",)),
    "levels": ("从者清单、等级与再临", ("levels",)),
    "stats": ("宝具等级与双芙芙", ("np_list", "atkFou", "hpFou")),
    "equips": ("概念礼装清单、等级与满破", ("equips",)),
    "mystic": ("御主礼装与等级", ("mystic",)),
    "resume": ("继续上次中断的导入", ()),
    "bind": ("核验好友 ID 并切换账号", ()),
    "bind_legacy": ("首次绑定并接续本机旧库", ()),
}
STEPS = dict(levels="从者等级与再临", np_list="宝具等级", atkFou="攻击芙芙", hpFou="生命芙芙",
             equips="概念礼装", skills="主动技能", append="追加技能", mystic="御主礼装")


def stage_for(scope):
    if not isinstance(scope, str) or scope not in SCOPES:
        raise ValueError("未知国服数据导入范围")
    return scope if scope in ("bind", "bind_legacy") else "import_" + scope


def plan_steps(stage):
    scope = stage.removeprefix("import_")
    if (not stage.startswith("import_") or scope not in SCOPES or not SCOPES[scope][1]):
        raise ValueError("导入记录中的范围无效，请重新选择导入范围")
    return SCOPES[scope][1]
