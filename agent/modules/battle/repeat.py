"""Plan same-quest reentry, refresh and inventory routes without invoking Maa actions."""
import logging

from ..events import inventory as finale_inventory

if __package__ and __package__.endswith(".modules.battle"):
    from ...battle.core.plan_parser import _load_action_param as load_param
else:
    from battle.core.plan_parser import _load_action_param as load_param


_LOG = logging.getLogger(__name__)
# pipeline 节点名
_NODE_REPEAT = "原生自动战斗_多次入口"
_NODE_TRIAL = "地狱的试炼-入口"
_NODE_FIRST_BATTLE = "原生自动战斗_多次_第一场"
_NODE_NEXT_BATTLE = "原生自动战斗_多次_下一场"
_NODE_LAST_BATTLE = "原生自动战斗_多次_最后一场"
_NODE_CONTINUOUS_ENTRY = "连续出击-进本轮询"
_CONTINUOUS_SUPPORT_PAGE = "连续出击-助战界面"
_INVENTORY_CLOSE = finale_inventory.CLOSE
_INVENTORY_STOP = finale_inventory.STOP
_FIRST_SUPPORT_NODE = "进本-选择助战"
_BATTLE_READY_NODE = "进本-战斗主界面已出现"
_CONTINUOUS_FIRST_SUPPORT_READY_NODE = "连续出击-首个助战后进入战斗"
_SUPPORT_NODES = {_FIRST_SUPPORT_NODE, "助战action", "Chaldea助战action"}
_REFRESH_BEFORE_SUPPORT = "连续出击-先刷新助战"
_REFRESH_COMPLETE = "助战刷新-技能显示按钮"
_REFILL_STOPS = ("全局-体力不足", "全局-苹果接续-无法确认", "全局-苹果接续-普通苹果耗尽")

# 安全上限
_MAX_BATTLE_COUNT = 999

# 默认需要重置命中计数的节点（跨场复用的 max_hit 有界节点）
# Context.run_task 共用命中计数，每场前重置，避免前一场消耗下一场预算
_DEFAULT_RESET_HIT_NODES = [
    "执行原生自动战斗",
    "执行战斗结束_不回主界面",
    "执行战斗结束_连续出击继续",
    "执行进本",
    "进本流程-超时重试",
    "进本-限制编队需补齐",
    "特殊编队-取消编队来源",
    "进本-盲点跳过剧情",
    "跳过剧情-点击跳过",
    "跳过剧情-强制选项",
    "跳过剧情-灰色继续",
    "结算推进_点击右上角",
    "结算推进_点击右上角_继续",
    "点击关卡",
    "连续出击-记录初始编队",
    # These bounded entry nodes must get a fresh budget for each battle.
    "特殊编队-编成条件未满足",
    "特殊编队-打开自动编队",
    "特殊编队-限制提示关闭",
    "特殊编队-自动编成确认",
    "特殊编队-自动编成后决定",
    "特殊编队-队伍决定",
    "剧情奖励-展示继续",
    "结算-羁绊升级继续"
]


def rotation_settlement_override():
    # 对齐“羁绊满时停止”的胜利交接时机，即使两个任务开关都关闭也能捕捉短暂的升级页。
    return {
        "结算-羁绊满停止": {"enabled": True},
        "羁绊换人-退出连续出击": {"enabled": True},
        "战斗_胜利": {"recognition": {"type": "Or", "param": {
            "any_of": ["战斗_战后RESULT", "羁绊结算-页面", "羁绊结算-升级展示", "战斗_战利品弹窗"],
        }}},
    }


def support_node(node_data):
    entry = node_data("进本流程") or {}
    names = (edge if isinstance(edge, str) else edge["name"] for edge in entry.get("next", []))
    return next((name for name in names if name in _SUPPORT_NODES), None)


def support_refresh_interval(attach):
    if attach.get("support_refresh_enabled") is not True:
        return 0
    value = attach.get("support_refresh_interval", 5)
    if isinstance(value, str) and value.isdecimal() and len(value) <= 3:
        value = int(value)
    if type(value) is not int or not 1 <= value <= _MAX_BATTLE_COUNT:
        raise ValueError("无法确定每隔几场刷新助战。请在「连续X场战斗后刷新助战」的「场次数」中填写 1 到 999 的整数。")
    return value


