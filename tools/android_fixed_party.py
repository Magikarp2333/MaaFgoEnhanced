"""CN-only PI entry. The host confirms purchases, never the saved task definition."""
from copy import deepcopy

ENTRY = "国服冠位固定队"
SOURCE = "冠位固定队方案"
MODE = "冠位固定队模式"
LIMIT = "清罐兑换上限"
STOCK = "冠位库存用量上限"
REFILL = "冠位固定队补体"
PIPELINE = {
    ENTRY: {
        "attach": {"grand_mode": "repeat", "grand_plan": "", "max_pods": 0},
        "action": {"type": "Custom", "param": {"custom_action": "android_verified_grand"}},
        "next": [], "on_error": [], "pre_delay": 0, "post_delay": 0,
    },
}


def _field(name, label, default, pattern, message, *, key=None, kind="int"):
    return {
        "type": "input", "inputs": [{
            "name": name, "label": label, "default": default, "verify": pattern,
            "pattern_msg": message, "pipeline_type": kind,
        }],
        "pipeline_override": {ENTRY: {"attach": {key or name: "{" + name + "}"}}},
    }


def add_task(data, cn):
    template = next((item for item in data["task"] if item["name"] == "冠位戴冠战"), None)
    if not template or not cn:
        return
    options = data["option"]
    apples = [deepcopy(case) for case in options["吃苹果"]["cases"] if case["name"] in ("none", "limited")]
    if {case["name"] for case in apples} != {"none", "limited"}:
        raise ValueError("固定冠位任务缺少独立的普通苹果额度设置")
    options[REFILL] = {
        "type": "select", "label": "AP 不足时使用", "default_case": "none", "cases": apples,
    }
    options[SOURCE] = _field("chaldea_import_source", "已验证的冠位方案", "", r'^[^/\\:]+[.]json$',
                             "请导入从桌面方案库导出的安卓冠位 JSON 文件", key="grand_plan", kind="string")
    options[LIMIT] = _field("storm_limit", "本次最多兑换（每个 10 绿方块）", "30",
                            r"^(?:[1-9]|[1-3][0-9]|40)$", "请输入 1 至 40 的整数")
    options[STOCK] = _field("max_pods", "本批最多消耗的库存风暴罐", "0", r"^[0-9]$", "请输入 0 至 9 的整数")
    options[MODE] = {
        "type": "select", "default_case": "repeat", "label": "周回方式",
        "description": "按场数周回只用库存。自动清罐先用库存，耗尽后每次最多换 9 个，"
                       "售罄并耗尽库存或达到授权上限后停止。仅可手动单独启动，每次需重新确认。",
        "cases": [
            {"name": value, "label": text, "option": nested,
             "pipeline_override": {ENTRY: {"attach": {"grand_mode": value}}}}
            for value, text, nested in (
                ("repeat", "按场数周回，不兑换", ["原生自动战斗次数", STOCK]),
                ("exchange", "自动清空风暴罐", [LIMIT]),
            )
        ],
    }
    data["task"].insert(data["task"].index(template) + 1, {
        "name": ENTRY, "label": "👑 " + ENTRY, "entry": ENTRY, "resource": cn,
        "controller": template["controller"], "group": template["group"],
        "description": "从国服终端首页开始。导入桌面「方案库 → 导出安卓冠位方案」生成的 JSON。"
                       "运行时核对登录账号、队伍、关卡及消耗。满绊或核验失败会停止。苹果仅补 AP。",
        "option": [SOURCE, MODE, REFILL],
    })
