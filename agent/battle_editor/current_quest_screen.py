"""Read one fresh frame from the bound, idle device without starting a game task."""
from pathlib import Path
from time import monotonic

from .instance_lock import acquire
from .storage import program_root

if __package__ and __package__.endswith(".battle_editor"):
    from ..core.device import capture
    from ..modules.farm import quest_screen
else:
    from core.device import capture
    from modules.farm import quest_screen


def inspect_quest_frame(image, *, project_root):
    return quest_screen.inspect_quest_frame(image, project_root=program_root(Path(project_root).resolve()))


def _scope(runner):
    from .box_accounts import current
    home, account = current(runner.root)
    return (home, (account or {}).get("tag"), runner.layer, getattr(runner, "device", None),
            getattr(runner, "window", None))


def remember_limits(runner, frame, result):
    """Store only small numeric observations on this instance, never the frame or OCR text."""
    from .farm.routes import cn_day
    scope = _scope(runner)
    now = monotonic()
    observed = dict(frame.get("screenLimits", {}))
    if "masterLevel" in observed and "costMax" not in observed:
        from .farm.login import master_cost
        if (cost := master_cost({"lv": observed["masterLevel"]})) is not None:
            observed["costMax"] = cost
    if frame["screen"] in ("detail", "confirm"):
        runner.farm_price = None
        if result.get("status") == "matched":
            price = quest_screen.read_limits(frame["lines"]).get("apCost")
            if price and price == result.get("ap"):
                observed["apCost"] = price
                runner.farm_price = (scope, now, cn_day(), result["questId"], result["phase"],
                                     result.get("catalogAP", price), price)
    if "costMax" in observed:
        if "costUsed" in observed:
            runner.farm_cost = (scope, now, observed["costMax"])
        else:
            runner.farm_level_cost = (scope, now, observed["costMax"])
    if "apCurrent" in observed:
        runner.farm_energy = (scope, now, observed["apCurrent"])
    return observed


def recent_limits(runner, stage=None):
    """Revalidate the binding and freshness, including the quest and price at preview."""
    from .farm.routes import cn_day
    scope, now = _scope(runner), monotonic()
    result = {}
    for attr, key, lifetime in (("farm_level_cost", "costMax", 600), ("farm_cost", "costMax", 600),
                                ("farm_energy", "apCurrent", 60)):
        replay = getattr(runner, attr, None)
        if isinstance(replay, tuple) and replay[0] == scope and 0 <= now - replay[1] < lifetime:
            result[key] = replay[2]
    price = getattr(runner, "farm_price", None)
    if (stage and isinstance(price, tuple) and price[0] == scope and 0 <= now - price[1] < 300
            and price[2:6] == (cn_day(), stage["questId"], stage["phase"], stage["ap"])):
        result["apCost"] = price[6]
    return result


def capture_quest_screen(runner):
    """Use the bound device and the same native ownership checks as battle_probe."""
    if runner.layer != "cn":
        raise ValueError("当前关卡识别仅支持国服。")
    if not runner.configured:
        raise ValueError("请先绑定游戏设备。")
    with runner.lock:
        if runner.thread and runner.thread.is_alive():
            raise ValueError("任务运行中，请等设备空闲后再识别关卡。")
        with acquire(runner.root, runner.device, runner.window):
            from maa.toolkit import Toolkit
            Toolkit.init_option(runner.root)
            controller = runner.checked_controller()
            if not controller.post_connection().wait().succeeded:
                raise RuntimeError("无法连接当前实例的游戏设备。")
            return inspect_quest_frame(capture(controller), project_root=runner.root)