def schedule_support_refresh(node_data, override, entry):
    """在本轮实际助战入口前插入一次刷新，保留仓满、吃苹果和关卡弹窗的优先级。"""
    route = override.setdefault(entry, {})
    following = route.get("next") or (node_data(entry) or {}).get("next", [])
    for index, edge in enumerate(following):
        name = edge.removeprefix("[Anchor]") if isinstance(edge, str) else edge["name"]
        if name in _SUPPORT_NODES or name in (_CONTINUOUS_SUPPORT_PAGE, "羁绊换人助战"):
            if name == _CONTINUOUS_SUPPORT_PAGE:
                override[_REFRESH_BEFORE_SUPPORT] = {
                    "recognition": {"type": "And", "param": {"all_of": [_CONTINUOUS_SUPPORT_PAGE]}},
                }
            route["next"] = [*following[:index], f"[JumpBack]{_REFRESH_BEFORE_SUPPORT}", *following[index:]]
            return
    raise ValueError("找不到本场的助战选择入口，无法先刷新列表。请重新选择「助战方式」后重试。")


def automatic_formation(node_data):
    edges = (node_data("进本-编队处理") or {}).get("next") or ()
    if len(edges) != 1:
        return False
    edge = edges[0]
    return (edge.get("name") if isinstance(edge, dict) else edge) == "执行自动编队"


def rotation_entry_override(node_data, *, review_ids=()):
    """只影响这一次重进。强制经过编队，随后回到茶壶、身份采集和确认的原路径。"""
    support = support_node(node_data)
    if not support:
        raise ValueError("无法确认本次换人应使用的助战方式。请在任务中重新选择「助战方式」后重试。")
    wait = "羁绊换人-等待助战"
    route = {
        "执行进本": {"next": ["羁绊换人-重进原关卡"], "timeout": 30000, "on_error": []},
        # 上次执行随右侧关卡滚动，任务开始沿用进本流程的识别区域。
        "进本-点击上一次关卡": {"recognition": {"param": {"roi": [350, 35, 830, 685]}}},
        "进本-点击任务开始": {"next": [wait], "max_hit": 3},
        "进本-编队提示-点击开始": {"next": [wait], "max_hit": 3},
        wait: {"anchor": {"羁绊换人助战": support}},
    }
    if review_ids:
        # 只借用安全重进和助战锚点，保留原有限制编队、助战兜底及礼装/羁绊补齐链。
        if not automatic_formation(node_data):
            raise ValueError("编队方式已改变，无法复核异常成员")
        route["执行自动编队"] = {"attach": {"formation_review_ids": sorted(review_ids)}}
    else:
        route["进本-队伍确认"] = {"next": ["羁绊换人-调整编队"]}
    return route


def finale_inventory_routes(node_data, *, raid_guard=False) -> dict:
    """仅终章读取一次当前任务的实际后继，不改变其他任务的识别候选。"""
    entry = ("进本流程", "连续出击_继续", _NODE_CONTINUOUS_ENTRY,
             "连续出击-关卡后查弹窗", "羁绊换人-等待助战")
    if raid_guard:
        # 光谱点关后直接等助战，仓满时到不了进本流程。沿用本批次限定的关卡后继。
        entry += ("进本-点击上一次关卡",)
    settlement = (
        "作战成功_结束战斗", "作战成功_结束战斗_继续",
        "好友申请界面_不回主界面", "好友申请界面_连续出击继续",
        "结算-关闭后返回复核", "结算-关闭后返回复核_继续", "结算-最终场连续出击关闭后复核",
        "结束战斗_不回主界面", "结束战斗_连续出击继续",
        "结算推进_点击右上角", "结算推进_点击右上角_继续",
    )
    routes = {}
    for name in (*entry, *settlement):
        following = (node_data(name) or {}).get("next")
        if following:
            # 保留结算最前面的羁绊停止和升级处理，先于普通关闭、连续出击和盲点。
            # 连续出击先处理补体弹窗，仓满仍排在助战及刷新之前。
            index = 2 if name in settlement else int(name in (_NODE_CONTINUOUS_ENTRY, "进本-点击上一次关卡"))
            routes[name] = [*following[:index], _INVENTORY_CLOSE, *following[index:]]
    return routes


