"""Expose the same bounded, single-item refill mode on all MaaFwApp battle tasks."""
from copy import deepcopy


def add_refill_limits(data):
    options = data["option"]
    cases = options.get("吃苹果", {}).get("cases", [])
    custom = next((case for case in cases if case["name"] == "custom"), None)
    if not custom or any(case["name"] == "limited" for case in cases):
        return
    # Keep every existing case name, position and default intact for saved tasks.
    order = [f"苹果优先级{i}" for i in range(1, 5)]
    if not set(order) <= set(custom.get("option", [])):
        raise ValueError("安卓苹果额度需要完整的四档普通苹果优先级")
    node = "全局-苹果接续-执行"
    group = "本次苹果使用上限"
    labels = {"gold": "金", "silver": "银", "copper": "铜", "blue": "蓝"}
    options[group] = {
        "type": "input",
        "label": group,
        "description": "每项填 0～9999，0 表示禁用。只用列入优先级的苹果，每次确认 1 个。全程累计，用完即停。",
        "inputs": [
            {"name": f"limit_{key}", "label": f"{label}苹果", "default": "0", "pipeline_type": "int",
             "verify": "^(0|[1-9][0-9]{0,3})$", "pattern_msg": "请填写 0 到 9999 之间的整数"}
            for key, label in labels.items()
        ],
        "pipeline_override": {node: {"attach": {f"limit_{key}": "{limit_" + key + "}" for key in labels}}},
    }
    # Route even the first refill through the agent. The individual direct-click
    # options, including rainbow apples, must never participate in this mode.
    override = deepcopy(custom["pipeline_override"])
    override[node]["attach"].update(android_limited=True, maximize=False)
    cases.append({
        "name": "limited", "label": "按使用上限补体",
        "description": "分别设置金、银、铜、蓝苹果的使用上限和顺序。不消耗圣晶石，不批量使用铜苹果。",
        "option": [group, *order], "pipeline_override": override,
    })
