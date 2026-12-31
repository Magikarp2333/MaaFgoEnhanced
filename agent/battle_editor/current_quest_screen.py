"""Read one fresh frame from the bound, idle device without starting a game task."""
from pathlib import Path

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