def repeat_pacing(override, *, reenter=False):
    """只改本场的空转延时，不触碰结算观察、已有后继、点击次数或资源额度。"""
    for name in (
        "执行战斗结束_不回主界面", "执行战斗结束_连续出击继续",
        "结束战斗_不回主界面", "结束战斗_连续出击继续",
        "结算-关闭后返回复核", "结算-关闭后返回复核_继续",
        "可能已经结束战斗_不回主界面", "进本流程",
        "原生战斗-校验茶壶", "执行手动编队检查",
    ):
        # round_override 浅拷贝了公共配置，不能将某一场的修改带往后续场次。
        override[name] = {"pre_delay": 0, "post_delay": 0, **override.get(name, {})}
    if not reenter:
        return
    # 逐场核队仍由「上次执行」重进，不能走会跳过编队页的直接连续出击。
    # 确认弹窗包含持续动效，保留原 500ms 缓冲，之后尽快转交正向模板。
    override["点击关卡"].update(pre_delay=0, post_delay=0)
    override["原生自动战斗调度"].update(pre_delay=0, post_delay=0)
    for name in ("执行进本", "进本-队伍确认"):
        override[name] = {"pre_delay": 0, "post_delay": 0, **override.get(name, {})}
    override["进本-点击上一次关卡"] = {
        "post_wait_freezes": {"time": 200, "timeout": 900, "rate_limit": 100},
    }
    # 已完成过的同关重进不盲点加载画面；保留已识别剧情、助战、断线和补体检查。
    override["进本-盲点跳过剧情"] = {"enabled": False}
    override["进本-点击任务开始"] = {"post_delay": 400}
    override["执行手动编队检查"]["attach"] = {"repeat_recheck": True}


def continuous_entry_override(node_data, *, check_inventory=False) -> dict:
    """仅在后续场次调整共享关卡节点，沿用当前任务选定的助战方式。"""
    support = support_node(node_data)
    after_quest = ["连续出击-关卡后查弹窗"]
    override = {
        "执行进本": {"next": [_NODE_CONTINUOUS_ENTRY], "pre_delay": 0, "post_delay": 0},
        "进本-点击任务开始": {"next": after_quest},
        "进本-编队提示-点击开始": {"next": after_quest},
        "进本-点击关卡-等待界面切换": {"next": after_quest},
    }
    if support:
        override[_NODE_CONTINUOUS_ENTRY] = {"anchor": {"连续出击助战": support}}
    if support == _FIRST_SUPPORT_NODE:
        # 只接管首个助战点击后直达战斗的出口，保留重试、编队确认和弹窗的分支顺序。
        first_support = node_data(_FIRST_SUPPORT_NODE) or {}
        next_nodes = []
        for edge in first_support.get("next", []):
            if edge == _BATTLE_READY_NODE:
                edge = _CONTINUOUS_FIRST_SUPPORT_READY_NODE
            elif isinstance(edge, dict) and edge["name"] == _BATTLE_READY_NODE:
                edge = {**edge, "name": _CONTINUOUS_FIRST_SUPPORT_READY_NODE}
            next_nodes.append(edge)
        override[_FIRST_SUPPORT_NODE] = {"next": next_nodes}
        override[_CONTINUOUS_FIRST_SUPPORT_READY_NODE] = {
            "recognition": {"type": "And", "param": {"all_of": [_BATTLE_READY_NODE]}},
            "action": {"type": "Custom", "param": {"custom_action": "confirm_continuous_first_support"}},
        }
    for name in ("进本-点击上一次关卡", "进本-点击关卡", "进本-识别幕间强化界面"):
        override[name] = {
            "post_wait_freezes": 0,
            "timeout": 30000,
            "next": [
                *([_INVENTORY_CLOSE] if check_inventory else []),
                "[JumpBack]全局-战前吃体力",
                "进本-编队提示-点击开始",
                "进本-点击任务开始",
                "进本-关闭告知弹窗",
                "进本-点击关卡-等待界面切换",
            ],
            "on_error": [],
        }
    return override


