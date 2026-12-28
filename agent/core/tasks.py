"""Shared project-task allowlist. Every task declares its baseline risk independent of display order."""
from types import MappingProxyType


BATTLE = ("ap", "进入战斗可能消耗 AP、出战次数并修改队伍")
INVENTORY = ("inventory", "调整筛选排序或写入本地库存")
# Option-specific risks and host actions are validated by the project compiler.
TASK_RISKS = MappingProxyType({
    "登录": ("login", "启动游戏并登录所选渠道"),
    "返回主界面": None,
    "地图导航": None,
    "启动bbc": None,
    "关闭bbc": None,
    "种树": ("sapling", "消耗 AP 和青铜树苗"),
    "日常战斗": BATTLE,
    "关闭游戏": ("closeGame", "关闭绑定设备上的游戏"),
    "截图": ("screenshot", "在当前安装的 debug/screencap 保存截图"),
    "冠位戴冠战": BATTLE,
    "迦勒底之门": BATTLE,
    "直接bbc战斗": BATTLE,
    "自动推主线（beta）": BATTLE,
    "自动主线物语": BATTLE,
    "自动幕间副本": BATTLE,
    "挑战强化本": BATTLE,
    "自动清free本": BATTLE,
    "大活动": BATTLE,
    "小活动": BATTLE,
    "终章": BATTLE,
    "每日1石": ("paidSummon", "可能依次消耗多个卡池的付费圣晶石"),
    "免费友情10连": ("summon", "使用每日免费友情召唤"),
    "常驻每日1抽": ("summon", "执行常驻每日抽取，核对卡池与费用"),
    "自动抽护符": ("ticket", "在当前卡池消耗指定数量的呼符"),
    "技能升级": ("skills", "在技能强化页手动选人。可能消耗材料、QP 和传承结晶"),
    "被动升级": ("append", "在追加技能页手动选人。可能消耗硬币、材料、QP 和传承结晶"),
    "整理礼物盒": ("gift", "领取礼物或整理库存"),
    "素材兑换": ("exchange", "从活动报酬页开始，按列表兑换全部可换的有限道具"),
    "强化从者": ("enhance", "消耗狗粮、QP 和突破素材"),
    "搓丸子": ("enhance", "消耗概念礼装和 QP"),
    "Chaldea 自动编队": ("formation", "修改游戏编队和礼装"),
    "自动补齐从者礼装（按照羁绊最大化）": ("formation", "修改当前队伍与羁绊礼装"),
    "数据导入": INVENTORY,
    "构建个人从者礼装库": INVENTORY,
    "国服Box练度扫描": INVENTORY,
    "芥雏子学姐连续代打": BATTLE,
    "地狱的试炼": BATTLE,
    "BBC 配置转 Chaldea 本地队伍": ("convert", "在当前安装目录写入转换结果"),
    "打开编队与战斗编辑器": ("editor", "打开当前安装的本地编辑器"),
})
TASKS = tuple(TASK_RISKS)
SENSITIVE = {"paidSummon", "ticket", "summon", "quartz", "flame", "sell", "enhance", "exchange",
             "skills", "append", "spirit", "power", "launch", "killProc", "notify", "bbc", "closeGame",
             "apples", "teapot", "seals", "recovery", "storm", "convert", "sapling"}
