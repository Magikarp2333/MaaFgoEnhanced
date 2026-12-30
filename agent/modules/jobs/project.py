"""Native option traversal, input validation and explicit risk confirmation."""
from dataclasses import dataclass, field
import json
import re

from .catalog import _default

if __package__ and __package__.endswith(".modules.jobs"):
    from ...core.tasks import SENSITIVE, TASK_RISKS
else:
    from core.tasks import SENSITIVE, TASK_RISKS


@dataclass
class ProjectStep:
    name: str
    entry: str
    overrides: list = field(default_factory=list)
    options: dict = field(default_factory=dict)
    risks: list = field(default_factory=list)
    blockers: list = field(default_factory=list)
    files: dict = field(default_factory=dict)
    policy: dict | None = None
    host: dict | None = None
    bbc: bool = False

    def risk(self, code, label):
        if not any(row["code"] == code for row in self.risks):
            self.risks.append({"code": code, "label": label})

    def summary(self):
        return {"name": self.name, "options": self.options, "risks": self.risks, "blockers": self.blockers,
                "sourceHashes": self.files}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def allowed(definition, resource):
    return (not definition.get("resource") or resource["name"] in definition["resource"]) and (
        not definition.get("controller") or "安卓设备" in definition["controller"])


def option_field(key, spec, *, available, include_default=True):
    """Expose project defaults in the same shape accepted by the job compiler."""
    field = {"name": key, "label": spec.get("label", key),
             "type": spec.get("type", "select"), "available": available}
    if include_default:
        default = _default(key, spec)
        inputs = spec.get("inputs", [])
        if inputs:
            default = dict(zip((f["name"] for f in inputs), default))
            if len(inputs) == 1:
                default = next(iter(default.values()))
        field["default"] = default
    return field


def option_items(spec):
    """Only public input metadata and cases. The host handles local file scans."""
    if spec.get("type") == "input":
        rows = spec["inputs"]
        keys = ("name", "label", "default", "pipeline_type", "verify", "pattern_msg")
    else:
        rows = spec["cases"]
        keys = ("name", "label", "description", "option")
    return [{key: row[key] for key in keys if key in row} for row in rows]


def _substitute(tree, values):
    if isinstance(tree, dict):
        return {k: _substitute(v, values) for k, v in tree.items()}
    if isinstance(tree, list):
        return [_substitute(v, values) for v in tree]
    if isinstance(tree, str):
        if tree in values:
            return values[tree]
        return re.sub(r"\{[^{}]+\}", lambda m: str(values.get(m[0], m[0])), tree)
    return tree


def _input(spec, raw, key):
    fields = spec["inputs"]
    if not isinstance(raw, dict):
        require(len(fields) == 1, f"{key} 需要按输入项名称提供对象")
        raw = {fields[0]["name"]: raw}
    require(raw.keys() <= {f["name"] for f in fields}, f"{key} 有未知输入项")
    result = {}
    for f in fields:
        name = f["name"]
        val = raw.get(name, f.get("default", ""))
        require(not f.get("password") and type(val) in (int, str) and len(str(val)) <= 8192 and
                "\0" not in str(val), f"{key} 不接受该输入")
        text = str(val)
        if f.get("verify"):
            require(re.fullmatch(f["verify"], text, re.ASCII), f"{key} 的 {name} 格式不正确")
        if f.get("pipeline_type") == "int":
            require(re.fullmatch(r"-?[0-9]{1,10}", text or "0"), f"{key} 必须为整数")
            val = int(text or "0")
            require(-2**31 <= val < 2**31, "输入超出整数范围")
        else:
            val = text
        if name == "native_strategy_overrides":
            require(isinstance(json.loads(val), dict), "策略微调须为 JSON 对象")
        result[name] = val
    return result


def _risks(step):
    name, opts = step.name, step.options
    if note := TASK_RISKS.get(name):
        step.risk(*note)
    if step.bbc:
        step.risk("bbc", "启动、使用或关闭绑定本实例的 BBC")
    for key, choice in opts.items():
        if (key == "吃苹果" and choice != "none") or key.startswith("苹果优先级"):
            step.risk("apples", "允许自动补体，请核对优先级及次数")
        if choice == "colorful":
            step.risk("quartz", "彩苹果会消耗圣晶石")
        if "贩卖" in key and choice in ("Yes", "on") or key.startswith("搓丸子-卖") and choice == "on" or (
                key == "终章-背包满处理" and "sell" in choice):
            step.risk("sell", "允许贩卖，请逐项核对星级和筛选范围")
        if key == "终章-背包满处理" and "enhance" in choice:
            step.risk("enhance", "仓满时可能消耗素材强化")
        if key == "原生自动战斗是否使用茶壶" and choice != "No":
            step.risk("teapot", "使用茶壶或沿用游戏开关，可能消耗茶壶")
        if key == "原生自动战斗风暴罐保护" and choice != "No":
            step.risk("storm", "按游戏页面和设置可能消耗风暴罐")
        if key == "满羁绊自动喂梦火" and choice == "Yes":
            step.risk("flame", "满羁绊时可能消耗梦火和 QP")
        if key == "主线-是否自动使用灵脉石" and choice == "Yes":
            step.risk("spirit", "允许灵脉石续关")
        if key == "深海电脑乐土-自动兑换" and choice == "Yes":
            step.risk("exchange", "自动消耗活动道具")
        if key == "搓丸子-自动抽友情" and choice == "on" or key == "整理礼物盒-无限池" and choice == "Yes":
            step.risk("summon", "消耗友情点或活动抽取道具")
        if key == "原生自动战斗跳过剧情" and choice == "Yes":
            step.risk("skip", "可能跳过剧情")
        if key == "满羁绊自动换人" and choice in ("custom", "inherit"):
            step.risk("formation", "达上限后自动修改编队")


