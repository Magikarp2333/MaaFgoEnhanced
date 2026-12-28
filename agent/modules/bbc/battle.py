"""BBC startup, popup and outcome rules. Never send commands or start processes."""
from dataclasses import dataclass
from enum import Enum, IntEnum, auto


class BattleType(IntEnum):
    """战斗类型枚举，对应 BBC BATTLE_TYPE 索引。"""
    CONTINUOUS = 0
    TOWER_AUTO_SEQUENCE = 1
    TOWER_AUTO_AI = 2
    INTERLUDE = 3
    FREE_QUEST = 4
    MAIN_LIKE = 5
    MAIN_STORY = 6


class InvalidBattleOptions(ValueError):
    """Invalid node configuration, before a connection or a listener is created."""


@dataclass(frozen=True)
class BattleOptions:
    team_config: str
    run_count: int
    apple_type: str
    battle_type: BattleType
    support_order_mismatch: bool
    team_config_error: bool

    @classmethod
    def parse(cls, attach):
        team = attach.get("bbc_team_config", "")
        count = attach.get("run_count")
        apple = attach.get("apple_type")
        mode = attach.get("battle_type", 0)
        try:
            kind = BattleType(mode)
        except ValueError as exc:
            raise InvalidBattleOptions(f"无效的战斗类型: {mode} (有效范围: 0-6)") from exc
        if not team or count is None or apple is None:
            raise InvalidBattleOptions(f"参数不完整: team={team}, count={count}, apple={apple}")
        return cls(team, int(count), apple, kind, attach.get("support_order_mismatch", False),
                   attach.get("team_config_error", False))


@dataclass(frozen=True)
class Attempts:
    battles: int
    starts: int


def attempts(*, mixed_map: bool) -> Attempts:
    """混合进本只试一次，不能由 BBC 重试或重启后丢失开战证据。"""
    return Attempts(1, 1) if mixed_map else Attempts(2, 3)


def start_conflict(result, *, mixed_map: bool) -> bool:
    return mixed_map and bool(result.get("device_running") or result.get("start_method") == "already_running")


@dataclass(frozen=True)
class Startup:
    confirmed: bool = False
    error: str = ""


def startup(status) -> Startup:
    """Only a running battle confirms a successful start. An idle label proves nothing."""
    if status.get("battle_running"):
        return Startup(confirmed=True)
    if status.get("device_running"):
        return Startup(error=f"BBC设备正在执行其他任务: {status.get('task_name', '')}")
    if status.get("start_error"):
        return Startup(error=f"BBC启动回调失败: {status['start_error']}")
    return Startup()


class PopupKind(Enum):
    DISCLAIMER = auto()
    SUPPORT = auto()
    TEAM = auto()
    NO_BATTLE = auto()
    CRASH = auto()
    COMPLETE = auto()
    NOTICE = auto()
    UNKNOWN = auto()


@dataclass(frozen=True)
class Popup:
    kind: PopupKind
    title: str
    message: str
    popup_id: str
    reply: bool = False

    def apply(self, state):
        """Apply only after any required reply. Keep script completion separate from a game error."""
        if self.kind is PopupKind.DISCLAIMER:
            return False
        if self.kind in (PopupKind.SUPPORT, PopupKind.TEAM) and self.reply:
            state.update(popup_title="", popup_message="")
            return False
        if self.kind is PopupKind.NO_BATTLE:
            state["battle_failure"] = (
                "BBC 未识别到助战选择、队伍编辑、战斗加载或战斗界面，无法开始战斗。"
                "请确认游戏已进入目标副本，在助战选择页运行【直接战斗】。"
            )
            state["finished"] = True
        elif self.kind is PopupKind.CRASH:
            state.update(finished=True, popup_title="游戏异常", popup_message=self.message, need_restart=True)
        elif self.kind is PopupKind.COMPLETE:
            state["finished"] = True
        else:
            state.update(finished=True, popup_title=self.title, popup_message=self.message)
        return True


def claim_popup(msg, state, support_order_mismatch, team_config_error) -> Popup | None:
    """Callback and queue share one per-battle set of already handled popup IDs."""
    if msg.get("event") not in (None, "popup_show"):
        return None
    title = msg.get("popup_title", "")
    message = msg.get("popup_message", "")
    popup_id = msg.get("popup_id", "")
    if not title and not message:
        return None
    if popup_id:
        handled = state.setdefault("handled_popup_ids", set())
        if popup_id in handled:
            return None
        handled.add(popup_id)

    if "免责声明" in title or "免责声明" in message:
        kind = PopupKind.DISCLAIMER
    elif "助战排序不符合" in title:
        return Popup(PopupKind.SUPPORT, title, message, popup_id, support_order_mismatch)
    elif "队伍配置错误" in title:
        return Popup(PopupKind.TEAM, title, message, popup_id, team_config_error)
    elif "脚本停止" in title:
        # “页面0任务结束”也可能是根本没进本。保留现场，不自动重启。
        if "未检测到刷本阶段" in message:
            kind = PopupKind.NO_BATTLE
        elif any(word in message for word in ("疑似游戏已闪退", "疑似模拟器崩溃", "高速接口获取截图失败")):
            kind = PopupKind.CRASH
        else:
            kind = PopupKind.COMPLETE
    elif any(word in title for word in ("正在结束任务", "其他任务运行中")):
        kind = PopupKind.NOTICE
    else:
        kind = PopupKind.UNKNOWN
    return Popup(kind, title, message, popup_id)


def outcome(state, title, message):
    """Preserve the restart flag for explicit failures and the stricter Ordeal Call route."""
    if state.get("battle_failure"):
        return {"success": False, "error": state["battle_failure"]}
    if state.get("need_restart") or title == "错误" or "错误" in (message or ""):
        return {"success": False, "error": f"{title}: {message}".replace("\r", "").replace("\n", "；"),
                "need_restart": True}
    if state.get("ordeal_route") and (title or message):
        return {"success": False, "error": f"{title}: {message}" if title else message}
    return {"success": True, "need_restart": state.get("need_restart", False)}


def support_error(nodes) -> bool:
    for node in nodes:
        if node.completed and node.name in ("有助战错误", "无助战错误"):
            return node.name == "有助战错误"
    return False