def parse_battle_count(param: dict) -> int:
    """解析战斗次数，非法值回退到 1。"""
    raw = param.get("battle_count", 1)
    if isinstance(raw, bool) or not isinstance(raw, (int, str)):
        return 1
    try:
        count = int(raw)
    except (ValueError, TypeError):
        return 1
    return max(1, min(count, _MAX_BATTLE_COUNT))


def parse_reset_hit_nodes(param: dict, *, logger=_LOG) -> list[str]:
    """解析需要重置命中计数的节点列表。

    Args:
        param: custom_action_param 字典

    Returns:
        节点名列表。若参数未提供或为空，返回默认列表。
    """
    nodes = param.get("reset_hit_nodes")

    # 未提供或为 None：使用默认列表
    if nodes is None:
        return _DEFAULT_RESET_HIT_NODES.copy()

    # 提供了但不是 list：使用默认列表（容错）
    if not isinstance(nodes, list):
        logger.warning(f"[auto_battle_repeat] reset_hit_nodes 应为 list，实际类型 {type(nodes)}，使用默认值")
        return _DEFAULT_RESET_HIT_NODES.copy()

    # 提供了空列表：尊重用户意图，不重置任何节点
    if not nodes:
        logger.info("[auto_battle_repeat] reset_hit_nodes=[] 显式指定，将不重置任何节点")
        return []

    # 过滤出字符串元素（容错）
    valid_nodes = [n for n in nodes if isinstance(n, str) and n.strip()]
    if len(valid_nodes) != len(nodes):
        logger.warning(
            f"[auto_battle_repeat] reset_hit_nodes 中有非字符串元素，"
            f"已过滤（{len(nodes)} -> {len(valid_nodes)}）"
        )

    return valid_nodes


def trial_presets(names, battle_count, bundled_battle_preset_path):
    """开战前检查整个序列，避免第一场结束才发现缺少第二份方案。"""
    if not isinstance(names, list) or len(names) != battle_count:
        raise ValueError("内置方案数量与挑战次数不一致，无法按顺序进本。请更新资源后重新选择「内置方案」。")
    paths = []
    for name in names:
        path = bundled_battle_preset_path(name) if isinstance(name, str) else None
        if path is None:
            raise ValueError(f"找不到内置方案「{name}」，无法开始试炼。请更新资源后重新选择「内置方案」。")
        paths.append(path)
    return paths


def build_battle_override(inner_param: dict, *, same_quest: bool = False) -> dict:
    """构建 pipeline_override，将内层参数注入到战斗入口节点。

    三个调度节点（第一场/下一场/最后一场）的 next 都指向「原生自动战斗入口」，
    后者的 action 是 Custom(auto_battle)，参数来自 custom_action_param。

    如果 inner_param 非空，则覆盖「原生自动战斗入口」的 custom_action_param；
    如果为空（纯默认策略），则不做任何覆盖，使用 pipeline 原始定义。
    """
    if not inner_param:
        return {}

    override = {
        "原生自动战斗入口": {
            "action": {
                "type": "Custom",
                "param": {
                    "custom_action": "auto_battle",
                    "custom_action_param": inner_param,
                },
            },
        },
    }
    source = inner_param.get("chaldea_import_source")
    if same_quest and isinstance(source, str) and source.strip():
        # 三个节点在主界面命中后原有五段默认等待共 1s。每节点保留 50ms，
        # 不改变战斗入口执行后的延时，主界面稳定检查仍由运行器负责。
        override[_BATTLE_READY_NODE] = {"pre_delay": 0, "post_delay": 50}
        override["执行原生自动战斗"] = {"pre_delay": 0, "post_delay": 50}
        override["原生自动战斗入口"]["pre_delay"] = 50
    return override
