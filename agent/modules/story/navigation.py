"""Navigation and dialogue decisions from one frame. No clicks or waits."""
import json

from .policy import StoryStopped


_DIALOGUE_CHOICES = (
    ("主线-剧情选择-不赞同魁札尔", "不赞同魁札尔·科亚特尔"),
    ("主线-剧情选择-埃列什基伽勒", "埃列什基伽勒"),
    ("主线-剧情选择-埃列什基伽勒没有错", "埃列什基伽勒没有错"),
)
_DIALOGUE_BORDER = "主线-剧情选择-公共边框"


def recognition_detail(result):
    best = getattr(result, "best_result", None)
    detail = getattr(best, "detail", getattr(result, "detail", {}))
    if isinstance(detail, str):
        detail = json.loads(detail)
    return detail if isinstance(detail, dict) else {}


def next_names(node):
    """Maa get_node_data 返回规范化 edge 对象，源 JSON 也允许字符串。"""
    return [edge if isinstance(edge, str) else edge["name"] for edge in node.get("next", [])]


def map_route(node_data):
    """读取已有蛇形路径，仅复用滑动动作，每次 repeat 都留出识别机会。"""
    name, seen = "巡-初始化左滑", set()
    while name != "巡-未找到":
        if name in seen:
            raise ValueError("地图轮巡路径出现循环")
        seen.add(name)
        node = node_data(name) or {}
        action = node.get("action", {})
        if not isinstance(action, dict) or action.get("type") != "Swipe":
            raise ValueError(f"地图轮巡滑动节点无效：{name}")
        for _ in range(int(node.get("repeat", 1))):
            yield name
        candidates = [s for s in next_names(node)
                      if s.startswith("巡-") and "找到目标" not in s]
        if len(candidates) != 1:
            raise ValueError(f"地图轮巡出口不唯一：{name}")
        name = candidates[0]


def dialogue_choice(image, node_data, recognize):
    """同帧共用边框。独立调用或配置被覆盖时保留原节点的完整判断。"""
    if image is None:
        return None
    border = None
    for name, label in _DIALOGUE_CHOICES:
        node = node_data(name) or {}
        if not node.get("enabled", True):
            continue
        text = name + "-文字"
        recognition = node.get("recognition", {})
        params = recognition.get("param", {})
        target = name
        if (recognition.get("type") == "And" and params.get("box_index") == 1
                and params.get("all_of") == [_DIALOGUE_BORDER, text]):
            if border is None:
                border = recognize(_DIALOGUE_BORDER, image)
            if border is not None:
                if not border.hit:
                    continue
                target = text
        choice = recognize(target, image)
        if choice is None and target != name:
            choice = recognize(name, image)
        if choice and choice.hit:
            return name, label, choice
    return None


def map_target(recognize):
    if result := recognize("主线-地图NEXT"):
        best = (getattr(result, "raw_detail", None) or {}).get("best") or {}
        if (best.get("detail") or {}).get("needs_layer_switch"):
            node = "主线-米克特兰切换任务楼层"
            if layer := recognize(node):
                return node, layer
            raise StoryStopped("米克特兰的“下一个”距离太远，未找到右侧的任务楼层标记。请切到目标所在楼层，打开关卡列表后重试。")
        return "主线-地图NEXT", result
    if result := recognize("主线-地图提亚马特"):
        return "主线-地图提亚马特", result
    return None


def dubai_notice(recognize, previous):
    """Only return a confirmed, unique action. Unknown notices stop the run."""
    panel = recognize("主线-迪拜通知底板")
    single = recognize("主线-迪拜通知单按钮")
    node = "主线-迪拜观光通知关闭"
    button = recognize(node) if single else None
    # 局部亮色也可能来自地图。底板遮挡时仅对实际读到关闭的候选保留保护。
    if panel or button:
        title = recognize("主线-迪拜地图标题")
        notice = recognize("主线-迪拜观光通知正文")
        if not title and not notice:
            return None
        if (panel and title and not notice and not single
                and recognize("主线-迪拜战前编队提示")):
            # 只在原有 entering 分支由进本节点复核并操作，地图定位及结算不点击开始。
            return None
        if not (panel and title and notice and single):
            raise StoryStopped("迪拜弹窗未确认为特别观光开放通知，已保留现场，请手动核对。")
        if not button or len(getattr(button, "all_results", None) or ()) != 1:
            raise StoryStopped("迪拜观光通知未确认唯一的关闭按钮，已保留现场。")
        x, y, w, h = button.box
        if not (610 <= x + w / 2 <= 670 and 545 <= y + h / 2 <= 580):
            raise StoryStopped("迪拜观光通知的关闭按钮位置异常，已保留现场。")
    else:
        node = "主线-迪拜计数提升继续"
        button = recognize(node)
        if not button:
            return None
    if previous == node:
        raise StoryStopped("迪拜通知点击后仍未消失，已停止重复操作，请手动核对。")
    return node, button


def first_free_label(matches):
    """Resolve overlapping label templates in the topmost visible row only."""
    first = min(matches, key=lambda match: match.box.y)
    return max((match for match in matches if match.box.y < first.box.y + first.box.h),
               key=lambda match: match.raw_detail.get("best", {}).get("score", 0))
