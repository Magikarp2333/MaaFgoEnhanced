"""编队确认页的标定和证据转换，不加载图像、模板或运行时会话。"""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

if __package__ and __package__.endswith(".modules.formation"):
    from ...battle.core.models import Confidence, FormationSlot, REQUIRED_FRAME_COUNT, UNCONFIGURED_RESERVE_REASON
else:
    from battle.core.models import Confidence, FormationSlot, REQUIRED_FRAME_COUNT, UNCONFIGURED_RESERVE_REASON


@dataclass(frozen=True)
class FormationCalibration:
    """只接受有明确标定记录的阈值；缺少标定时保留诊断候选，身份为未知。

    page/support 沿用原编队页面判断。通用头像阈值没有默认值，不能直接
    使用 Chaldea 少候选时的 FACE_THRESHOLD。配置位于采集节点 attach，
    不新增用户配置界面；离线评估工具也使用同一配置。
    """

    calibration_id: str = "unverified"
    verified: bool = False
    template_family: str = "NarrowFigures"
    identity_threshold: float | None = None
    identity_margin: float | None = None
    identity_crop: tuple = ()       # 可选模板局部 [left, top, right, bottom]，归一化到 0..1
    class_threshold: float | None = None
    class_margin: float | None = None
    class_roi: tuple = ()          # 相对每个 SLOT_ROIS 左上角的区域
    class_templates: tuple = ()    # (视觉职阶, (相对资源图片路径, ...))
    class_groups: tuple = ()       # (视觉职阶, (目录职阶, ...))，不擅自合并特殊职阶

    @classmethod
    def parse(cls, data):
        if not isinstance(data, dict):
            raise ValueError("formation calibration must be an object")
        fields = dict(data)
        if not isinstance(fields.get("calibration_id", "unverified"), str):
            raise ValueError("calibration_id must be a string")
        if fields.get("template_family", "NarrowFigures") not in {"NarrowFigures", "servant_face"}:
            raise ValueError("unsupported formation template family")
        for key in ("identity_threshold", "identity_margin", "class_threshold", "class_margin"):
            value = fields.get(key)
            if value is not None and (type(value) not in {int, float} or not 0 < value <= 1):
                raise ValueError(f"invalid calibration {key}")
        crop = fields.get("identity_crop", ())
        if crop and (len(crop) != 4
                     or any(type(v) not in {int, float} for v in crop)
                     or not (0 <= crop[0] < crop[2] <= 1 and 0 <= crop[1] < crop[3] <= 1)):
            raise ValueError("identity crop must be normalized template bounds")
        fields["identity_crop"] = tuple(crop)
        for key in ("class_templates", "class_groups"):
            mapping = fields.get(key, {})
            if not isinstance(mapping, dict):
                raise ValueError(f"{key} must be an object")
            pairs = []
            for name, values in mapping.items():
                if not isinstance(name, str) or not name or not isinstance(values, list):
                    raise ValueError(f"invalid {key}")
                if not values or not all(isinstance(v, str) and v for v in values):
                    raise ValueError(f"invalid {key} values")
                if key == "class_templates" and any(
                    Path(v).is_absolute() or ".." in Path(v).parts for v in values
                ):
                    raise ValueError("class template must be a relative resource path")
                pairs.append((name, tuple(values)))
            fields[key] = tuple(pairs)
        roi = fields.get("class_roi", ())
        if roi and (len(roi) != 4 or any(type(v) is not int for v in roi)
                    or roi[0] < 0 or roi[1] < 0 or roi[2] <= 0 or roi[3] <= 0
                    or roi[0] + roi[2] > 187 or roi[1] + roi[3] > 276):
            raise ValueError("class ROI must be inside each formation slot")
        fields["class_roi"] = tuple(roi)
        if type(fields.get("verified", False)) is not bool:
            raise ValueError("verified must be boolean")
        if fields.get("verified"):
            if not fields.get("calibration_id") or fields["calibration_id"] == "unverified":
                raise ValueError("verified calibration requires evidence id")
            if fields.get("identity_threshold") is None or fields.get("identity_margin") is None:
                raise ValueError("verified calibration requires identity thresholds")
            if fields["class_templates"] and (not roi or fields.get("class_threshold") is None
                                               or fields.get("class_margin") is None):
                raise ValueError("class templates require calibrated ROI and thresholds")
        return cls(**fields)

    def accepts_identity(self, ranked):
        """只有已标定、且第一候选与次选分差充分时才确认身份。"""
        return (self.verified and len(ranked) >= 2
                and ranked[0][0] >= self.identity_threshold
                and ranked[0][0] - ranked[1][0] >= self.identity_margin)

    def read_class(self, ranked):
        """ranked 按置信度从高到低排列，不能用图鉴职阶补充视觉证据。"""
        if (self.verified and self.class_threshold is not None and self.class_margin is not None
                and len(ranked) > 1 and ranked[0][0] >= self.class_threshold
                and ranked[0][0] - ranked[1][0] >= self.class_margin):
            return ranked[0][1], Confidence(ranked[0][0], "formation_class_template")
        return None, Confidence(0.0, "class_uncertain")


