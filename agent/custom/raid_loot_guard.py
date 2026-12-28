"""CN raid settlement. Verify the live held QP amount before one Next click."""
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
import os
from pathlib import Path
import threading
import time

import cv2
import numpy as np
from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction
from maa.pipeline import JOCR, JTemplateMatch

from battle.perception.raid_qp import CONFIRMED_SCORE, MIN_SCORE, read_loot
from battle.runtime import run_policy
from battle.runtime.progress import publish
from fresh_frame import capture
from modules.events import guards
from modules.events.guards import ACTION, LIMIT, NODES, ROI, require as _require
import mfaalog
from resource_package import resolve_resource_package


ROOT = Path(__file__).resolve().parents[2]
_STOPS = OrderedDict()
_STOP_LOCK = threading.Lock()


def pop_stop(root):
    """Consume the inner guard's stop once, even when Maa reports task success."""
    with _STOP_LOCK:
        return _STOPS.pop(root, None)


def _record_stop(root, receipt):
    with _STOP_LOCK:
        _STOPS[root] = receipt
        _STOPS.move_to_end(root)
        if len(_STOPS) > 64:
            _STOPS.popitem(last=False)


def overrides():
    """Merge last, on both settlement paths. Keep the existing success routes."""
    return {name: {"action": {"type": "Custom", "param": {"custom_action": ACTION}},
                   "repeat": 1, "on_error": []} for name in NODES}


def _capture(context, folder, filename):
    _require(not context.tasker.stopping, "任务已停止")
    frame = capture(context.tasker.controller)
    _require(isinstance(frame, np.ndarray) and frame.shape == (720, 1280, 3)
             and frame.dtype == np.uint8, "战利品画面缺失或分辨率异常")
    image = frame.copy()
    ok, data = cv2.imencode(".png", image)
    _require(ok, "结算图编码失败")
    with (folder / filename).open("xb") as stream:
        _require(stream.write(data) == data.nbytes, "结算图保存不完整")
    return image


def _box(box):
    return guards.next_box(box, ROI)


def _read(context, image):
    button = context.run_recognition_direct("TemplateMatch", JTemplateMatch(
        template=["battle/下一步.png"], roi=ROI, threshold=[.90]), image)
    _require(button and button.hit and len(button.filtered_results) == 1, "未确认唯一下一步按钮")
    box = _box(button.box)

    def ocr(roi, line):
        result = context.run_recognition_direct("OCR", JOCR(roi=roi, only_rec=line, threshold=.5), image)
        return (result.all_results or []) if result else []

    return guards.loot_reading(read_loot(ocr), box, confirmed=CONFIRMED_SCORE, minimum=MIN_SCORE)


def _drop_goal(policy, frames):
    """Preserve the per-project visible-drop stop when replacing tactical_loot."""
    if not policy:
        return False
    policy.verify()
    if not policy.drop_goals:
        return False
    from battle.perception.tactical import template
    icons = {key: template("drops", key) for key in policy.drop_goals}
    first, second = (run_policy.count_icons(image, icons) for image in frames)
    _require(first == second, "两次掉落图标数量不符")
    policy.observe(second)
    return policy.reached


