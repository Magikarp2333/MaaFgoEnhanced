"""Before native story/rank-up deployment, check the current party and rotate capped members."""
from __future__ import annotations


import cv2
import numpy as np
from maa.pipeline import JOCR

import mfaalog
from battle.core.plan_parser import _load_action_param
from battle.runtime.bond_stop_state import BondRotation, bond_stops
from battle.runtime.formation_session import context_session, sessions
from core.accounts import data_root
from core.paths import instance_root
from modules.box.observations import load as load_box
from bond_rotation_action import _RotationEdit
from bond_rotation_inspect import inspect_bonds
from bond_rotation_planner import _canonical, plan_rotation, rotation_slots
from formation_action import (AutoFormationFromChaldea, FormationCalibration, FormationIdentityReader,
                              SLOT_ROIS, _hidden_servant_slots)
from mxu_bond_rotation import with_party


ROOT = instance_root()
ALL = tuple(range(1, 7))
RESTRICTIONS = ("主线限制-固定成员", "主线限制-空槽", "主线限制-单骑出击",
                "进本-灰色变更配置", "主线限制-未知从者", "主线限制-多个助战")
FIXED_SUPPORT_MARKERS = frozenset(("主线限制-单骑出击", "主线限制-多个助战"))


def candidates(root, exclude):
    """Rank the active account's owned servants. Training is never proof of bond room."""
    profile = data_root(root)
    rows = load_box(root)["servants"]
    if profile != data_root(root):
        raise ValueError("Box 账号发生变化，停止换人")
    ranked, capped = {}, set()
    for key, row in rows.items():
        sid = _canonical(int(key))
        if row.get("bond_limit") is not None and row.get("bond_level") == row["bond_limit"]:
            capped.add(sid)
        level = row.get("lv")
        if sid in exclude or type(level) is not int or not 1 <= level <= 120:
            continue
        scores = (level, sum(v for v in row.get("skillLvs", ()) if type(v) is int), row.get("tdLv") or 0)
        ranked[sid] = max(ranked.get(sid, ()), scores)
    ids = sorted(sorted(ranked.keys() - capped), key=ranked.get, reverse=True)
    return profile, {sid: ranked[sid][0] for sid in ids}


def _inspect(edit, own):
    checks = inspect_bonds(edit.context, list(own), own=own, region=edit.region,
                           capped_ids=edit.excluded, confirm=True)
    if not own or checks.keys() != own.keys() or any(
            type(full) is not bool or not ((level is None and full) or (type(level) is int and 0 <= level <= 15))
            for level, full in checks.values()):
        raise ValueError("未核实所有自有从者的羁绊，停止出击")
    edit._layout()
    return checks


def _party_from_frames(first, second):
    def members(rows):
        if len(rows) != 6 or [s.slot for s in rows] != list(ALL):
            raise ValueError("未能定位六个编队槽位")
        result = []
        for slot in rows:
            if slot.status == "empty" and slot.is_support is not True:
                result.append(None)
            elif (slot.status == "identified" and type(slot.is_support) is bool
                  and str(slot.servant_id).isascii() and str(slot.servant_id).isdecimal()
                  and int(slot.servant_id) > 0):
                result.append({"svtId": _canonical(int(slot.servant_id)),
                               "supportType": "friend" if slot.is_support else "none"})
            else:
                raise ValueError(f"未核实第{slot.slot}位从者身份或助战标记")
        return result

    group = members(first)
    if group != members(second) or sum(bool(m and m["supportType"] == "friend") for m in group) != 1:
        raise ValueError("两帧编队不一致，或助战位置不唯一")
    return {"team": {"onFieldSvts": group[:3], "backupSvts": group[3:]}}


