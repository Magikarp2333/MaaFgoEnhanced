"""Finale inventory-full handoff and single-pass recovery decisions."""
CLOSE = "终章-关闭从者仓满"
STOP = "终章-从者仓满停止"
HANDOFF = "终章-仓满交接"
RECOVER = "终章-仓满整理"
SUPPORT = "终章-助战确认"

# 子任务共享命中计数。每次整理只归还导航、筛选和选关预算，不重置苹果或周回入口。
_HOME = ("主界面判断-返回", "有弹窗返回", "初始化界面", "判断是否要初始化", "回主界面-检查从者强化")
_NAVIGATION = (
    "地图导航-执行回主界面", "地图导航-归位主界面副本条", "地图导航-主线查找入口",
    "巡-缩小地图后重试", "终章-补点地点", "终章-换行",
    "终章-说明前进", "终章-牵绊说明关闭", "终章-玛修说明关闭",
)


def mode(node_data):
    node = node_data(RECOVER) or {}
    return node.get("attach", {}).get("mode", "off") if node.get("enabled") else "off"


def interrupt_override():
    # 在单场内或整理后复查时只交接结果。不能从这里递归调用整理，也不能让
    # JumpBack 把仓满当作已选好助战，直接进入战斗。
    return {CLOSE: {"next": [HANDOFF]}}


def recovery_steps(selected):
    steps = {"enhance": ("enhance",), "sell": ("sell",),
             "enhance_then_sell": ("enhance", "sell")}.get(selected)
    if not steps:
        raise ValueError("无法确定仓满后的操作。请重新选择「终章」中的「从者背包满时」。")
    return steps


def cleanup_options(step, node_data):
    if step not in ("enhance", "sell"):
        raise ValueError("未知仓满处理方式")
    if step == "enhance":
        entry, end = "执行强化从者", "强化从者完成"
        attach = node_data(entry)["attach"]
        if not attach.get("servant_id"):
            raise ValueError("未选择要强化的从者。请在「终章」的「从者背包满时」下选择从者，再重试。")
        level = str(attach.get("target_level", "")).strip()
        if not level.isdecimal() or not 1 <= int(level) <= 120:
            raise ValueError("无法确定强化到多少级。请在「终章」的「目标等级」中填写 1 到 120 的整数后重试。")
        # 单独强化任务允许跳过失败项；仓满时不能把跳过当作强化完成。
        params = {"tidy_giftbox": False, "use_current_servant": False}
        label = "强化从者"
    else:
        entry, end = "执行整理礼物盒", "整理礼物盒完成"
        attach = node_data(entry)["attach"]
        if not any(attach.get(f"sell{star}") is True for star in (3, 4, 5)):
            raise ValueError("未选择要贩卖的狗粮。请在「终章」的「从者背包满时」下开启至少一个贩卖星级。")
        # 整理礼物盒默认一键领取。只复用灵基变还，不领取新卡、不抽奖。
        params = {"lottery": False, "single_batch": True}
        params.update({f"{key}{star}": False for key in ("one_key", "keep") for star in (3, 4, 5)})
        label = "贩卖狗粮"
    return entry, end, params, label
