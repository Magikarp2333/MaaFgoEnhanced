"""Read-only local CN screenshots. No ADB, desktop RPC, screenshots or game actions.

python -B -X utf8 tools/raid_resources.py first.jpg second.jpg --maa-bin path/to/maafw

Pass frames in capture order from one account and one screen. Only the final
two different frames can supply a confirmed reading. A result page contains
both earned and held QP. The sale tab displays occupied places while the
storage room displays remaining capacity. Never substitute one for another.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

import cv2
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
from battle.perception.raid_qp import (LOOT_ROI, MIN_SCORE, NUMBER, _clean, _confirmed, _number,
                                       _qp, _unique, _value, read_loot)

FIELDS = ("qp", "qpGain", "servantInventory", "servantStorage")
FRACTION = re.compile(rf"({NUMBER})/({NUMBER})")
ENHANCE_ROI = (523, 626, 373, 88)
EMPTY_PROMPT = (635, 257, 380, 55)
INVENTORY_ROI = (34, 125, 132, 34)
STORAGE_ROI = (1040, 574, 225, 48)
TITLE_ROI = (930, 0, 350, 66)
FULL_TITLE = (431, 134, 432, 65)
FULL_PANEL = (483, 310, 309, 109)
FULL_COUNT = (538, 360, 207, 52)
INVENTORY_PANEL = (30, 94, 153, 69)
STORAGE_PANEL = (1040, 524, 225, 100)


def _capacity(text, remaining):
    match = FRACTION.fullmatch(_clean(text))
    if not match or len(match[0]) > 15:
        return None
    current, total = (int(v.replace(",", "")) for v in match.groups())
    if not 0 <= current <= total or not 1 <= total <= 99999:
        return None
    free = current if remaining else total-current
    return {"used": total-free, "remaining": free, "total": total}


def _meter(ocr, *, storage, anchor):
    """Validate both the independent panel label and two OCR crops of its counter."""
    panel, line_roi, label = ((STORAGE_PANEL, STORAGE_ROI, "灵基保管室空间") if storage
                              else (INVENTORY_PANEL, INVENTORY_ROI, "从者"))
    hits = ocr(panel, False)
    labels = [h for h in hits if _clean(h.text) == label and h.box[1] < line_roi[1]]
    if len(labels) != 1 or not MIN_SCORE <= labels[0].score <= 1:
        return _value(reason="label_unconfirmed")

    def parse(text):
        return _capacity(text, remaining=storage)

    first = _unique([h for h in hits if h.box[1] >= line_roi[1]], parse)
    if first["value"] is None:
        return first
    result = _confirmed(first, _unique(ocr(line_roi, True), parse))
    if result["value"] is not None:
        result["confidence"] = min(result["confidence"], round(labels[0].score, 5), round(anchor, 5))
    return result


def _over_capacity(text):
    match = FRACTION.fullmatch(_clean(text))
    if not match or len(match[0]) > 15:
        return None
    used, total = (int(v.replace(",", "")) for v in match.groups())
    if not 0 < total <= used <= 99999:
        return None
    return {"used": used, "remaining": 0, "total": total, "needToFree": used-total+1}


def inspect_frame(ocr, matches):
    """Accept two recognition callbacks. Both must read the same immutable frame."""
    result = {key: _value(reason="not_visible") for key in FIELDS}
    full = [h for h in ocr(FULL_TITLE, False) if _clean(h.text).rstrip("。.") == "从者数已超上限"
            and MIN_SCORE <= h.score <= 1]
    if len(full) == 1:
        panel = ocr(FULL_PANEL, False)
        labels = [h for h in panel if _clean(h.text) == "当前持有数" and MIN_SCORE <= h.score <= 1]
        reading = _value(reason="label_unconfirmed")
        if len(labels) == 1:
            reading = _confirmed(_unique(panel, _over_capacity), _unique(ocr(FULL_COUNT, True), _over_capacity))
        return {**result, "scene": "servant_over_capacity", "servantInventory": reading}
    loot = read_loot(ocr)
    if loot is not None:
        return {**result, **loot}
    screens = {"灵基一览": "servant_overview", "灵基变还": "servant_sale", "灵基保管室": "servant_storage",
               "从者强化": "servant_enhancement"}
    labels = [(screens[_clean(h.text)], h.score) for h in ocr(TITLE_ROI, False)
              if _clean(h.text) in screens and MIN_SCORE <= h.score <= 1]
    if len(labels) != 1:
        reason = "conflicting_screens" if labels else "screen_unconfirmed"
        result["servantStorage"] = result["servantInventory"] = _value(reason=reason)
        return {**result, "scene": "unknown"}
    scene, score = labels[0]
    if scene == "servant_enhancement":
        empty = [h for h in ocr(EMPTY_PROMPT, False) if _clean(h.text) == "请先选择想要强化的从者"
                 and MIN_SCORE <= h.score <= 1]
        panel = ocr(ENHANCE_ROI, False)
        # An item-selection or confirmation dialog can cover the panel.
        # A positive fee is never an account balance or proof of an empty editor.
        costs = [h for h in panel if h.box[0] >= 690 and h.box[1]+h.box[3]/2 < 669]
        if len(empty) != 1 or _unique(costs, _number)["value"] != 0:
            result["qp"] = _value(reason="empty_panel_unconfirmed")
        else:
            result["qp"] = _qp(panel, ocr, enhancement=True)
            result["qp"]["confidence"] = min(result["qp"]["confidence"], round(score, 5),
                                              round(empty[0].score, 5))
        return {**result, "scene": scene}
    # For transfer screens verify the direction and active tab. The top-right
    # selected-card count must never be used as available storage.
    if ((scene == "servant_sale" and not matches("搓丸子整理-贩卖从者页签"))
            or (scene == "servant_storage" and not matches("搓丸子整理-保管室从者已选"))):
        result["servantStorage"] = result["servantInventory"] = _value(reason="tab_unconfirmed")
        return {**result, "scene": "unknown"}
    result["scene"] = scene
    result["servantInventory"] = _meter(ocr, storage=False, anchor=score)
    if scene == "servant_storage":
        result["servantStorage"] = _meter(ocr, storage=True, anchor=score)
    return result


class ResourceReader:
    """Only MaaTaskerPostRecognition on caller-provided pixels. No action executor."""
    def __init__(self, maa_bin=None):
        from maa.controller import CustomController
        from maa.define import LoggingLevelEnum
        from maa.library import Library
        from maa.resource import Resource
        from maa.tasker import Tasker

        class Offline(CustomController):
            def connect(self): return True
            def request_uuid(self): return "offline-raid-resource-reader"
            def get_features(self): return 0
            def reject(self, *args):
                raise RuntimeError("本地读图禁止调用控制器")
            screencap = start_app = stop_app = touch_up = touch_down = touch_move = reject
            click = swipe = input_text = click_key = key_up = key_down = scroll = relative_move = shell = reject

        if maa_bin is not None:
            Library.open(Path(maa_bin).resolve(strict=True))
        self.version = Library.version()
        Tasker.set_stdout_level(LoggingLevelEnum.Off)
        Tasker.set_log_dir("")
        Tasker.set_save_draw(False)
        Tasker.set_save_on_error(False)
        base = ROOT / "assets/resource" if (ROOT / "assets/resource/base").is_dir() else ROOT / "resource"
        resource = Resource()
        resource.use_cpu()
        for layer in ("base", "cn"):
            if not resource.post_bundle(base / layer).wait().succeeded:
                raise RuntimeError(f"无法加载资源包 {layer}")
        if (resource.get_node_data("搓丸子整理-保管室容量") or {}).get("attach", {}).get(
                "capacity_semantics") != "remaining_total":
            raise RuntimeError("未确认保管室容量格式")
        self.tasker = Tasker()
        controller = Offline()
        if not controller.post_connection().wait().succeeded or not self.tasker.bind(resource, controller):
            raise RuntimeError("离线识别器初始化失败")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.tasker.post_stop().wait()

    def read(self, image):
        from maa.pipeline import JAnd, JOCR
        if not isinstance(image, np.ndarray) or image.dtype != np.uint8 or image.ndim != 3 or image.shape[2] != 3:
            raise ValueError("需要三通道 8 位本地截图")
        h, w = image.shape[:2]
        if h < 360 or w * 9 != h * 16:
            raise ValueError("需要至少 360p 的 16:9 截图")
        if h != 720:
            image = cv2.resize(image, (1280, 720), interpolation=cv2.INTER_AREA if h > 720 else cv2.INTER_LINEAR)

        def recognize(kind, params):
            detail = self.tasker.post_recognition(kind, params, image).wait().get()
            if not detail or len(detail.nodes) != 1 or not detail.nodes[0].recognition:
                raise RuntimeError("Maa 未返回识别详情")
            return detail.nodes[0].recognition

        def ocr(roi, line):
            return recognize("OCR", JOCR(roi=roi, only_rec=line, threshold=.5)).all_results or []

        def matches(node):
            return bool(recognize("And", JAnd(all_of=[node])).hit)

        result = inspect_frame(ocr, matches)
        result["pixelSha256"] = hashlib.sha256(image).hexdigest()
        return result

    def read_file(self, path):
        path = Path(path)
        if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp") or not path.is_file():
            raise ValueError("需要本地 PNG、JPEG 或 WebP 截图")
        raw = np.fromfile(path, dtype=np.uint8)
        if not raw.size:
            raise ValueError("文件为空")
        return {"image": path.name, **self.read(cv2.imdecode(raw, cv2.IMREAD_COLOR))}


def confirmed(frames):
    """Corroborate only consecutive, distinct observations. No stale lookup."""
    if len(frames) < 2:
        return {k: _value(reason="two_frames_required") for k in FIELDS}
    a, b = frames[-2:]
    if a["pixelSha256"] == b["pixelSha256"]:
        return {k: _value(reason="duplicate_frame") for k in FIELDS}
    if a["scene"] != b["scene"]:
        return {k: _value(reason="screen_changed") for k in FIELDS}
    return {k: _confirmed(a[k], b[k]) for k in FIELDS}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frames", nargs="+", type=Path)
    parser.add_argument("--maa-bin", type=Path, help="匹配的 MaaFramework 动态库目录")
    args = parser.parse_args(argv)
    try:
        with ResourceReader(args.maa_bin) as reader:
            frames = [reader.read_file(path) for path in args.frames]
            print(json.dumps({"framework": reader.version, "frames": frames, "confirmed": confirmed(frames)},
                             ensure_ascii=False, allow_nan=False))
    except (ValueError, OSError, RuntimeError, ImportError, cv2.error) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
