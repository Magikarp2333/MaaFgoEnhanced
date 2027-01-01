"""Build Android-only native farming choices from the same routes as the runtime."""
from pathlib import Path

ENTRY = "国服全自动周回"
CAPTURE = "全自动周回抓包"
TARGET = "全自动周回章节"
LIMITS = "全自动周回上限"
PIPELINE = {
    ENTRY: {
        "action": {"type": "Custom", "param": {"custom_action": "android_auto_farm"}},
        "attach": {"capture_ref": "local", "target": "", "max_ap": 40, "cost_limit": 117},
        "pre_delay": 0, "post_delay": 0, "next": [], "on_error": [],
    },
}


def add_task(data, cn, assets):
    anchor = next((t for t in data["task"] if t["name"] == "识别当前关卡"), None)
    if not anchor or not cn or not (assets / "options/chapter.json").is_file():
        return
    from battle_editor.farm.routes import available, cn_day, daily_stages
    root = Path(assets).resolve().parent
    day = cn_day()
    groups = {}
    for stage in [*daily_stages(root, day).values(), *available(root, day).values()]:
        if "daily" in stage:
            if "level" not in stage:
                continue
            # The active class rotates at midnight. Never pin the build date's quest ID.
            target = stage["daily"] + "-" + stage["level"]
        else:
            target = str(stage["questId"])
        group = stage.get("chapter", "迦勒底之门")
        title = f'{stage["name"]} · {stage["ap"]} AP'
        groups.setdefault(group, []).append({
            "name": target, "label": title,
            "pipeline_override": {ENTRY: {"attach": {"target": target, "stage_label": title}}},
        })
    opts = data["option"]
    groups_ui = []
    for name, cases in groups.items():
        key = "全自动周回选关-" + name
        opts[key] = {"type": "select", "label": "关卡", "cases": cases, "default_case": cases[0]["name"]}
        groups_ui.append({"name": name, "label": name, "option": [key]})
    opts[TARGET] = {"type": "select", "label": "章节", "cases": groups_ui, "default_case": groups_ui[0]["name"]}
    opts[CAPTURE] = {
        "type": "input", "label": "国服 BOX",
        "description": "优先导入登录抓包 JSON。未选文件时仅用本机同账号 BOX。账号不符或快照损坏会停止。",
        "inputs": [{"name": "capture_ref", "label": "登录快照", "default": "local",
                    "verify": "^(local|[a-f0-9]{64})$", "pipeline_type": "string",
                    "pattern_msg": "请在应用内导入登录抓包 JSON"}],
        "pipeline_override": {ENTRY: {"attach": {"capture_ref": "{capture_ref}"}}},
    }
    opts[LIMITS] = {
        "type": "input", "label": "出击上限",
        "inputs": [
            {"name": "max_ap", "label": "本批自然 AP 上限", "default": "40", "pipeline_type": "int",
             "verify": "^[1-9][0-9]{0,4}$", "pattern_msg": "请输入 1 至 99999 的整数"},
            {"name": "cost_limit", "label": "队伍 COST 上限", "default": "117", "pipeline_type": "int",
             "verify": "^([1-9][0-9]?|[12][0-9]{2}|300)$", "pattern_msg": "请输入 1 至 300 的整数"},
        ],
        "pipeline_override": {ENTRY: {"attach": {"max_ap": "{max_ap}", "cost_limit": "{cost_limit}"}}},
    }
    data["task"].insert(data["task"].index(anchor) + 1, {
        "name": ENTRY, "label": "⚔️ " + ENTRY, "entry": ENTRY, "resource": cn,
        "controller": anchor["controller"], "group": anchor["group"],
        "description": "从国服终端首页单独启动。按当前账号的 BOX 配队，导航选关、选助战并替换游戏当前编队。"
                       "原生自动使用技能、宝具和指令卡，不保证三回合。只用自然 AP，满绊或核验失败即停。",
        "option": [CAPTURE, TARGET, "原生自动战斗次数", LIMITS],
    })
