"""Validated options for main story, free quests and independent Chaldea Gate runs."""
from dataclasses import dataclass


@dataclass(frozen=True)
class StoryOptions:
    limit: int
    mode: str
    timeout: int
    auto_handle_restrictions: bool
    use_spirit_stone: bool
    retry_without_spirit_stone: bool
    defeat_retry_limit: int

    @classmethod
    def parse(cls, config):
        limit = int(config.get("quest_limit", 10))
        mode = config.get("battle_mode", "native")
        timeout = int(config.get("transition_timeout", 120))
        if not 1 <= limit <= 999 or mode not in ("native", "bbc") or not 10 <= timeout <= 600:
            raise ValueError("主线参数无效")
        retry = config.get("retry_without_spirit_stone", False) is True
        attempts = config.get("defeat_retry_limit", 3)
        if retry and (type(attempts) is not int or not 1 <= attempts <= 9):
            raise ValueError("战败重进次数无法读取。请将“战败重进次数上限”设为1至9后重试。")
        return cls(limit, mode, timeout, mode == "native" and config.get("auto_handle_restrictions", True) is True,
                   config.get("use_spirit_stone", False) is True, retry, attempts)


def gate_defaults():
    """Return fresh overrides so main-story spending and retry settings cannot leak into a gate quest."""
    return {"主线-配置": {"attach": {
        "quest_limit": 999, "battle_mode": "native", "transition_timeout": 120,
        "use_spirit_stone": False, "retry_without_spirit_stone": False,
    }}}


def gate_limits(config, label):
    limit = config.get("quest_limit", 999)
    timeout = config.get("transition_timeout", 120)
    if type(limit) is not int or not 1 <= limit <= 999:
        raise ValueError(f"挑战次数无法读取，无法开始{label}任务。请将“挑战次数上限”设为1至999后重试。")
    if type(timeout) is not int or not 10 <= timeout <= 600:
        raise ValueError(f"{label}界面等待时间无法读取。请恢复任务默认设置后重试。")
    return limit, timeout


def free_limits(config):
    limit = int(config.get("battle_limit", 999))
    timeout = int(config.get("transition_timeout", 120))
    mode = config.get("battle_mode", "native")
    horizontal_repeat = int(config.get("map_horizontal_repeat", 2))
    if not 1 <= limit <= 999 or not 10 <= timeout <= 600 or mode not in ("native", "bbc"):
        raise ValueError("Free 本参数无效")
    if not 1 <= horizontal_repeat <= 4:
        raise ValueError("Free 本地图横向步数无效")
    return limit, timeout, mode, horizontal_repeat
