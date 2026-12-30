"""One explicitly named reserve change on the quest confirmation page. Never dispatch a battle."""
from __future__ import annotations

import hashlib
import json
import time

from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction

from battle_editor.farm.laplace import PublicData
from battle_editor.instance_lock import acquire, standalone_binding
from battle_editor.storage import battle_name, project_identity
from bond_rotation_action import _CandidateMissing, _RotationEdit, _check_bound_actions
import bond_rotation_inspect as inspect
from bond_rotation_planner import (_canonical, _inventory, _servant_cost, check_cost_change,
                                   rotation_slots)
import mfaalog
from core.accounts import data_root
from core.paths import instance_root
from modules.bond import once
from resource_package import resolve_resource_package


ROOT = instance_root()
_FIELDS = once.RESERVE_FIELDS
_require = once.require
_with_member = once.with_member


def _unique(pairs):
    return once.unique_object(pairs, "单次换人授权或作业含重复字段")


def _read(path, limit):
    return once.local_bytes(path, limit, "单次换人授权或绑定作业无效")


def _authorization(*, check_actions=True):
    grant = json.loads(_read(ROOT / "config/Tactics/replace-once.json", once.GRANT_SIZE), object_pairs_hook=_unique)
    once.validate_reserve_grant(grant, ROOT, time.time)
    plan = once.bound_plan(ROOT, grant, name_for=battle_name, read=_read, unique=_unique,
                           name_error="须使用完整作业文件名", version_error="原作业版本不一致")
    once.verify_reserve_plan(grant, plan, rotation_slots=rotation_slots,
                             canonical=_canonical, servant_cost=_servant_cost)
    if check_actions:
        _check_bound_actions(plan, {grant["slot"]})
    return grant, plan


def _eligible(grant, region, cost):
    owned, full = _inventory({"replaceMax": True, "replaceNine": False}, region)
    return once.eligible_reserves(grant, cost, owned, full, _servant_cost)


def _remaining(sid, level, value, region):
    """从本地累计点数和离线羁绊表核对距下一级的点数，不进详情。"""
    if type(value) is not int or value < 0:
        return None
    try:
        growth = PublicData(ROOT, offline=True).get("servant", sid, region=region).get("bondGrowth")
    except (ValueError, OSError):
        return None
    if (not isinstance(growth, list) or level >= len(growth)
            or not all(type(n) is int and n > 0 for n in growth)
            or growth != sorted(growth) or sum(value >= n for n in growth) != level):
        return None
    return growth[level] - value


