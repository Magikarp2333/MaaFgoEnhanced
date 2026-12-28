"""Optional CN NP/heal seals. No revive, no premium-currency confirmation."""
import time

from .coords import SKILL_TARGET_ALLY
from ..core.tactics import require
from ..perception.tactical import ocr
from ..runtime.run_policy import ACTIVE
from ..core.enums import Scene


def cast(runtime, kind, target, state):
    ctx = runtime.ctx
    policy = ACTIVE.get(ctx.get_task_job().job_id)
    require(policy and policy.spent["seal"] < policy.seals, "本地作业未授权令咒或已达到上限")
    require(kind in ("np", "heal") and target in (1, 2, 3) and state.scene is Scene.MAIN_BATTLE
            and {s.slot for s in state.servants} == {1, 2, 3}, "令咒需要三名前排及明确目标")
    name = "宝具解放" if kind == "np" else "灵基修复"

    def click(point):
        require(not ctx.tasker.stopping and runtime.executor._click(point), "令咒操作中止")

    def confirm(*checks):
        for _ in range(10):
            if ctx.tasker.stopping:
                break
            time.sleep(.22)
            image = runtime.controller.post_screencap().wait().get()
            if image is not None and all(ocr(ctx, image, roi, text) for roi, text in checks):
                return
        raise ValueError(f"未确认令咒界面 {name}")

    click((1060, 82))
    y = 344 if kind == "np" else 524
    confirm(((275, y-56, 735, 115), name))
    click((630, y))
    confirm(((235, 100, 810, 311), name), ((643, 375, 380, 116), "决定|确定|确认"))
    policy.reserve("seal", policy.seals)
    click((792, 430))
    confirm(((230, 60, 830, 310), "选择.*从者|选择.*对象|请选择.*目标"))
    click(SKILL_TARGET_ALLY[target])
    require(runtime._wait_until((Scene.MAIN_BATTLE,), 12.), "令咒结果未确认，不重试")
