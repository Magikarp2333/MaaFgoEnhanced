"""One setup per native task. Never retain a Maa context, controller or frame between battles."""
from dataclasses import dataclass
import time

import mfaalog

from ..core.enums import Scene
from ..perception import battle_settings as read
from ..perception.config import card_region
from .recovery import confirmation_panel


class BattleSettingsError(RuntimeError):
    """The last input could not be verified. Do not fall back to another battle plan."""


_SKILL = "技能使用确认"
_FADE = "缩短敌人消失时间"
_POINTS = {_SKILL: (898, 380), _FADE: (898, 448)}


def _hit(rt, node, image):
    result = rt.ctx.run_recognition(node, image)
    return bool(result and result.hit)


def _click(rt, point):
    if rt.ctx.tasker.stopping or not rt.controller.post_click(*point).wait().succeeded:
        raise BattleSettingsError("点击被中止或未执行")


def _wait(rt, check):
    for _ in range(5):
        if rt.ctx.tasker.stopping:
            raise BattleSettingsError("任务已停止")
        time.sleep(.19)
        image = rt._fresh_battle_frame()
        if check(image):
            return image
    return None


def _main(rt, image):
    frame = read.battle_frame(image)
    # The Attack template alone is visible through translucent overlays.
    return (frame is not None and not confirmation_panel(frame)
            and (frame[182:232, 1170:1220].min(axis=2) > 185).sum() > 80
            and _hit(rt, "战斗_主界面", image) and _hit(rt, "战斗设置-菜单按钮", image)
            and not _hit(rt, "战斗_技能返回_覆盖层", image))


def _menu(rt, image):
    return read.menu_close(read.battle_frame(image)) and _hit(rt, "战斗设置-菜单标题", image)


def _setting(rt, image, label):
    if _hit(rt, "战斗设置-" + label, image):
        return read.switch(read.battle_frame(image), _POINTS[label])
    return None


def _configure_from_main(rt, *, recovery=False):
    """After _main succeeds, change settings and verify the return to battle."""
    _click(rt, (1195, 207))
    panel = _wait(rt, lambda frame: _menu(rt, frame))
    if panel is None:
        raise BattleSettingsError("未确认战斗菜单，未操作开关")
    # The tap animation on the first switch can cover the one directly below
    # it. Read both from the untouched menu, then verify each change separately.
    targets = {_SKILL: False}
    if not recovery:
        targets[_FADE] = True
    initial = {label: _setting(rt, panel, label) for label in targets}
    changed = False
    for label, desired in targets.items():
        current = initial[label]
        if current is None:
            mfaalog.warning(f"[战斗设置] 无法辨认「{label}」，保留原设置。")
            continue
        if current == desired:
            continue
        _click(rt, _POINTS[label])
        panel = _wait(rt, lambda frame: _menu(rt, frame) and _setting(rt, frame, label) == desired)
        if panel is None:
            raise BattleSettingsError(f"未确认「{label}」已切换，不再点击")
        mfaalog.info(f"[战斗设置] 已{'开启' if desired else '关闭'}「{label}」")
        if label == _SKILL:
            changed = True
    _click(rt, (1176, 111))
    main = _wait(rt, lambda frame: _main(rt, frame))
    if main is None:
        raise BattleSettingsError("关闭战斗菜单后未能确认攻击界面")
    return main, changed


@dataclass
class BattleSettings:
    reminded: bool = False
    menu_checked: bool = False
    speed_checked: bool = False
    recovery_used: bool = False

    def prepare(self, rt, scene, image):
        """Only check a control on its own screen, before any skill or card input."""
        if scene is Scene.MAIN_BATTLE and not self.menu_checked:
            self.menu_checked = True
            if card_region(rt.ctx) == "CN":
                if _main(rt, image):
                    _configure_from_main(rt)
                else:
                    mfaalog.warning("[战斗设置] 未确认国服战斗菜单入口，未点击。请检查技能使用确认和缩短敌人消失时间。")
        elif scene is Scene.COMMAND_SELECTION and not self.speed_checked:
            self.speed_checked = True
            speed = read.speed(read.battle_frame(image))
            if speed is None:
                mfaalog.warning("[战斗设置] 未辨认战斗速度箭头，保留当前速度。")
            elif speed == 1:
                _click(rt, (1136, 61))
                if _wait(rt, lambda f: read.speed(read.battle_frame(f)) == 2
                         and _hit(rt, "战斗_选卡场景", f)) is None:
                    raise BattleSettingsError("未确认切换为二倍速，不再点击")
                mfaalog.info("[战斗设置] 已确认二倍速")

    def recover_confirmation(self, rt, *, cancelled):
        # The skill-use title also appears on cooldown. Only an actual ON → OFF
        # transition after cancellation can authorize one retry of the same skill.
        if self.recovery_used or card_region(rt.ctx) != "CN" or rt.ctx.tasker.stopping:
            return None
        image = rt._fresh_battle_frame()
        # The pipeline may have tapped the X without actually dismissing the dialog.
        if not cancelled or not _main(rt, image):
            detail = rt.ctx.run_recognition("战斗设置-确认弹窗", image)
            if not detail or not detail.hit or not detail.box:
                return None
            x, y, w, h = detail.box
            point = (x + w // 2, y + h // 2)
            if not (294 <= point[0] < 588 and 350 <= point[1] < 569):
                return None
            _click(rt, point)
            image = _wait(rt, lambda frame: _main(rt, frame))
            if image is None:
                raise BattleSettingsError("取消技能确认后未返回战斗界面")
        self.recovery_used = True
        self.menu_checked = True
        main, changed = _configure_from_main(rt, recovery=True)
        return main if changed else None