class _PartyEdit(_RotationEdit):
    """No support substitution, preset repair, automatic equipment or flame input."""

    def __init__(self, mode, excluded):
        super().__init__()
        self.mode = mode
        self.excluded = excluded
        self.levels = {}
        self.reference = None

    def _current_plan(self, original, *, read_only=False):
        if not read_only or self.region != "CN" or self.grand_class:
            raise ValueError("关前检查只支持国服普通编队的队伍确认页")
        calibration = self.context.get_node_data("编队身份-采集")["attach"]["calibration"]
        reader = FormationIdentityReader.acquire(self.image_roots, FormationCalibration.parse(calibration))
        def sample():
            image = self._shot()
            if image is None or _hidden_servant_slots(self.context, image):
                raise ValueError("队伍确认画面缺失或成员被遮挡")
            return reader.read_frame(image)
        plan = _party_from_frames(sample(), sample())
        self._set_targets(plan)
        layout = self._layout()
        self._fixed_kinds = tuple(s["kind"] for s in layout)
        if self._fixed_kinds != tuple(s["kind"] for s in self.expected):
            raise ValueError("确认页队伍身份与复核结果不一致")
        return plan

    def _set_targets(self, plan):
        super()._set_targets(plan)
        for target in self.expected:
            level = self.levels.get(target.get("svt_id"))
            if level and target["kind"] == "LOCAL":
                # Force the existing two-frame copy check even for a single candidate.
                target["copy_spec"] = (level, None, None)

    def _review_party(self, plan, rotation):
        if self.region != "CN" or self.grand_class or rotation.flame_slots:
            raise ValueError("关前换人只支持国服普通编队，不能同时喂梦火")
        own = rotation_slots(plan)
        checks = _inspect(self, own)
        full = {slot: value for slot, value in checks.items() if value[1]}
        if any(sid in self.excluded and i not in full for i, sid in own.items()):
            raise ValueError("结算满绊记录与本次编队记录相矛盾，未修改队伍")
        if not full:
            return {}
        names = "、".join(f"{i}号位{self._formation_servant_name(own[i])}" for i in full)
        if self.mode == "check" or (self.mode == "reserve" and min(full) <= 3):
            raise ValueError(f"{names}已满绊，超出本次允许换人的范围，未修改队伍")
        present = {s["svt_id"] for s in self.expected if s.get("svt_id")}
        self.profile, self.levels = candidates(ROOT, self.excluded | present)
        if not self.levels:
            raise ValueError(f"{names}已满绊，当前账号没有可核实等级的 Box 候选，请先导入库存")
        plan["maaBondRotation"] = dict(enabled=True, replaceMax=True, replaceNine=False,
                                        slots=list(full), servantIds=list(self.levels))
        # Check the whole combination against live COST before opening the editor.
        self.initial_cost = self._cost()
        plan_rotation(plan, full, rotation.used, current_cost=self.initial_cost, region=self.region)
        self.reference = self._equipment(own)
        mfaalog.progress(f"关前核实{names}已满绊，将在当前队伍中换人并复核。")
        return full

    def _equipment(self, own):
        image = self._shot()
        refs = {slot: self._equip_slot_snapshot(image, slot - 1) for slot in own}
        if any(not tile.size for tile in refs.values()):
            raise ValueError("无法核实原队伍礼装，停止换人")
        return refs

    def _check_equipment(self, refs):
        for slot, current in self._equipment(refs).items():
            original = refs[slot]
            if current.shape != original.shape:
                raise ValueError("编队画面尺寸变化，无法核对礼装")
            # Same page, same locations. Do not infer that an unspecified slot is empty.
            if float(np.mean(cv2.absdiff(original, current))) > 12:
                raise ValueError(f"{slot}号位礼装画面变化，未能核实保留原礼装，停止出击")

    def _replace(self, plan, rotation, *, checked):
        if data_root(ROOT) != self.profile or self._cost() != self.initial_cost:
            raise ValueError("进入编辑页后账号或 COST 变化，停止换人")
        edit_refs = self._equipment(rotation_slots(plan))
        result = super()._replace(plan, rotation, checked=checked)
        self._check_equipment(edit_refs)
        self.saved_cost = result[3]
        if data_root(ROOT) != self.profile:
            raise ValueError("保存前 Box 账号发生变化，停止换人")
        return result

    def _publish_verified_layout(self, layout):
        if self.reference is not None:
            own = {i: row["svt_id"] for i, row in enumerate(layout, 1) if row["kind"] == "LOCAL"}
            if self._cost() != self.saved_cost or own.keys() != self.reference.keys():
                raise ValueError("保存后 COST 或自有号位不符，停止出击")
            self._check_equipment(self.reference)
            if any(full for _, full in _inspect(self, own).values()):
                raise ValueError("保存后仍有满绊成员，停止出击")
            layout = self._layout()
            self._check_equipment(self.reference)
        super()._publish_verified_layout(layout)


