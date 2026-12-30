"""Standalone MXU confirmation-page action. Requires a short-lived local grant."""
import json
import os
import time

from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction

from battle_editor.instance_lock import acquire, standalone_binding
from battle_editor.storage import battle_name, project_identity
from bond_flame import use_flame
from bond_rotation_inspect import inspect_confirmed_pair
from formation_action import (AutoFormationFromChaldea, FormationCalibration,
                              FormationIdentityReader, _hidden_servant_slots)
import mfaalog
from core.paths import instance_root, program_root
from fresh_frame import capture
from modules.bond import once


ROOT = instance_root()
_FIELDS = once.FLAME_FIELDS
_require = once.require


def _unique(pairs):
    return once.unique_object(pairs, "授权或作业中有重复字段")


def _local(path, size):
    return once.local_bytes(path, size, "缺少有效的本机单次授权或绑定作业")


def _authorization(root):
    grant = json.loads(_local(root / "config/Tactics/flame-once.json", once.GRANT_SIZE), object_pairs_hook=_unique)
    once.validate_flame_grant(grant, root, time.time)
    plan = once.bound_plan(root, grant, name_for=battle_name, read=_local, unique=_unique,
                           name_error="授权需绑定完整作业文件名", version_error="作业内容已变化")
    once.verify_flame_member(grant, plan["team"])
    return grant


def _reader(context):
    # Take the calibration from the installed bundle, never from a task override.
    install = program_root(ROOT)
    base = install / "assets" if (install / "assets/resource/base").is_dir() else install
    data = json.loads((base / "resource/base/pipeline/自动编队.json").read_text("utf-8-sig"))
    calibration = FormationCalibration.parse(data["编队身份-采集"]["attach"]["calibration"])
    _require(calibration.verified, "编队模板未标定")
    helper = AutoFormationFromChaldea()
    helper.context = context
    helper._init_paths()
    return FormationIdentityReader.acquire(helper.image_roots, calibration)


def _verify(context, reader, grant, controller):
    for _ in range(2):
        _require(not context.tasker.stopping, "已停止")
        image = capture(controller)
        slots = reader.read_frame(image, hidden_slots=_hidden_servant_slots(context, image))
        slot = grant["slot"]
        row = slots[slot - 1]
        _require(row.slot == slot and row.status == "identified" and row.is_support is False
                 and row.servant_id == str(grant["servantId"]) and not row.reason
                 and sum(s.is_support is True for s in slots) == 1,
                 "队伍确认页未核实指定号位的自有从者及独立助战标记")
    _require(not context.tasker.stopping, "已停止")


def execute(context, node_name):
    node = context.get_node_data(node_name)
    once.require_standalone(node, "本动作只能作为无后继、无重试的单独任务运行")
    with acquire(ROOT, *standalone_binding(ROOT, "flame-once-" + project_identity(ROOT))):
        grant = _authorization(ROOT)
        slot, sid = grant["slot"], grant["servantId"]
        receipt = ROOT / "config/Tactics" / f"flame-{sid}-11-12.used"
        _require(not receipt.exists(), "该从者的本次开放机会已经占用，请核对现场，禁止重试")
        reader = _reader(context)
        # Loading another controller proxy on remote Agent sessions may invalidate
        # an earlier handle. Keep one proxy for identity and all detail reads.
        controller = context.tasker.controller
        _verify(context, reader, grant, controller)
        before = inspect_confirmed_pair(context, controller, slot)
        mfaalog.progress(f"单次梦火检查，{slot}号位自有从者 {sid} 羁绊 {before[0]}/{before[1]}。")
        _require(before == (11, 11), "羁绊不是 11/11，未开放上限")
        _verify(context, reader, grant, controller)
        _require(grant == _authorization(ROOT), "授权或作业已变化，取消操作")
        # Reserve irreversibly before entering the spending flow. In particular a
        # crash, timeout or unconfirmed result cannot grant a second submission.
        with receipt.open("x", encoding="utf-8") as stream:
            json.dump({**grant, "claimedAt": time.time()}, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())

        submitted = False

        def check():
            nonlocal submitted
            _require(not submitted, "已尝试过提交，禁止再次提交")
            _require(not context.tasker.stopping and receipt.is_file() and grant == _authorization(ROOT),
                     "提交前授权已失效，未确认消费")
            submitted = True

        raised = use_flame(context, controller, slot, 11, before_submit=check, expected_pair=(11, 11))
        _require(raised is True and submitted, "开放不可用，已停止，不自动重试")
        _verify(context, reader, grant, controller)
        after = inspect_confirmed_pair(context, controller, slot)
        _require(after == (11, 12), "已提交一次，未复核到 11/12，禁止重试")
        _verify(context, reader, grant, controller)
        mfaalog.progress(f"单次梦火完成，{slot}号位自有从者 {sid} 已核实 11/11 → 11/12，停留队伍确认页。")


@AgentServer.custom_action("use_bond_flame_once")
class UseBondFlameOnce(CustomAction):
    def run(self, context, argv):
        try:
            execute(context, argv.node_name)
            return CustomAction.RunResult(success=True)
        except Exception as exc:
            mfaalog.error(f"单次梦火已停止，请核对现场，不要自动重试。{exc} ({exc.__cause__!r})")
            return CustomAction.RunResult(success=False)
