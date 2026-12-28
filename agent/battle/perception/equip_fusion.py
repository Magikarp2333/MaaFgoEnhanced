"""礼装列表的候选检索与遮挡复核。坐标均在 1280×720 基准图内。"""
from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np


LIST_COLUMNS = (111, 298, 486, 673, 861, 1048)
LIST_SIZE = (147, 56)
RADIUS = 5
FEATURE_SIZE = (24, 8)
MAX_CANDIDATES = 3
MIN_LEAD = 0.04
MIN_FULL_SCORE = 0.60
MIN_PARTIAL_SCORE = 0.70
FLASH_RETRY_SECONDS = 0.15
FLASH_MIN_CANDIDATE = 0.30


def _central(image):
    height, width = image.shape[:2]
    return image[2:height // 2, width // 9:width - width // 9]


def _gray(image):
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def _peak(region, template):
    # TM_CCOEFF_NORMED 对常量模板会给出 1，纯色遮挡不能提供身份证据。
    if cv2.meanStdDev(template)[1].max() < 1.0:
        return 0.0, (0, 0)
    _, value, _, point = cv2.minMaxLoc(
        cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
    )
    return (value, point) if np.isfinite(value) else (0.0, (0, 0))


def _flash_hint(patch, template, minimum):
    """局部明显增亮、其余画面仍相符时才请求新帧。此信号绝不作为命中分数。"""
    if patch.shape != template.shape:
        return False
    delta = _gray(patch).astype(np.int16) - _gray(template)
    bright = delta >= 45
    # 过滤普通渲染抖动、整屏转场以及明暗差异同时遍布画面的错误候选。
    if not 0.03 <= bright.mean() <= 0.35 or (delta <= -55).mean() > 0.05:
        return False
    visible = ~bright
    score, _ = _peak(patch[visible][None, :], template[visible][None, :])
    return score >= minimum


def _flash_offset(region, template, score, point):
    """候选已对齐时先看全图；底部渐变或装备文字遮住下半部时再定位上半部。"""
    h, w = template.shape[:2]
    x, y = point
    if score >= MIN_FULL_SCORE and _flash_hint(region[y:y+h, x:x+w], template, 0.80):
        return point
    # 弱证据只能请求重拍。小范围重定位可修正下半部遮挡造成的纵向偏差。
    if score < FLASH_MIN_CANDIDATE:
        return None
    band = _central(template)
    left = w // 9
    search = region[2:region.shape[0] - h + h // 2, left:-left]
    partial, (u, v) = _peak(search, band)
    # 局部证据面积更小，因此要求未增亮区域与模板更加吻合。
    patch = search[v:v+band.shape[0], u:u+band.shape[1]]
    if partial >= MIN_FULL_SCORE and _flash_hint(patch, band, 0.85):
        return u, v
    return None


def list_flash_center(image, template, result):
    """仅对六列列表低分结果检查闪光，保留疑似目标的原位置。"""
    if (not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3)
            or result is None or result[0] < FLASH_MIN_CANDIDATE):
        return None
    w, h = LIST_SIZE
    cx, cy = result[1]
    x, y = cx - w // 2, cy - h // 2
    if x < 0 or y < 0 or x + w > image.shape[1] or y + h > image.shape[0]:
        return None
    left, top = max(0, x - RADIUS), max(0, y - RADIUS)
    region = image[top:y+h+RADIUS, left:x+w+RADIUS]
    views = template if isinstance(template, tuple) else (template,)
    for view in views:
        if view is not None and view.shape == (h, w, 3):
            offset = _flash_offset(region, view, result[0], (x - left, y - top))
            if offset is not None:
                return left + offset[0] + w // 2, top + offset[1] + h // 2
    return None


def inventory_flash_cells(image, candidates, templates, hits, threshold, scaled_center):
    """只在选定的网格上复查未确认的候选，返回需要重拍的 ID 和设备坐标。"""
    hints = {}
    for (x, y), choices in candidates.items():
        # 一个已确认的格子不能因次选图相似而触发重拍或再记入第二个 ID。
        h, w = templates[choices[0][1]].shape[:2]
        x0, y0 = scaled_center(x - RADIUS, y - RADIUS, w, h)
        x1, y1 = scaled_center(x + RADIUS, y + RADIUS, w, h)
        if any(x0 <= cx <= x1 and y0 <= cy <= y1 for _, (cx, cy), _ in hits.values()):
            continue
        for item_id, name in choices:
            if item_id in hits or item_id in hints:
                continue
            template = templates[name]
            left, top = max(0, x - RADIUS), max(0, y - RADIUS)
            region = image[top:y+h+RADIUS, left:x+w+RADIUS]
            score, point = _peak(region, template)
            if score < threshold:
                offset = _flash_offset(region, template, score, point)
                if offset is not None:
                    hints[item_id] = scaled_center(left + offset[0], top + offset[1], w, h)
    return hints


def _bottom_review(region, template, threshold):
    """按画幅比例取中央偏上的画面，灰度定位后原位核对颜色。"""
    h, w = template.shape[:2]
    left, right = round(39 * w / 237), round(194 * w / 237)
    end = round(56 * h / 68)
    crop = template[:end, left:right]
    # 两幅图裁去同样的边缘，局部坐标就能直接用作完整模板的左上角。
    search = region[:region.shape[0] - h + end, left:region.shape[1] - w + right]
    gray, (x, y) = _peak(_gray(search), _gray(crop))
    if gray >= 0.90:
        actual = search[y:y + end, x:x + right - left]
        color, _ = _peak(actual, crop)
        if color >= threshold:
            return min(gray, color), (x, y)
    return None


@lru_cache(maxsize=4)
def _art_mask(h, w, bottom):
    """避开等级、左上徽标、左下活动图标及右下角标，贴底时再去掉底部渐变。"""
    mask = np.ones((h, w), dtype=np.uint8)
    mask[:2] = 0
    mask[:round(0.45 * h), :round(0.23 * w)] = 0
    mask[round(0.60 * h):, :round(0.40 * w)] = 0
    mask[round(0.50 * h):, round(0.82 * w):] = 0
    if bottom:
        mask[round(0.75 * h):] = 0
    return mask


def _masked_review(region, template, threshold, bottom):
    """只用未遮挡的画面做归一化相关匹配。灰度峰值和颜色证据必须对齐。"""
    h, w = template.shape[:2]
    mask = _art_mask(h, w, bottom)
    gray = _gray(template)
    if cv2.meanStdDev(gray, mask=mask)[1][0, 0] < 2.0:
        return None
    scores = cv2.matchTemplate(_gray(region), gray, cv2.TM_CCOEFF_NORMED, mask=mask)
    scores[~np.isfinite(scores)] = -1.0
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < threshold:
        return None
    actual = region[y:y + h, x:x + w]
    # 只核对一个位置。按原 BGR 三通道保留掩膜内的像素，避免再做一次滑窗。
    visible = mask.astype(bool)
    color, _ = _peak(actual[visible][None, :], template[visible][None, :])
    if color >= threshold:
        return min(score, color), (x, y)
    return None


def verify(region, template, threshold, *, cut_top=0, bottom=False):
    """先核对完整模板。遮挡分支在同一位移验证彩色图和灰度细节。"""
    h, w = template.shape[:2]
    full, point = _peak(region[cut_top:], template[cut_top:])
    if full >= threshold:
        return full, point

    # 左端徽标。完整区域仍须提供弱证据，裁切后的区域再独立过阈值。
    left = w // 5
    broad = 0.0
    if full >= MIN_FULL_SCORE:
        broad, offset = _peak(region[2:, left:], template[2:, left:])
        if broad >= 0.89:
            return broad, offset

    # 「装备中」黑条可能压住整个下半部。搜索窗口与原图具有相同的位移范围。
    end = h // 2
    upper, (u, v) = _peak(region[2:region.shape[0] - h + end, left:], template[2:end, left:])
    if upper >= 0.90:
        # 防止两张画稿仅上半部相同。装备中文字所在的灰黑横条应实际可见。
        lower = region[v+end:v+h, u:u+w]
        dark = (np.ptp(lower, axis=2) < 32) & (lower.max(axis=2) < 145)
        if dark.mean() >= 0.40:
            actual = _gray(_central(region[v:v+h, u:u+w]))
            detail, _ = _peak(actual, _gray(_central(template)))
            if detail >= (0.85 if full >= MIN_FULL_SCORE else 0.90):
                return upper, (u, v)

    # 不用其他位置的整图分数替局部结果背书，复核失败时仍保留原始低分。
    if full < MIN_FULL_SCORE:
        return full, point
    review = _bottom_review(region, template, threshold) if bottom else None
    # 仓库会评估多组网格相位。仅在至少一块已有局部证据时执行较慢的掩膜匹配。
    if review is None and max(broad, upper) >= MIN_PARTIAL_SCORE:
        review = _masked_review(region, template, threshold, bottom)
    if review is not None:
        _, (x, y) = review
        if (x, y) == point:
            return review
        aligned, _ = _peak(region[y+cut_top:y+h, x:x+w], template[cut_top:])
        if aligned >= MIN_FULL_SCORE:
            return review
    return full, point


def _strip_data(image, roi):
    _, top, _, height = roi
    width, _ = LIST_SIZE
    start, stop = width // 5, width - width // 9
    return np.vstack([
        cv2.resize(_gray(image[top:top+height, x+start:x+stop]), (28, height))
        for x in LIST_COLUMNS
    ])


def _list_band(template):
    width, h = LIST_SIZE
    # 粗定位也要避开左侧徽标，否则受遮挡目标可能进不了后面的复核。
    return cv2.resize(_gray(template[2:h // 2, width // 5:width - width // 9]), (28, h // 2 - 2))


def _list_scores(strips, band, height):
    corr = cv2.matchTemplate(strips, band, cv2.TM_CCOEFF_NORMED).ravel()
    # 每列只保留完整模板能放下的起点，排除跨列拼接处的虚假峰值。
    starts = height - LIST_SIZE[1] + 1
    return np.stack([corr[i+2:i+2+starts] for i in range(0, len(strips), height)])


def best_views(image, templates, roi):
    """多外观共用一次画面裁剪，仅交给精查最有可能的几张图。"""
    strips = _strip_data(image, roi)
    scores = [_list_scores(strips, _list_band(t), roi[3]).max() for t in templates]
    return [templates[i] for i in np.argsort(scores)[::-1][:MAX_CANDIDATES]]


def find_in_list(image, template, roi, threshold):
    """在六列内搜索各自的纵向位置。返回原模板中心，包括裁掉的顶部两行。"""
    roi_x, top, roi_width, height = roi
    width, h = LIST_SIZE
    band = _list_band(template)
    if cv2.meanStdDev(band)[1][0, 0] < 1.0:
        # 无可用的上部纹理时，只允许有内容的原模板回退到整页匹配。
        if cv2.meanStdDev(template[2:])[1].max() < 1.0:
            return 0.0, (0, 0)
        return None
    valid = _list_scores(_strip_data(image, roi), band, height)
    # 同页可能有重复礼装或只在上半部相似的另一张，首选未通过时再核对次峰。
    best = (0.0, (0, 0))
    for _ in range(2):
        col, row = np.unravel_index(valid.argmax(), valid.shape)
        if valid[col, row] < 0.45:
            break
        x, y = LIST_COLUMNS[col], top + int(row)
        left, upper = x - RADIUS, max(top, y - RADIUS)
        region = image[upper:min(top + height, y + h + RADIUS), left:x + width + RADIUS]
        score, (dx, dy) = verify(
            region, template, threshold, cut_top=2, bottom=top + height - (y + h) <= h // 4,
        )
        if score > best[0]:
            best = (score, (left + dx + width // 2, upper + dy + h // 2))
        if score >= threshold:
            return best
        valid[col, max(0, row - h):row + h] = -1

    # 非标准列距或上部有特效时，缩略图只提供方位，必须通过原尺寸完整模板复核。
    # 无目标仍返回低分，让双帧逻辑正常翻页。
    view = image[top:top+height, roi_x:roi_x+roi_width]
    small = cv2.resize(_gray(view), (roi_width // 2, height // 2), interpolation=cv2.INTER_AREA)
    target = cv2.resize(_gray(template[2:]), (width // 2, (h - 2) // 2), interpolation=cv2.INTER_AREA)
    likely, (u, v) = _peak(small, target)
    if likely >= 0.60:
        x, y = u * 2, v * 2 - 2
        left, upper = max(0, x - RADIUS), max(0, y - RADIUS)
        region = view[upper+2:y+h+RADIUS, left:x+width+RADIUS]
        score, (dx, dy) = _peak(region, template[2:])
        if score > best[0]:
            return score, (roi_x + left + dx + width // 2, top + upper + dy + h // 2)
    return best


def _vectors(images):
    data = np.stack([
        cv2.resize(image, FEATURE_SIZE, interpolation=cv2.INTER_AREA) for image in images
    ]).reshape(len(images), -1).astype(np.float32)
    data -= data.mean(axis=1, keepdims=True)
    return data / np.maximum(np.linalg.norm(data, axis=1, keepdims=True), 1e-6)


def features(images):
    """每张模板只建一次索引。全图和无遮挡的上半部各自归一化。"""
    return np.hstack((_vectors(images), _vectors([_central(t) for t in images])))


def shortlist(matrix, variants, patches, positions):
    """按格返回候选，复核前不合并同 ID 的不同格子或外观。"""
    if not patches or not len(variants):
        return {}
    full, upper = np.hsplit(matrix, 2)
    queries, bands = np.hsplit(features(patches), 2)
    scores = np.maximum(queries @ full.T, bands @ upper.T)
    count = min(MAX_CANDIDATES, len(variants))
    indices = np.argpartition(-scores, count - 1, axis=1)[:, :count]
    result = {}
    for position, row, candidates in zip(positions, scores, indices):
        minimum = max(0.48, float(row[candidates].max()) - 0.18)
        matches = [variants[j] for j in candidates if row[j] >= minimum]
        if matches:
            result[position] = matches
    return result


def verify_cells(image, candidates, templates, size, threshold, scaled_center, *, bottom_y):
    """同格不同 ID 近分拒识，同一 ID 的多种外观和多份持有只计一次。"""
    width, height = size
    hits = {}
    for (x, y), choices in candidates.items():
        left, top = max(0, x - RADIUS), max(0, y - RADIUS)
        region = image[top:y+height+RADIUS, left:x+width+RADIUS]
        best = {}
        for item_id, name in choices:
            score, (dx, dy) = verify(
                region, templates[name], threshold, bottom=bottom_y - (y + height) <= height // 4,
            )
            if score >= threshold and score > best.get(item_id, (0,))[0]:
                center = scaled_center(left + dx, top + dy, width, height)
                best[item_id] = (score, center, name)
        ranked = sorted(best, key=lambda key: best[key][0], reverse=True)
        if not ranked:
            continue
        first = ranked[0]
        if len(ranked) > 1 and best[first][0] - best[ranked[1]][0] < MIN_LEAD:
            continue
        if best[first][0] > hits.get(first, (0,))[0]:
            hits[first] = best[first]
    return hits
