"""国服梅林强化检查，使用本场助战选择证据与编队确认页，不打开详情。"""
import time

import cv2
import numpy as np
from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction

import mfaalog
from battle.perception.formation_training import read_training
from battle.runtime.formation_session import context_session, sessions
from bond_rotation_inspect import _step
from formation_action import (AutoFormationFromChaldea, EQUIP_TEAM_ROIS, FormationCalibration,
                              FormationIdentityReader, _hidden_servant_slots)
from fresh_frame import capture
from modules.events import guards
from resource_package import resolve_resource_package


def upgraded_marker(frame, left, top):
    """只读主动技能第二格旁的强化标志，调用方另行核对头像、视图和等级。"""
    if not isinstance(frame, np.ndarray) or frame.shape != (720, 1280, 3):
        return False
    x, y = int(left)+870, int(top)+160
    if min(x, y) < 0 or x+10 > 1280 or y+11 > 720:
        return False
    b, g, r = cv2.split(frame[y:y+11, x:x+10].astype(np.int16))
    warm = (r > 170) & (r-b > 95) & (g > 70)
    return bool(warm.sum() >= 15 and warm[2:10, 3:7].sum() >= 8)


def _reader(context):
    helper = AutoFormationFromChaldea()
    helper.context = context
    helper._init_paths()
    helper.sx = helper.sy = 1.
    node = context.get_node_data("编队身份-采集") or {}
    calibration = FormationCalibration.parse(node["attach"]["calibration"])
    guards.require(calibration.verified, "缺少编队识别标定")
    return FormationIdentityReader.acquire(helper.image_roots, calibration), helper._formation_ocr_line


def execute(context):
    guards.require(resolve_resource_package(context, caller="梅林强化检查") == "cn", "只支持国服梅林检查")
    session = context_session(context)
    face = sessions.take_merlin_plus_face(*session)
    guards.require(face, "缺少本场助战列表的梅林强化标志与二技能 10 级证据，停止出击")
    snapshot, battle = sessions.read(*session)
    _step(context, "羁绊换人-等待队伍确认", "未确认队伍确认页，未继续出击")
    reader, read = _reader(context)
    controller = context.tasker.controller
    target = {"copy_spec": (None, None, None), "copy_skills": (0, 10, 0)}
    previous = None
    # 主动和追加技能会轮播。只使用相邻两帧中的主动技能行。
    for attempt in range(10):
        if attempt:
            time.sleep(.2)
        guards.require(not context.tasker.stopping, "已停止")
        image = capture(controller)
        if hasattr(image, "to_numpy"):
            image = image.to_numpy()
        guards.require(isinstance(image, np.ndarray) and image.shape == (720, 1280, 3)
                       and image.dtype == np.uint8, "无法确认 1280×720 游戏画面")
        slots = reader.read_frame(image, hidden_slots=_hidden_servant_slots(context, image))
        guards.verify_merlin_party(slots, face)
        reading = read_training(image, EQUIP_TEAM_ROIS[2][0], target, read)
        if reading is not None and reading == previous:
            latest, current = sessions.read(*session)
            guards.require(not context.tasker.stopping and context_session(context) == session
                           and current == battle and latest is snapshot, "本次编队会话已变化，停止出击")
            mfaalog.progress("三号位助战梅林已复核，助战列表强化标志和编队页二技能 10 级均已确认。")
            return
        previous = reading
    raise ValueError("未在编队确认页连续核实梅林二技能 10 级，停止出击")


@AgentServer.custom_action("verify_merlin_support_plus")
class VerifyMerlinSupportPlus(CustomAction):
    def run(self, context, argv):
        try:
            execute(context)
            return CustomAction.RunResult(success=True)
        except Exception as exc:
            mfaalog.error(f"梅林强化检查失败，停止出击。{exc}")
            return CustomAction.RunResult(success=False)
