"""Build Android-only native farming choices from the same routes as the runtime."""
from pathlib import Path

ENTRY = "国服全自动周回"
CAPTURE = "全自动周回抓包"
TARGET = "全自动周回章节"
LIMITS = "全自动周回上限"
PODS = "全自动周回风暴罐上限"
PIPELINE = {
    ENTRY: {
        "action": {"type": "Custom", "param": {"custom_action": "android_auto_farm"}},
        "attach": {"capture_ref": "local", "target": "", "max_ap": 0, "cost_limit": 0},
        "pre_delay": 0, "post_delay": 0, "next": [], "on_error": [],
    },
}


def add_task(data, cn, assets):
    anchor = next((t for t in data["task"] if t["name"] == "识别当前关卡"), None)
    if not anchor or not cn or not (assets / "options/chapter.json").is_file():
        return
    from battle_editor.farm.routes import available, cn_day, daily_stages, ordeal_stages, stage_group
    root = Path(assets).resolve().parent
    day = cn_day()
    opts = data["option"]
    groups = {}
    ordeals = ordeal_stages(root, day)
    for stage in [*daily_stages(root, day).values(), *available(root, day).values(), *ordeals.values()]:
        if "daily" in stage:
            if "level" not in stage:
                continue
            # The active class rotates at midnight. Never pin the build date's quest ID.
            target = stage["daily"] + "-" + stage["level"]
        else:
            target = str(stage["questId"])
        path = stage_group(stage)
        chapter = stage.get("chapter", "迦勒底之门")
        # Keep old configuration keys and case values. Only the option labels carry the hierarchy.
        if stage.get("warId") == 401:
            if (stage != ordeals.get(stage["questId"]) or stage.get("stormPods") != 1
                    or not stage.get("spot")):
                continue
            chapter = "OrdealCall" if path["chapterTitle"] == "阿拉伯半岛" else f'OrdealCall-{stage["spot"]}'
        elif stage.get("stormPods"):
            continue
        # Existing daily presets store all three quest kinds under one gate key.
        group = (chapter, path["section"], chapter if "daily" in stage else path["chapterTitle"])
        title = f'{stage["name"]} · {stage["ap"]} AP'
        attach = {"target": target, "stage_label": title}
        case = {"name": target, "label": title, "pipeline_override": {ENTRY: {"attach": attach}}}
        if stage.get("stormPods"):
            attach["storm_pods"] = 1
            case["label"] = f'{stage["name"]} · 风暴罐 × 1 · {stage["ap"]} AP'
            # Each quest owns its allowance. Switching maps must never inherit another map's approval.
            key = f"{PODS}-{target}"
            case["option"] = [key]
            opts[key] = {
                "type": "input", "label": "仅使用库存风暴罐",
                "description": "每场额外消耗 1 个风暴罐，不会兑换。请明确设置本批库存使用上限。",
                "inputs": [{"name": "max_pods", "label": "本批风暴罐上限", "default": "0", "pipeline_type": "int",
                            "verify": "^[0-9]$", "pattern_msg": "请输入 0～9 的整数，0 表示不使用"}],
                "pipeline_override": {ENTRY: {"attach": {"max_pods": "{max_pods}"}}},
            }
        groups.setdefault(group, []).append(case)
    groups_ui = []
    for (name, section, chapter_title), cases in groups.items():
        key = "全自动周回选关-" + name
        if key in opts:
            raise ValueError(f"国服全自动周回章节标识重复：{name}")
        opts[key] = {"type": "select", "label": "关卡", "cases": cases, "default_case": cases[0]["name"]}
        groups_ui.append({"name": name, "label": f"{section} › {chapter_title}", "option": [key]})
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
        "description": "默认按本批场数计算自然 AP，按当前账号匹配队伍 COST。可分别手动限制。",
        "inputs": [
            {"name": "max_ap", "label": "本批自然 AP 上限", "default": "0", "pipeline_type": "int",
             "verify": "^(0|[1-9][0-9]{0,4})$", "pattern_msg": "请输入 1 至 99999 的整数，或恢复自动"},
            {"name": "cost_limit", "label": "队伍 COST 上限", "default": "0", "pipeline_type": "int",
             "verify": "^(0|[1-9][0-9]?|[12][0-9]{2}|300)$", "pattern_msg": "请输入 1 至 300 的整数，或恢复自动"},
        ],
        "pipeline_override": {ENTRY: {"attach": {"max_ap": "{max_ap}", "cost_limit": "{cost_limit}"}}},
    }
    data["task"].insert(data["task"].index(anchor) + 1, {
        "name": ENTRY, "label": "⚔️ " + ENTRY, "entry": ENTRY, "resource": cn,
        "controller": anchor["controller"], "group": anchor["group"],
        "description": "从国服终端首页单独启动。按当前账号的 BOX 配队，导航选关、选助战并替换游戏当前编队。"
                       "满足通关条件后，在 COST 上限内优先为自有从者配备羁绊加成礼装。"
                       "原生自动使用技能、宝具和指令卡，不保证三回合。只用自然 AP，白纸化地球每场另需 1 个库存风暴罐。满绊或核验失败即停。",
        "option": [CAPTURE, TARGET, "原生自动战斗次数", LIMITS],
    })
