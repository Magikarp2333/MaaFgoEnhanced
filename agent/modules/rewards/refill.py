"""补体道具顺序、库存保护、读数与确认条件。任务额度与动作提交由调用方负责。"""
from copy import deepcopy
import re
import unicodedata


ORDINARY_APPLES = ("gold", "silver", "copper", "blue")
APPLE_NAMES = {
    "gold": "黄金(?:の)?果[实実]",
    "silver": "白[银銀](?:の)?果[实実]",
    "copper": "赤[铜銅](?:の)?果[实実]",
    "blue": "青[铜銅](?:の)?果[实実]",
    "colorful": "聖晶石|圣晶石",
}
STOCK = re.compile(r"([0-9]+(?:,[0-9]{3})*)\s*[个個]\s*(?:持有|所持)")
PREFIX = "全局-苹果接续-"
MIN_CONFIDENCE = .96


class RefillUnconfirmed(Exception):
    pass


class ListUnconfirmed(RefillUnconfirmed):
    pass


def priority_order(settings):
    order = []
    for index in range(1, 5):
        apple = settings.get(f"slot{index}")
        if apple == "none":
            continue
        if apple not in ORDINARY_APPLES:
            raise RefillUnconfirmed(f"第 {index} 档苹果配置无效")
        if apple not in order:
            order.append(apple)
    return tuple(order)


def budget_order(settings, budget):
    if budget is None:
        return priority_order(settings)
    return [key for key, limit in budget.apples.items() if budget.spent[key] < limit]


def refill_order(preferred, order, *, maximize, protected):
    if protected and (maximize or preferred != "custom" or order is None):
        raise RefillUnconfirmed("库存保护只允许按本机额度逐个补体")
    if order is not None:
        return order
    # 旧配置仅允许在显式首选时使用圣晶石。
    return (preferred, *(a for a in ORDINARY_APPLES if a != preferred))


def pages_for(apple):
    return ("列表翻底", "列表归顶") if apple in ("copper", "blue") else ("列表归顶", "列表翻底")


def parse_stock(text, apple, *, cn):
    parsed = STOCK.fullmatch(unicodedata.normalize("NFKC", text).strip())
    if parsed is None:
        raise ListUnconfirmed(f"未确认 {apple} 的持有数量，识别到 {text!r}")
    owned = int(parsed[1].replace(",", ""))
    if cn and apple == "copper" and not owned:
        raise ListUnconfirmed("赤铜果实可用行与零库存读数冲突")
    return owned


def checked_stock(apple, row, box, *, same_region):
    if (not same_region or not row or row[1] != box or type(row[0]) is not int
            or not 1 <= row[0] <= 999999):
        raise RefillUnconfirmed(f"{apple} 位置或库存未确认")
    return row[0]


def require_protected_apple(apple, reserves):
    if apple not in ORDINARY_APPLES or apple not in reserves:
        raise RefillUnconfirmed("此道具不在库存保护清单内")


def above_reserve(apple, readings, reserves):
    require_protected_apple(apple, reserves)
    if (len(readings) != 2 or any(type(v) is not int or not 1 <= v <= 999999 for v in readings)
            or readings[0] != readings[1]):
        raise RefillUnconfirmed(f"{apple} 库存两次识别不一致")
    return readings[0] > reserves[apple]


def stock_depleted(apple, row, *, protected):
    """灰显不等于零库存。保护开启时，灰显或零读数都要中止复核。"""
    if protected and (row[1] is None or row[0] == 0):
        raise RefillUnconfirmed(f"{apple} 灰显或持有数量无法复核")
    return row[0] == 0


def selection(apple, box, *, maximize=False, stock=None):
    """生成本次选择与确认的 Pipeline 覆盖。国服定量铜苹果需额外核对数量。"""
    name = APPLE_NAMES[apple]
    verb = "消[費费耗]|使用"
    expected = f"(?:{verb}).{{0,18}}(?:{name})|(?:{name}).{{0,18}}(?:{verb})"
    select = {"action": {"param": {"target": box}}}
    if maximize and apple == "copper":
        select["next"] = [PREFIX + "拉满铜苹果"]
    override = {
        PREFIX + "选择道具": select,
        PREFIX + "确认文字": {"recognition": {"param": {"expected": expected}}},
    }
    if maximize and apple == "copper" and stock:
        # 国服库存恰好够用时，最大值也是最小值，菱形不会移动。
        select["next"].insert(0, PREFIX + "核对固定数量并确认")
        pattern = rf"赤铜果实的消耗数\s*[:：]?\s*{stock}\s*个"
        override[PREFIX + "消耗全部库存"] = {"recognition": {"param": {"expected": pattern}}}
    return override


def single_confirmation(apple, *, cn):
    # 银/铜苹果可能弹出最小消耗大于 1 的数量选择框。必须同时确认种类和数量。
    name = APPLE_NAMES[apple]
    if cn:
        single = rf"^(?:消耗\s*1\s*个\s*{name}|{name}的消耗数\s*[:：]\s*1\s*个)$"
        roi = [435, 174, 405, 228]
    else:
        single = rf"^(?:{name}を\s*1\s*個消費.*|{name}の消費数\s*[:：]\s*1\s*個)$"
        roi = [270, 116, 740, 424]
    return dict(expected=single, roi=roi, threshold=MIN_CONFIDENCE)


LIMIT_GROUP = "本次苹果使用上限"


def add_refill_limits(options, *, android):
    """Expose the same opt-in limits in MaaFwApp and per-task desktop PI projections."""
    cases = options.get("吃苹果", {}).get("cases", [])
    custom = next((case for case in cases if case["name"] == "custom"), None)
    if not custom or any(case["name"] == "limited" for case in cases):
        return
    # Keep every existing case name, position and default intact for saved tasks.
    order = [f"苹果优先级{i}" for i in range(1, 5)]
    if not set(order) <= set(custom.get("option", [])):
        raise ValueError("苹果额度需要完整的四档普通苹果优先级")
    node = "全局-苹果接续-执行"
    group = LIMIT_GROUP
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
    attach = override[node]["attach"]
    attach["android_limited" if android else "project_limited"] = True
    attach["maximize"] = False
    limited = {
        "name": "limited", "label": "按使用上限补体",
        "description": "分别设置金、银、铜、蓝苹果的使用上限和顺序。不消耗圣晶石，不批量使用铜苹果。",
        "option": [group, *order], "pipeline_override": override,
    }
    # Catalogues are shared between tasks. Do not add this case to the cached
    # PI, the MXU export format, or tasks without a native per-step budget.
    options["吃苹果"] = {**options["吃苹果"], "cases": [*cases, limited]}
