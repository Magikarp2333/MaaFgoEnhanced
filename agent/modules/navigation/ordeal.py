"""白纸化地球的关卡来源、图鉴路线和地图失败后的重试边界。"""
from dataclasses import dataclass
import re
import unicodedata


@dataclass
class MapBattleAttempt:
    started: bool = False
    bbc_idle: bool = True

    def fallback_blocker(self, quest, at_prebattle):
        """开战或 BBC 的停止状态未确认时，不再读取战前页面或重新进本。"""
        if self.started:
            return f"「{quest}」开战后中断。请查看上方报错和当前游戏画面，处理后再重试。"
        if not self.bbc_idle:
            return "未能确认 BBC 已停止，无法切换进图方式。请先在 BBC 中停止任务，再重试。"
        if not at_prebattle():
            return f"「{quest}」报错后无法确认游戏仍处于战前界面。请查看当前游戏画面，返回主界面后重试。"
        return None

    def can_finish_bbc(self, at_prebattle):
        return self.bbc_idle and (self.started or not at_prebattle())


def normalized(text):
    # OCR can confuse voicing marks and the visually similar カ/力. The map
    # independently verifies the selected quest's title template before opening it.
    normalized = unicodedata.normalize("NFKD", text)
    return re.sub(r"[^\w]", "", normalized).replace("カ", "力")


def source_label(lines):
    """同一个地球图标旁的标题可能换行，按行带和横坐标还原。"""
    return "".join(text for x, y, text in sorted(lines, key=lambda row: (row[1] // 12, row[0])))


def catalog_overrides(config):
    quest = config["quest"]
    return {
        "OrdealCall-图鉴-道具图标": {"template": f"ordealcall/catalog/{config['item']}.png"},
        "OrdealCall-图鉴-点关卡": {"template": f"ordealcall/{quest}.png"},
    }


def catalog_stages(config, overrides):
    quest = config["quest"]
    item_name = config["item_name"]
    return [
        ("OrdealCall-图鉴-打开道具列表", {},
         f"未能打开所持道具列表，无法查找「{quest}」的掉落道具。请回到主界面重试，或将「进图方式」改为「从地图进本」。"),
        ("OrdealCall-图鉴-找道具", overrides,
         f"所持道具列表里未找到「{item_name}」，无法从图鉴进入「{quest}」。请确认持有该道具，或将「进图方式」改为「从地图进本」。"),
        ("OrdealCall-图鉴-找获取途径", {},
         f"「{item_name}」的获取途径中未找到可进入的「{quest}」。请确认关卡已解锁，或将「进图方式」改为「从地图进本」。"),
    ]


def quest_entry(config):
    return "OrdealCall-图鉴-星光之砂进关卡" if config.get("source_opens_map") else "OrdealCall-图鉴-进关卡"