def _fixed_support_party(runner, frame):
    """国服主线仅限先发。须三名不同的固定助战和三个明确锁定的候补位。"""
    ctx = runner.ctx
    helper = AutoFormationFromChaldea()
    helper.context = ctx
    helper._init_paths()
    calibration = ((ctx.get_node_data("编队身份-采集") or {}).get("attach") or {}).get("calibration", {})
    reader = FormationIdentityReader.acquire(helper.image_roots, FormationCalibration.parse(calibration))

    def sample(image):
        if (not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3)
                or not runner.reco("进本-限制编队确认开始", image)):
            return None
        # 旧“固定成员”节点只匹配“编队限制”，此处要逐位读出另一个完整横幅。
        for x, *_ in SLOT_ROIS[:3]:
            result = ctx.run_recognition_direct(
                "OCR", JOCR(roi=(x + 23, 337, 142, 31), only_rec=True, threshold=.95), image)
            hit = result.best_result if result and result.hit else None
            if not (hit and hit.score >= .95 and hit.text.strip() == "出击成员固定"):
                return None
        slots = reader.read_frame(image)
        if (tuple(s.slot for s in slots) != ALL
                or any(s.is_support is not True for s in slots[:3])
                or any(s.status != "empty" or s.reason != "restricted_slot_locked"
                       or s.is_support is not False or s.servant_id is not None for s in slots[3:])):
            return None
        # 灵衣可能没有编队头像模板。固定条和助战标记足以排除自有成员，
        # 允许同一位置两帧都缺一个头像，不能把诊断候选用作从者身份。
        ids = []
        for s in slots[:3]:
            if (s.status == "unknown" and s.servant_id is None
                    and s.reason == "identity_score_or_margin_insufficient"):
                ids.append(None)
            elif s.status == "identified" and str(s.servant_id).isdecimal() and int(s.servant_id) > 0:
                ids.append(_canonical(int(s.servant_id)))
            else:
                return None
        return ids if len(set(ids)) == 3 else None

    first = sample(frame)
    if first is None:
        return False
    second = runner.frame()
    return ({node for node in RESTRICTIONS if runner.reco(node, second)} == FIXED_SUPPORT_MARKERS
            and first == sample(second))


def check_party(runner, mode):
    """Always start from this confirmation page, never reuse the previous team's readings."""
    ctx = runner.ctx
    root, token = context_session(ctx)
    if (mode not in ("check", "reserve", "box") or runner.mode != "native"
            or runner.current_restricted or not sessions.valid(root, token)
            or sessions.restricted(root, token) or sessions.support_fallback(root, token)
            or bond_stops.rotation(root) or ctx.tasker.stopping):
        raise ValueError("存在编队限制、助战兜底或会话异常，无法安全核对羁绊")
    package = (ctx.get_node_data("资源包配置") or {}).get("attach") or {}
    if package.get("loaded_resource_package") != "cn":
        raise ValueError("关前满绊处理仅支持已确认的国服资源")
    frame = runner.frame()
    if not runner.reco("进本-队伍确认", frame):
        raise ValueError("队伍确认页存在固定成员、出击限制或无法安全变更配置")
    action = (ctx.get_node_data("原生自动战斗入口") or {}).get("action") or {}
    param = _load_action_param((action.get("param") or {}).get("custom_action_param"))
    if any(param.get(k) for k in ("chaldea_share", "chaldea_import_source", "chaldea_import_source_file",
                                  "plan", "farm_strict")):
        raise ValueError("关前满绊处理仅适用于游戏当前队伍，不能改动固定作业")
    following = (ctx.get_node_data("进本-编队处理") or {}).get("next", [])
    if any((edge if isinstance(edge, str) else edge.get("name")) != "进本-点击队伍确认" for edge in following):
        raise ValueError("关前满绊处理不能与预设编队、羁绊补齐或手动编队检查混用")
    restrictions = {node for node in RESTRICTIONS if runner.reco(node, frame)}
    if restrictions:
        if (restrictions != FIXED_SUPPORT_MARKERS or len(following) != 1
                or getattr(runner, "rank_up", False) or not _fixed_support_party(runner, frame)):
            raise ValueError("队伍确认页存在固定成员、出击限制或无法安全变更配置")
        if (ctx.tasker.stopping or not sessions.valid(root, token) or bond_stops.get(root)
                or sessions.restricted(root, token) or sessions.support_fallback(root, token)):
            raise ValueError("核对固定助战时本场会话已停止")
        # 不接管进本流程，仍由原来的确认入口检查茶壶、风暴罐并采集战斗编队。
        bond_stops.skip_check(root)
        mfaalog.info("[关前满绊] 已核实三位固定助战与三个锁定候补位，本场没有自有成员，跳过羁绊检查")
        return
    # A new rotation object deliberately has no flame slots or inherited task actions.
    excluded = bond_stops.reached_ids(root)
    rotation = BondRotation(with_party(None), used=excluded.copy(), stop_slots=ALL)
    _PartyEdit(mode, excluded).execute(ctx, rotation, controller=runner.controller, current_party=True)
    own = rotation_slots(rotation.plan)
    if ctx.tasker.stopping or not sessions.valid(root, token):
        raise ValueError("羁绊检查结束前本场会话已失效")
    bond_stops.prechecked(root, own, allow_rotation=mode != "check")
    mfaalog.info(f"[关前满绊] {len(own)} 名自有成员均有羁绊余量，换人批次 {rotation.completed}")