@AgentServer.custom_action(ACTION)
class RaidLootGuard(CustomAction):
    """One attempt per verified balance per job. Refusals cannot fall through to a default click."""

    def __init__(self):
        super().__init__()
        self._seen = OrderedDict()
        self._lock = threading.Lock()

    def _remember(self, job, balance):
        with self._lock:
            guards.verify_balance(balance, self._seen.get(job), limit=LIMIT)
            self._seen[job] = balance
            self._seen.move_to_end(job)
            if len(self._seen) > 64:
                self._seen.popitem(last=False)

    def run(self, context, argv):
        reason = "raid_qp_unconfirmed"
        job = None
        balance = gain = None
        evidence = None
        try:
            job = context.get_task_job().job_id
            _require(type(job) is int and job > 0, "未确认任务编号")
            _require(argv.node_name in NODES and resolve_resource_package(context, caller="量子检查") == "cn",
                     "仅限国服原生结算节点")
            original = _box(argv.box)
            folder = ROOT / "debug/raid-loot"
            _require(folder.resolve() == folder, "核验图目录越界")
            folder.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
            evidence = f"raid_qp_{stamp}_task{job}"
            frames = []
            for i in (1, 2):
                time.sleep(.20)
                frames.append(_capture(context, folder, f"{evidence}_{i}.png"))
            sampled = time.monotonic()
            _require(not np.array_equal(*frames), "两帧像素完全相同，无法排除缓存")
            (first, score1), (second, score2) = (_read(context, image) for image in frames)
            strong_index = guards.recheck_index(first, second, original, score1, score2, confirmed=CONFIRMED_SCORE)
            if strong_index is not None:
                scores = f"{score1:.5f}/{score2:.5f}"
                mfaalog.info(f"[量子检查] 增量一致但置信度不足 {scores}，补拍一次")
                time.sleep(.20)
                extra = _capture(context, folder, f"{evidence}_3.png")
                sampled = time.monotonic()
                _require(not any(np.array_equal(extra, old) for old in frames), "量子复核帧重复")
                third, score3 = _read(context, extra)
                guards.verify_extra(second, third, score3, confirmed=CONFIRMED_SCORE)
                frames = [frames[strong_index], extra]
            balance, gain, (x, y, w, h) = second
            mfaalog.info(f"[量子检查] 双帧持有 {balance}，本场获得 {gain}，核验图前缀 debug/raid-loot/{evidence}")
            entry = context.get_node_data("原生自动战斗_多次入口") or {}
            opts = entry.get("attach") or {}
            overflow = guards.overflow_allowed(opts)
            mfaalog.info(f"[量子检查] 本批允许溢出={overflow}")
            if balance >= LIMIT and not overflow:
                reason = "raid_qp_limit"
                raise ValueError("持有量子已达到 98 亿")
            if _drop_goal(run_policy.ACTIVE.get(job), frames):
                reason = "drop_goal"
                raise ValueError("本场达到掉落目标")
            # Reserve before posting. Do not retry a click with a lost acknowledgment.
            self._remember(job, balance)
            publish(raidQP=balance, raidQPGain=gain, raidQPEvidence=evidence)
            _require(not context.tasker.stopping and time.monotonic()-sampled < 5, "已停止或结算画面过期")
            reason = "raid_qp_click_unconfirmed"
            ok = context.tasker.controller.post_click(x+w//2, y+h//2).wait().succeeded
            _require(ok, "下一步点击结果不明，不重试")
            return CustomAction.RunResult(success=True)
        except Exception as exc:
            # A failed action must never be routed to a blind fallback or a retry.
            # Do not wait for the tasker's own stop while executing this callback.
            receipt = dict(stopReason=reason, raidQP=balance, raidQPGain=gain, raidQPEvidence=evidence)
            if type(job) is int and job > 0:
                self._remember(job, LIMIT)  # A repeated callback must not advance a failed task.
                _record_stop(job, receipt)
            try:
                publish(**receipt)
                mfaalog.error(f"[量子检查] {reason}，{exc}，停止周回。核验图前缀 {evidence}")
            finally:
                try:
                    # 原生周回由外层领取回执并结束。回调内 post_stop 会让客户端
                    # 在子任务尚未返回时断开 Agent，丢失终态。独立调用仍主动停止。
                    managed = job in run_policy.ACTIVE and os.environ.get("MAAFGO_PROGRESS_DIR")
                    if not managed and not context.tasker.stopping:
                        context.tasker.post_stop()
                except Exception as stop_error:
                    mfaalog.error(f"[量子检查] 未确认停止请求，拒绝进入下一节点：{stop_error}")
            return CustomAction.RunResult(success=False)