class _ReserveEdit(_RotationEdit):
    def _ensure(self):
        _require(not self.context.tasker.stopping, "已停止")
        _require(self._bond_home == data_root(ROOT), "本机账号发生变化，停止换人")
        _require(_authorization(check_actions=False)[0] == self.grant, "本机授权发生变化")

    def _verify_party(self, plan):
        layout = self._layout()
        for index, member in enumerate(plan["team"]["onFieldSvts"] + plan["team"]["backupSvts"]):
            if self.expected[index]["kind"] != "LOCAL" or member.get("grandSvt"):
                continue
            spec = self.grant.get("candidateCopies", {}).get(str(member.get("svtId")), {})
            if index == self.grant["slot"] - 1 and spec.get("maaCopyFace"):
                _require(layout[index].get("template") == spec["maaCopyFace"],
                         "当前号位的同名从者灵基头像不符合授权，已停止")
            _require(self._confirmed_main_equip(index, member) is not None,
                     f"未能确认 {index+1} 号位主礼装，禁止继续换人")
        self._layout()

    def _wait_for_selected_servant_return(self):
        # No automatic re-entry, retries, reordering, clear, or support substitution.
        return self._wait_for_formation_page() == "edit"

    def _select(self, slot, sid):
        servant = self._get_servant_info(sid)
        spec = self.grant.get("candidateCopies", {}).get(str(sid))
        if servant:
            spec = spec or {}
            servant = {**servant, "copy_spec": (spec.get("lv"), spec.get("limitCount"), spec.get("maaCopyFace")),
                       "copy_np": spec.get("tdLv"), "copy_skills": tuple(spec.get("skillLvs", ())),
                       "copy_slot": slot-1, "require_copy_check": bool(spec)}
        getattr(self, "_selected_copies", {}).pop(slot-1, None)
        self._ensure()
        _require(servant and self._confirmed_now(self._in_formation_edit), "替换前未确认编队编辑页")
        _require(self._enter_servant_select(slot-1) and self._filter_servant_list(servant),
                 "无法确认候选列表，已停止")
        self._ensure()
        _require(self._find_and_select_servant(servant), "候选从者选择后状态不确定")

    def _usable_bond(self, sid, row):
        if row is None or row.full:
            return None
        level, limit = row.pair
        minimum = self.grant["minNext"]
        extended = self.grant.get("includeExtended") and 10 <= level < limit <= 15
        if not (level < 10 <= limit or extended):
            return None
        remaining = None
        if (level == 9 or extended) and minimum:
            remaining = _remaining(sid, level, row.value, self.region)
            if remaining is None or remaining < minimum:
                return None
        return level, limit, remaining

    def _candidate(self, slot, confirm):
        inspect._step(self.context, inspect._CONFIRM if confirm else inspect._EDIT, "队伍画面不正确")
        sid = self.expected[slot-1]["svt_id"]
        row = inspect.local_bond_records(region=self.region, root=ROOT).get(sid)
        return self._usable_bond(sid, row)

    def change(self, context, grant, plan):
        self.context, self.controller, self.grant = context, context.tasker.controller, grant
        self._bond_home = data_root(ROOT)
        self.region = "CN" if resolve_resource_package(context, caller="单次后排替换") == "cn" else "JP"
        self.auto_equip = self.list_view_prepared = self.direct_formation_mode = False
        self.use_support_substitution = False
        self._init_paths()
        self._set_targets(plan)
        self._ensure()
        img = self._init_scale()
        _require(img is not None and img.shape[:2] == (720, 1280)
                 and self._wait_for_formation_page() == "confirm", "需从 1280×720 队伍确认页启动")
        self._verify_party(plan)
        original_cost = self._cost()
        choices = _eligible(grant, self.region, original_cost)
        slot = grant["slot"]
        records = inspect.local_bond_records(region=self.region, root=ROOT)
        before = records.get(grant["servantId"])
        _require(before and before.pair == (grant["level"], grant["limit"]), "原成员本地羁绊未确认或不符合指定值")
        choices = [sid for sid in choices if self._usable_bond(sid, records.get(sid))]
        _require(choices, "白名单中无可核实羁绊余量的候选，请更新库存")
        self._verify_party(plan)
        self._ensure()
        _require(self._open_initial_configuration() == "edit", "本队无法进入配置变更，未操作队伍")
        self._verify_party(plan)
        _require(self._cost() == original_cost, "编辑前 COST 变化")
        current = plan
        for sid in choices:
            if current is not plan:
                self._verify_party(current)
            proposal = _with_member(plan, slot, sid)
            proposal["team"]["backupSvts"][slot-4].update(grant.get("candidateCopies", {}).get(str(sid), {}))
            try:
                self._select(slot, sid)
            except _CandidateMissing:
                continue
            self._set_targets(proposal)
            self._verify_party(proposal)
            self._verify_selected_copy(slot-1)
            self._verify_party(proposal)
            cost = self._cost()
            _, warning = check_cost_change(plan, proposal, slot, original_cost, cost)
            _require(not warning, "当前 COST 改变量与预期不一致，未提交")
            current = proposal
            pair = self._candidate(slot, confirm=False)
            if pair is None:
                continue
            self._verify_party(proposal)
            self._ensure()
            inspect._step(context, inspect._EDIT, "无法确认编队编辑页，禁止点击")
            _require(self._confirmed_now(self._in_formation_edit), "未确认编辑决定按钮")
            self._ensure()
            with _receipt(grant).open("x", encoding="utf-8") as out:
                json.dump({"slot": slot, "from": grant["servantId"], "to": sid,
                           "claimedAt": time.time()}, out)
            inspect._step(context, "自动编队-编队决定", "无法确认编队决定", {"next": []})
            _require(not context.tasker.stopping, "已停止")
            self._confirm_formation_change_if_present()
            _require(self._wait_for_formation_page() == "confirm", "换人提交后未确认返回，禁止自动重试")
            self._verify_party(proposal)
            _require(self._cost() == cost and self._candidate(slot, confirm=True) == pair,
                     "提交后 COST 或羁绊复核失败，禁止自动重试")
            self._verify_party(proposal)
            self._ensure()
            return sid
        raise ValueError("白名单没有未满且余量充足的成员，未提交，请在编队页核对")


def _receipt(grant):
    key = hashlib.sha256(json.dumps(grant, sort_keys=True).encode()).hexdigest()
    return ROOT / "config/Tactics" / f"replace-{key}.used"


def execute(context, node_name):
    node = context.get_node_data(node_name)
    once.require_standalone(node, "仅允许无后继和重试的独立节点")
    with acquire(ROOT, *standalone_binding(ROOT, "replace-once-" + project_identity(ROOT))):
        grant, plan = _authorization()
        _require(not _receipt(grant).exists(), "本次授权已提交，禁止重试")
        # Some shared filter subnodes inherit the global AP / error recovery
        # chain. In this dedicated task no fallback input is ever appropriate.
        _require(context.override_pipeline({"Global_Null": {
            "enabled": False, "next": [], "on_error": []}}), "无法关闭全局异常恢复")
        sid = _ReserveEdit().change(context, grant, plan)
        mfaalog.progress(f"单次后排替换核实完成，{grant['slot']} 号位 {grant['servantId']} → {sid}，停留在队伍确认页。")
        return sid


@AgentServer.custom_action("replace_bond_reserve_once")
class ReplaceBondReserveOnce(CustomAction):
    def run(self, context, argv):
        try:
            execute(context, argv.node_name)
            return CustomAction.RunResult(success=True)
        except Exception as exc:
            mfaalog.error(f"单次后排替换停止，请核对现场。{exc}")
            return CustomAction.RunResult(success=False)
