"""Bounded native event jobs. Only local per-event templates can trigger an operation."""
import time

import cv2
from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction

from modules.events import EventPlan, EventState, MODES, Step, cell, mine_target
from battle.core.tactics import require
from battle.perception.tactical import template
from battle.runtime.progress import publish, wait_if_paused
from core.storage import ProjectError as EditorError
import mfaalog


def locate(frame, icon, rect=None):
    x, y, w, h = rect or (0, 0, 1280, 720)
    ih, iw = icon.shape[:2]
    require(6 <= ih <= h and 6 <= iw <= w, "活动图标尺寸超出识别区域")
    result = cv2.matchTemplate(frame[y:y+h, x:x+w], icon, cv2.TM_CCOEFF_NORMED)
    _, confidence, _, (dx, dy) = cv2.minMaxLoc(result)
    if confidence >= .93:
        return x + dx + iw//2, y + dy + ih//2


def mine(frame, items, bonuses, lookup, probe=False):
    return mine_target(frame, items, bonuses, lookup, probe, locate=locate)


class Event(EventState):
    def __init__(self, mode, settings):
        super().__init__(mode, settings)
        self.lookup = lambda name: template("events/" + mode, name)
        if "project" in settings:
            from battle_editor.storage import BattleStorage
            from battle.runtime.run_policy import ROOT
            self.project = BattleStorage(ROOT).read_battle(settings["project"])
        else:
            self.project = None

    def scan(self, frame):
        def hit(name):
            return locate(frame, self.lookup(name))

        return self.next_step(hit, lambda: mine(frame, self.items, self.bonuses, self.lookup,
                                               self.config.get("probe")))

    def fight(self, context):
        from auto_battle_repeat_action import _build_battle_override, _reset_hit_counts, _parse_reset_hit_nodes
        _reset_hit_counts(context, _parse_reset_hit_nodes({}))
        params = {"chaldea_share": self.project["data"]} if self.project else {}
        override = _build_battle_override(params)
        override.setdefault("原生自动战斗入口", {}).update(next=[], on_error=[])
        for node in ("原生自动战斗入口", "结束战斗_不回主界面"):
            require(not context.tasker.stopping, "任务已停止")
            detail = context.run_task(node, pipeline_override=override)
            require(detail and detail.status.succeeded, f"{node} 执行失败")

    def run(self, context):
        controller = context.tasker.controller
        previous = last = None
        deadline = time.monotonic() + 45
        # A recurring dialog must not turn into an unbounded click loop.
        available = self.action_budget
        while not context.tasker.stopping and time.monotonic() < deadline:
            if wait_if_paused(context.tasker):
                previous = None
                deadline = time.monotonic() + 45
                continue
            if self.completed >= self.limit:
                return "limit"
            time.sleep(.28)
            image = controller.post_screencap().wait().get()
            require(image is not None and image.shape[:2] == (720, 1280), "活动需要 1280×720 画面")
            step = self.scan(image)
            if not step or step != previous or step == last:
                previous = step
                continue
            if step.terminal:
                return step.name
            require(available > 0 and not context.tasker.stopping, "活动动作已停止或超限")
            available -= 1
            if step.name == "fight":
                self.fight(context)
            elif step.point:
                require(controller.post_click(*step.point).wait().succeeded, "活动点击失败")
            self.advance(step)
            publish(event=self.mode, completed=self.completed, stage=self.stage, resets=self.resets)
            previous, last = None, step
            deadline = time.monotonic() + 45
        raise ValueError(f"活动中止或未确认下一画面 {self.mode}/{self.stage}")


@AgentServer.custom_action("native_event")
class NativeEvent(CustomAction):
    def run(self, context, argv):
        try:
            event = Event(MODES[argv.node_name], context.get_node_data(argv.node_name).get("attach", {}))
            reason = event.run(context)
            publish(event=event.mode, completed=event.completed, stopReason=reason)
            mfaalog.progress(f"活动 {event.mode} 已完成 {event.completed} 次，停止原因 {reason}")
            return CustomAction.RunResult(success=True)
        except (ValueError, OSError, RuntimeError, KeyError, cv2.error, EditorError) as exc:
            publish(stopReason="event_error", message=str(exc)[:256])
            mfaalog.error(f"活动停止 {exc}")
            return CustomAction.RunResult(success=False)
