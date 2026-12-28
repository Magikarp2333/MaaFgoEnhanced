"""Opt-in CN gate between party confirmation and entry. Never cache a previous support."""
import hashlib
from pathlib import Path
import time

import cv2
import numpy as np
from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction

import mfaalog
from bond_rotation_inspect import _step, detail_press
from formation_action import (AutoFormationFromChaldea, FormationCalibration,
                              FormationIdentityReader, _hidden_servant_slots)
from resource_package import resolve_resource_package
from modules.events import guards

ROOT = Path(__file__).resolve().parents[2]
# Bind this local reference layout to the reviewed 720p Merlin A+ level 10
# screenshot. Never accept a replacement screenshot of an unenhanced skill.
REFERENCE_SHA256 = "0045c38aa8a64bd82a68997ecfcac4a08860bc74c12115141fcf1cbdf965ecce"


def _require(ok, reason):
    guards.require(ok, reason)


def upgraded_marker(frame, left, top):
    """Prefilter only. Never substitute the small list arrow for the full detail check."""
    if not isinstance(frame, np.ndarray) or frame.shape != (720, 1280, 3):
        return False
    x, y = int(left)+870, int(top)+160
    if min(x, y) < 0 or x+10 > 1280 or y+11 > 720:
        return False
    b, g, r = cv2.split(frame[y:y+11, x:x+10].astype(np.int16))
    warm = (r > 170) & (r-b > 95) & (g > 70)
    return bool(warm.sum() >= 15 and warm[2:10, 3:7].sum() >= 8)


def _reference():
    path = ROOT / "config/Tactics/support/merlinplus.jpg"
    _require(path.resolve() == path and path.is_file() and path.stat().st_size <= 4_000_000,
             "缺少本机 config/Tactics/support/merlinplus.jpg")
    raw = path.read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == REFERENCE_SHA256, "本机强化梅林参考图不匹配")
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_GRAYSCALE)


def _score(gray, ref, x, y, w, h, shift=0):
    area = gray[y+shift-2:y+shift+h+2, x-2:x+w+2]
    if area.shape[0] < h or area.shape[1] < w:
        return 0.
    return float(cv2.matchTemplate(area, ref[y:y+h, x:x+w], cv2.TM_CCOEFF_NORMED).max())


def _detail(gray, ref):
    def locate_row():
        area = gray[176:718, 730:1070]
        row = ref[188:219, 761:1002]
        _, score, _, (left, top) = cv2.minMaxLoc(cv2.matchTemplate(area, row, cv2.TM_CCOEFF_NORMED))
        return score, left, top

    return guards.merlin_detail(
        lambda *roi: _score(gray, ref, *roi),
        lambda: np.percentile(gray[15:65, 15:64], 70),
        locate_row,
    )


def _shot(context):
    _require(not context.tasker.stopping, "已停止")
    image = context.tasker.controller.post_screencap().wait().get()
    if hasattr(image, "to_numpy"):
        image = image.to_numpy()
    _require(not context.tasker.stopping and isinstance(image, np.ndarray) and
             image.shape == (720, 1280, 3) and image.dtype == np.uint8, "无法确认 1280×720 游戏画面")
    return image


def _reader(context):
    helper = AutoFormationFromChaldea()
    helper.context = context
    helper._init_paths()
    node = context.get_node_data("编队身份-采集") or {}
    calibration = FormationCalibration.parse(node["attach"]["calibration"])
    _require(calibration.verified, "缺少编队识别标定")
    return FormationIdentityReader.acquire(helper.image_roots, calibration)


def _party(context, reader):
    _step(context, "羁绊换人-等待队伍确认", "未确认队伍确认页，未继续出击")
    for _ in range(2):
        image = _shot(context)
        slots = reader.read_frame(image, hidden_slots=_hidden_servant_slots(context, image))
        guards.verify_merlin_party(slots)


def _observe(context, ref):
    previous = None
    for i in range(14):
        if i:
            time.sleep(.18)
        value = _detail(cv2.cvtColor(_shot(context), cv2.COLOR_BGR2GRAY), ref)
        outcome = guards.stable_merlin(previous, value)
        if outcome is not None:
            return outcome
        previous = value
    raise ValueError("未确认稳定的梅林详情页，保留现场，不退回")


def _move(context, action, param):
    name = "梅林强化检查-" + action
    _step(context, name, "查看助战技能失败，保留现场", {
        "action": {"type": action, "param": param}, "pre_delay": 0, "post_delay": 600, "next": []})


def _close(context):
    # The first node in a Maa task skips recognition. Route through a separate
    # recognition node so the very last frame must still show the CN Close button.
    name, button = "梅林强化检查-关闭入口", "梅林强化检查-确认关闭"
    result = context.run_task(name, pipeline_override={
        name: {"next": [button], "on_error": [], "timeout": 850, "pre_delay": 0, "post_delay": 0},
        button: {"recognition": {"type": "TemplateMatch", "param": {
                     "template": "友情召唤/详情关闭按钮.png", "roi": [0, 0, 95, 90], "threshold": .9}},
                 "action": {"type": "Click", "param": {"target": [37, 42, 1, 1]}},
                 "pre_delay": 0, "post_delay": 550, "next": [], "on_error": []}})
    _require(result and result.status.succeeded, "无法核实详情关闭按钮，禁止盲退")


def execute(context):
    _require(resolve_resource_package(context, caller="梅林强化检查") == "cn", "只支持国服梅林详情")
    ref = _reference()
    reader = _reader(context)
    _party(context, reader)
    press = detail_press(context.tasker.controller, [538, 277, 2, 2], 1450)
    _move(context, press["type"], press["param"])
    for attempt in range(guards.MERLIN_SWIPES + 1):
        score = _observe(context, ref)
        if score:
            _require(not context.tasker.stopping, "已停止")
            _close(context)
            _party(context, reader)
            mfaalog.progress(f"三号位助战梅林已复核，技能 2 幻术 A+ 等级 10，匹配 {score:.3f}，已返回队伍确认。")
            return
        if attempt < guards.MERLIN_SWIPES:
            _move(context, "Swipe", {"begin": [861, 654, 2, 2], "end": [864, 219, 2, 2], "duration": 680})
    raise ValueError("未识别到强化幻术 A+ 等级 10，停留在详情，未继续出击")


@AgentServer.custom_action("verify_merlin_support_plus")
class VerifyMerlinSupportPlus(CustomAction):
    def run(self, context, argv):
        try:
            execute(context)
            return CustomAction.RunResult(success=True)
        except Exception as exc:
            mfaalog.error(f"梅林强化检查失败，停止出击。{exc}")
            return CustomAction.RunResult(success=False)