def verified_slots(layout, expected, servant_info) -> tuple[FormationSlot, ...]:
    """从实际核对结果产生战斗槽位，只用计划区分未配置的候补，不用它补全身份。"""
    if len(layout) != 6:
        raise ValueError("incomplete verified formation layout")
    slots = []
    for index, actual in enumerate(layout, 1):
        kind, sid = actual.get("kind"), actual.get("svt_id")
        support = True if kind == "SUPPORT" else False if kind in {"LOCAL", "EMPTY", "OTHER"} else None
        servant = servant_info(sid) if sid is not None else None
        sid = str(servant["id"]) if servant else str(sid) if type(sid) is int and sid > 0 else None
        identified = kind in {"LOCAL", "SUPPORT"} and sid is not None
        reason = ""
        if (kind == "OTHER" and index >= 4 and not actual.get("hidden_servant")
                and len(expected) == 6 and expected[index - 1]["kind"] == "EMPTY"):
            reason = UNCONFIGURED_RESERVE_REASON
        elif not identified and kind != "EMPTY":
            reason = "unspecified_identity_not_verified"
        score = float(actual.get("identity_score" if support else "score", 0.0))
        slots.append(FormationSlot(
            slot=index, status="empty" if kind == "EMPTY" else "identified" if identified else "unknown",
            servant_id=sid if identified else None, is_support=support,
            identity_confidence=Confidence(score if identified else 0.0, "chaldea_final_verification"),
            catalog_class=servant.get("class") if servant and identified else None,
            best_candidate_id=sid if identified else None,
            best_score=score if identified else 0.0,
            matched_template=actual.get("template") or "",
            reason=reason,
            search_scope="chaldea_final_verification",
        ))
    return tuple(slots)


def merge_formation_frames(frames, *, max_frames=REQUIRED_FRAME_COUNT):
    """各帧独立截图全部同意才能确认；相同 ID 的灵衣变化不制造身份分差。

    单帧时退化为直接采纳该帧结论（无跨帧投票，安全性由阈值余量保证）。"""
    if not frames or len(frames) > max_frames or any(
        tuple(s.slot for s in f) != (1, 2, 3, 4, 5, 6) for f in frames
    ):
        raise ValueError("incomplete_formation_frames")
    merged = []
    for observations in zip(*frames):
        last = observations[-1]
        same_identity = len({(s.status, s.servant_id) for s in observations}) == 1
        same_class = len({s.class_id for s in observations}) == 1
        same_support = len({s.is_support for s in observations}) == 1
        identity_ok = same_identity and same_support
        merged.append(replace(
            last,
            status=last.status if identity_ok else "unknown",
            servant_id=last.servant_id if identity_ok else None,
            catalog_class=last.catalog_class if identity_ok else None,
            is_support=last.is_support if same_support else None,
            class_id=last.class_id if same_class else None,
            class_confidence=min((s.class_confidence for s in observations), key=lambda c: c.value)
            if same_class else Confidence(0.0, "class_frame_disagreement"),
            identity_confidence=min((s.identity_confidence for s in observations), key=lambda c: c.value)
            if identity_ok else Confidence(0.0, "identity_frame_disagreement"),
            consistent_frames=len(frames) if identity_ok and last.status != "unknown" else 0,
            reason=last.reason if identity_ok else "formation_frame_disagreement",
        ))
    return tuple(merged)
