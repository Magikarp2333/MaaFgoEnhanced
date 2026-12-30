"""在队伍确认页或编队编辑页核对已确认身份的自有从者。号位从 1 开始。"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
import unicodedata

import numpy as np
from maa.define import MaaAdbInputMethodEnum
from maa.pipeline import JOCR

import mfaalog
from core.accounts import current
from core.inventory import bond_progress, inventory_rows
from core.paths import instance_root
from core.storage import within
from fresh_frame import EmptyFrame, capture
from inventory_lock import inventory_lock
from modules.bond.planner import canonical_id
from platform_waits import is_android


_EDIT = "羁绊换人-等待编队编辑"
_CONFIRM = "羁绊换人-等待队伍确认"
_OPEN_CONFIRM = "羁绊换人-确认页打开详情"
_CLOSE_CONFIRM = "羁绊换人-详情返回确认页"
_FLAME = "羁绊换人-详情上限开放"
_LABEL = "羁绊换人-详情等级标签"
_WAIT = "羁绊换人-等待下一次读数"


def _step(context, name, error, override=None):
    if context.tasker.stopping:
        raise RuntimeError("任务已停止，已取消羁绊检查。")
    try:
        # 此处失败时不能触发全局异常恢复点击。
        detail = context.run_task(name, pipeline_override={name: {"on_error": [], **(override or {})}})
    except Exception as exc:
        raise RuntimeError(error) from exc
    if detail is None or not detail.status.succeeded:
        raise RuntimeError(error)


def _detail_anchor(context, image):
    if image is None:
        return None
    marker = context.run_recognition(_LABEL, image)
    if not marker or not marker.hit:
        return None
    x, y, _, _ = marker.best_result.box
    return x, y


def _read_progress(context, image):
    """详情页是否有标签、同帧的（当前等级，上限）。"""
    anchor = _detail_anchor(context, image)
    if anchor is None:
        return False, None
    x, y = anchor
    # 国日服的普通与冠位详情共用相对位置。only_rec 一次读取完整的“等级/上限”。
    return True, read_flame_pair(context, image, (x + 60, y - 26, 124, 56))


def read_flame_pair(context, image, roi) -> tuple[int, int] | None:
    """仅接受局部 OCR 读出的完整羁绊数值，禁止用空白或单个数字推断上限。"""
    if image is None:
        return None
    detail = context.run_recognition_direct(
        "OCR", JOCR(roi=tuple(roi), only_rec=True, threshold=0.90), image
    )
    if not detail or not detail.hit:
        return None
    raw = unicodedata.normalize("NFKC", detail.best_result.text).strip()
    # 斜杠误读成 1 时只修正分隔位。上限超过 10 时当前等级也至少为 10，
    # 因此 11/12 对应 11112，四位的 1112 不能解释成 1/12。
    match = re.fullmatch(r"([0-9]|1[0-5])\s*([/1])\s*([1-9]|1[0-5])", raw)
    if match:
        level, limit = int(match[1]), int(match[3])
        if level <= limit and (match[2] == "/" or limit <= 10 or level >= 10):
            return level, limit
    mfaalog.warning(f"[羁绊检查] 无法确认羁绊等级与上限，读数为 {raw!r}")
    return None


def _flame_entry(context, image, anchor):
    """只返回按钮内的安全落点。仅靠文字模板无法区分可用、禁用两种同形按钮。"""
    x, y = anchor
    left, top = x + 333, y + 115
    crop = image[top:top + 26, left:left + 100]
    if crop.shape[:2] != (26, 100):
        return None
    b, g, r = np.moveaxis(crop[:, :, :3], 2, 0)
    # 1280x720 实测可用入口的亮蓝色约占 13%、白字约占 17%，编辑页置灰时均为 0。
    if (np.mean((b > 170) & (g > 90) & (b.astype(int) - r > 60)) < 0.06
            or np.mean((r > 175) & (g > 175) & (b > 175)) < 0.06):
        return None
    found = context.run_recognition(_FLAME, image)
    if not found or not found.hit:
        return None
    bx, by, _, _ = found.best_result.box
    if abs(bx - left) > 6 or abs(by - top) > 6:
        return None
    return left + 33, top + 8, 32, 10


def detail_press(controller, target, duration=None):
    """AdbShell 会把 LongPress 降级成单击。用同点滑动保持按压，避免误选从者。"""
    info = getattr(controller, "info", None)
    if (isinstance(info, dict) and info.get("type") == "adb"
            and info.get("input_methods") == MaaAdbInputMethodEnum.AdbShell):
        # 起终点必须固定，不能让框架分别在矩形内随机取点。
        point = [*target[:2], 1, 1]
        return {"type": "Swipe", "param": {"begin": point, "end": point, "duration": duration or 3000}}
    params = {"target": target}
    if duration is not None:
        params["duration"] = duration
    return {"type": "LongPress", "param": params}


def _open_for_flame(context, controller, slot):
    from formation_action import SLOT_ROIS

    x, y, w, h = SLOT_ROIS[slot - 1]
    target = [round(x + w / 2), round(y + h / 2), 1, 1]
    error = f"未能打开{slot}号位的从者详情，无法检查羁绊。请确认该位置是自有从者，且长按头像能打开详情后重试。"
    _step(context, _OPEN_CONFIRM, error, {"action": detail_press(controller, target)})


def close_flame_detail(context, slot):
    error = f"检查{slot}号位羁绊后，未能确认已回到队伍确认页。请核对游戏画面后重试。"
    _step(context, _CLOSE_CONFIRM, error)
    _step(context, _CONFIRM, error)


def _observe(context, controller, slot, *, confirm, opening=False, allow_missing=False):
    if not confirm:
        raise ValueError("编队编辑页不能进入梦火操作")
    if opening:
        read_error = (f"未能确认{slot}号位的「羁绊上限开放」按钮可用，未使用梦火。"
                      "请从队伍确认页长按该从者，检查右下角是否可以开放羁绊上限。")
    else:
        read_error = f"未能确认{slot}号位的羁绊等级和上限。请检查从者详情中的羁绊数字是否完整显示后重试。"
    previous = None
    missing_frames = 0
    empty_frames = 0
    for attempt in range(20):
        if attempt:
            _step(context, _WAIT, read_error)
        if context.tasker.stopping:
            raise RuntimeError("任务已停止，已取消羁绊检查。")
        try:
            image = capture(controller)
        except EmptyFrame as exc:
            previous = None
            empty_frames += 1
            if empty_frames >= 3 or attempt == 19:
                raise RuntimeError(f"bond_capture_failed: {slot}号位详情截图为空，已停止。") from exc
            continue
        except Exception as exc:
            raise RuntimeError(f"bond_capture_failed: {slot}号位详情取帧失败，已停止。{exc}") from exc
        empty_frames = 0
        try:
            if opening:
                # 详情页的标签只用于定位普通 / 冠位入口。
                anchor = _detail_anchor(context, image)
                in_detail = anchor is not None
                value = _flame_entry(context, image, anchor) if in_detail else None
            else:
                in_detail, value = _read_progress(context, image)
        except Exception as exc:
            raise RuntimeError(f"bond_recognition_failed: {read_error} {exc}") from exc
        if context.tasker.stopping:
            raise RuntimeError("任务已停止，已取消羁绊检查。")
        if value is not None and value == previous:
            return value
        if allow_missing:
            # 仅喂梦火时，未满或已到最终上限也可能进入检查。切页及缺帧不计入。
            missing_frames = missing_frames + 1 if in_detail and value is None else 0
            if missing_frames >= 5:
                return None
        previous = value

    # 未识别到详情页时不能盲按返回，这可能会取消正在编辑的队伍。
    if not in_detail:
        raise RuntimeError(f"bond_detail_not_ready: 未能确认{slot}号位的从者详情，无法检查羁绊。请核对当前画面和从者后重试。")
    reason = "bond_entry_unconfirmed" if opening else "bond_ocr_unconfirmed"
    raise RuntimeError(f"{reason}: {read_error}")


def _validate_slots(slots):
    from formation_action import SLOT_ROIS

    if any(type(slot) is not int or not 1 <= slot <= len(SLOT_ROIS) for slot in slots):
        raise ValueError("无法定位需要检查羁绊的从者。请在编队编辑器中核对各号位和助战标记后重试。")


@dataclass(frozen=True)
class BondRecord:
    """MAX 只证明已满。没有可信读数时不猜测等级、上限或升级余量。"""
    pair: tuple[int, int] | None
    value: int | None = None

    @property
    def full(self):
        return self.pair is None or self.pair[0] == self.pair[1]


def _inventory_bonds(home, region):
    path = within(home / "config/Inventory/player_servants.json", home)
    if not path.is_file():
        return {}
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("从者库存文件过大，无法核对羁绊")
    data = json.loads(path.read_text("utf-8-sig"))
    if not isinstance(data, dict) or data.get("region") != region:
        return {}
    return inventory_rows(data, "servants", region=region, max_id_digits=16)


def local_bond_records(*, region="CN", root=None):
    """读取同账号的整批羁绊证据。编队卡片只显示练度，不显示羁绊等级。"""
    root = Path(root or instance_root()).resolve()
    home, account = current(root)
    if region not in ("CN", "JP") or (account and (region != "CN" or is_android())):
        return {}
    if not account and region == "CN" and not is_android():
        return {}
    with inventory_lock(home / "config/Inventory"):
        rows = _inventory_bonds(home, region)
        capped = set()
        if account:
            from battle_editor.weekly_progress import live_caps
            from modules.box.observations import load
            for sid, row in load(home)["servants"].items():
                pair = bond_progress(row)
                if not pair:
                    continue
                previous = bond_progress(rows.get(int(sid), {}))
                if previous and previous[0] == previous[1] and pair[0] < previous[0]:
                    # 较旧的双帧扫描不能推翻后来导入的满绊记录。
                    continue
                rows[int(sid)] = row
            capped = live_caps(root)
    if current(root)[0] != home:
        raise ValueError("核对羁绊时已切换 Box 账号，停止编队")
    records = {}
    conflicts = set()
    for sid, row in rows.items():
        pair = bond_progress(row)
        if pair is None or pair[1] > 15:
            continue
        key = canonical_id(sid)
        value = row.get("bondValue")
        record = BondRecord(pair, value if type(value) is int and value >= 0 else None)
        if key in records and records[key] != record:
            conflicts.add(key)
        records[key] = record
    for key in conflicts:
        records.pop(key)
    for sid in capped:
        key = canonical_id(sid)
        if key not in records or not records[key].full:
            records[key] = BondRecord(None)
    return records


def local_bond_states(*, region="CN", root=None):
    return {sid: "full" if row.full else "available"
            for sid, row in local_bond_records(region=region, root=root).items()}


def local_bond_state(svt_id, *, region="CN", root=None):
    return local_bond_states(region=region, root=root).get(canonical_id(int(svt_id)))


def local_bond_pair(svt_id, *, region="CN", root=None):
    record = local_bond_records(region=region, root=root).get(canonical_id(int(svt_id)))
    return record.pair if record else None


def inspect_bonds(context, slots, *, own, region, confirm=False, rotation=None, capped_ids=()):
    """只读编队和已核实的自有身份。单独执行梦火时才进入专属开放流程。"""
    _validate_slots(slots)
    if not slots:
        return {}
    if any(type(own.get(i)) is not int or own[i] <= 0 for i in slots):
        raise ValueError("未核实自有从者身份，停止羁绊检查")
    _step(context, _CONFIRM if confirm else _EDIT, "未能确认队伍确认页或编队编辑页，停止羁绊检查")
    records = local_bond_records(region=region)
    capped = {canonical_id(i) for i in capped_ids}
    result = {}
    for slot in dict.fromkeys(slots):
        if context.tasker.stopping:
            raise RuntimeError("任务已停止，已取消羁绊检查。")
        sid = canonical_id(own[slot])
        record = records.get(sid)
        if rotation and slot in (rotation.max_slots or ()):
            previous = rotation.previous_ids.get(slot)
            if previous is None or canonical_id(previous) != sid:
                raise ValueError(f"第{slot}号位的结算 MAX 未能对应到同一自有从者，停止处理")
            capped.add(sid)
        if sid in capped and (record is None or not record.full):
            record = BondRecord(None)
        if record is None:
            raise ValueError(f"第{slot}号位没有可核实的羁绊记录，请更新对应账号库存。")
        result[slot] = (record.pair[0] if record.pair else None, record.full)
        label = "%d/%d" % record.pair if record.pair else "MAX"
        mfaalog.info(f"[羁绊检查] {slot}号位本地记录 {label}")
    return result


def inspect_confirmed_pair(context, controller, slot):
    """仅用于独立梦火操作前后的消耗核验。"""
    _validate_slots([slot])
    _step(context, _CONFIRM, "无法确认队伍确认页")
    _open_for_flame(context, controller, slot)
    pair = _observe(context, controller, slot, confirm=True)
    close_flame_detail(context, slot)
    return pair


def open_flame_detail(context, controller, slot, level: int | None, *, expected_pair=None) -> tuple[int, int, int, int] | None:
    """由队伍确认页进入详情，只核对上限开放入口，不点击或消耗道具。"""
    _validate_slots([slot])
    if level is not None and (type(level) is not int or not 10 <= level < 15):
        raise ValueError(f"无法为{slot}号位使用梦火。请检查该从者是否已满羁绊且上限在 10 至 14 级。")
    _step(context, _CONFIRM, "未能确认队伍确认页，无法安全使用梦火。请返回显示开始任务按钮的编队后重试。")
    _open_for_flame(context, controller, slot)
    if expected_pair is not None:
        pair = _observe(context, controller, slot, confirm=True)
        if pair != expected_pair:
            close_flame_detail(context, slot)
            raise ValueError(f"{slot}号位羁绊读数为 {pair[0]}/{pair[1]}，不符合指定上限，未使用梦火。")
    return _observe(context, controller, slot, confirm=True, opening=True, allow_missing=level is None)
