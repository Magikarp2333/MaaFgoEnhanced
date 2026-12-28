"""御主礼装 ID、图标候选和确认规则。不加载图像或执行设备操作。"""
from dataclasses import dataclass


def extract_mystic_code_id(share_data):
    """兼容编辑器/Chaldea 与旧版顶层格式；0/null 表示未指定。"""
    if not isinstance(share_data, dict):
        raise ValueError("invalid_chaldea_team: 编队数据必须是对象")
    team = share_data.get("team")
    team_code = team.get("mysticCode") if isinstance(team, dict) else None
    legacy_code = share_data.get("mysticCode")
    value = None
    for code, key in ((team_code, "mysticCodeId"), (legacy_code, "id")):
        if code is None:
            continue
        if not isinstance(code, dict):
            raise ValueError("invalid_mystic_code: 御主礼装数据必须是对象")
        value = code.get(key)
        if value is not None:
            break
    if value is None or type(value) is int and value == 0:
        return None
    if type(value) is not int or value <= 0:
        raise ValueError(f"invalid_mystic_code: 无效御主礼装 ID {value!r}")
    return value


@dataclass(frozen=True)
class IconMatch:
    score: float
    center: tuple
    template: str
    primary_score: float | None = None
    area_resampled: bool = False


def icon_sizes(width, height, sx, sy, scales, extra=None):
    """按渲染像素去重，额外面积插值尺寸不覆盖原匹配方式。"""
    sizes = {
        (max(1, round(width * factor * sx)), max(1, round(height * factor * sy))): False
        for factor in scales
    }
    if extra:
        sizes.setdefault((max(1, round(extra[0] * sx)), max(1, round(extra[1] * sy))), True)
    return sizes


def select_match(best, fallback, best_area, covered, *, threshold):
    """常规图标优先。仅在常规匹配和面积插值均未过线时采用衣缘补充结果。"""
    result = best if best is not None and best.score >= threshold else fallback or best
    if best_area is not None and (result is None or best_area.score > result.score):
        result = best_area
    # 原有匹配优先。补充结果保留同一位置的原分，不能单帧放行。
    if covered is not None and (result is None or result.score < threshold):
        return covered
    return result


def confirmed_frame_match(match, threshold):
    """单帧只确认完整图标，内区或衣缘补充结果须另行检查。"""
    return match is not None and match.primary_score is None and match.score >= threshold


@dataclass
class StableMatch:
    threshold: float
    previous: IconMatch | None = None

    def observe(self, current):
        """连续两帧达到阈值且中心偏移不超过 6 像素，采用后一帧坐标。"""
        if current is None or not current.score >= self.threshold:
            self.previous = None
            return None
        last, self.previous = self.previous, current
        if last is not None and max(abs(current.center[i] - last.center[i]) for i in (0, 1)) <= 6:
            return current
        return None