def apply_options(step, task, cat, resource, supplied, *, bind_team, scan, bind_file):
    """Resolve only enabled options. The host owns file selection and version binding."""
    name = step.name
    if task.get("pipeline_override"):
        step.overrides.append(task["pipeline_override"])
    stack = set()

    def visit(key):
        require(key not in stack and len(stack) < 40 and len(step.overrides) < 2048, "项目选项嵌套过深")
        spec = cat.options[key]
        require(allowed(spec, resource), f"{key} 与本机区服不兼容")
        kind = spec.get("type", "select")
        stack.add(key)
        if kind == "input":
            values = _input(spec, supplied.get(key, {}), key)
            if "chaldea_import_source" in values:
                values["chaldea_import_source"] = bind_team(values["chaldea_import_source"])
            step.options[key] = next(iter(values.values())) if len(values) == 1 else values
            if spec.get("pipeline_override"):
                substitutions = {"{"+k+"}": v for k,v in values.items()}
                step.overrides.append(_substitute(spec["pipeline_override"], substitutions))
        elif kind == "scan_select":
            files = scan(spec)
            value = supplied.get(key, "")
            require(isinstance(value, str) and (not value or value in files), f"{key} 请选择本实例扫描结果中的文件名")
            if value:
                bind_file(files[value])
            elif spec["scan_filter"] == "*.json":
                step.blockers.append(f"{key} 需要本实例 BBchannel/settings 下的文件")
            step.options[key] = value
            for node, patch in spec["pipeline_override"].items():
                require(key in patch["attach"], "目录扫描选项无效")
                step.overrides.append({node: {**patch, "attach": {**patch["attach"], key: value}}})
        else:
            require(kind in ("select", "checkbox", "switch"), "不支持的选项类型")
            value = supplied.get(key, _default(key, spec))
            if kind == "switch" and isinstance(value, bool):
                value = "Yes" if value else "No"
            if type(value) is int and kind == "select":
                value = str(value)
            names = value if kind == "checkbox" else [value]
            require(isinstance(names, list) and len(names) <= 1000 and all(isinstance(n, str) for n in names)
                    and len(set(names)) == len(names), f"{key} 选择无效")
            selected = set(names)
            matches = [case for case in spec["cases"] if case["name"] in selected]
            require(len(matches) == len(names), f"{key} 候选无效，请先查 native 目录")
            step.options[key] = value
            for case in matches:
                if case.get("pipeline_override"):
                    step.overrides.append(case["pipeline_override"])
                for child in case.get("option", []):
                    visit(child)
        stack.remove(key)

    for key in resource.get("option", []):
        require(key not in supplied, "不允许修改设备或区服")
        visit(key)
    for key in task.get("option", []):
        visit(key)
    require(supplied.keys() <= step.options.keys(), f"{name} 包含未知或未启用的选项")
    if name == "关闭游戏":
        step.overrides.append({"关闭游戏": {"next": []}})


def check_options(step, supplied):
    name = step.name
    if (name == "强化从者" and step.options.get("强化从者-选择方式") != "current"
            or "终章-强化从者选择方式" in step.options):
        if not any(k == "强化从者-全从者列表" or k.startswith("强化从者-从者-") for k in supplied):
            step.blockers.append("请明确选择要强化的从者。仅强化从者任务也可用 current 并手动选人")
    if any(step.options.get(k) == "on" for k in ("搓丸子-卖从者", "搓丸子-卖纹章")):
        step.blockers.append("项目暂未开放从者和纹章的逐卡贩卖核验")
    _risks(step)


def summarize(plan, options):
    risks = {r["code"]: r for step in plan.steps for r in step.risks}
    plan.risks = list(risks.values())
    expected = sorted(risks.keys() & SENSITIVE)
    confirmed = options.get("confirmRisks", [])
    require(isinstance(confirmed, list) and all(isinstance(k, str) for k in confirmed)
            and set(confirmed) <= set(expected), "风险确认项与本次预览不一致")
    if set(expected) - set(confirmed):
        plan.blockers.append("请核对每项资源消耗及操作，获得明确授权后再按 requiredConfirmations 传入 confirmRisks")
    for i, step in enumerate(plan.steps, 1):
        plan.blockers.extend(f"第 {i} 项 {step.name}：{reason}" for reason in step.blockers)
    plan.validation = {"steps": [s.summary() for s in plan.steps], "requiredConfirmations": expected}
    plan.battle_options = {"tasks": [s.name for s in plan.steps], "confirmedRisks": sorted(set(confirmed))}
    return plan
