"""Normalize Maa frames and match templates in scaled screen regions."""
import cv2
import numpy as np


def normalize_frame(image, *, copy=False) -> np.ndarray | None:
    """Keep a view when possible. Formation snapshots must outlive the native buffer."""
    if image is None:
        return None
    if hasattr(image, "to_numpy"):
        image = image.to_numpy()
    array = np.asarray(image)
    if array.size == 0:
        return None
    if array.ndim == 2:
        array = cv2.cvtColor(array, cv2.COLOR_GRAY2BGR)
    elif array.ndim == 3 and array.shape[2] == 4:
        array = array[:, :, :3]
    if array.ndim != 3 or array.shape[2] != 3:
        return None
    return array.astype(np.uint8, copy=copy)


def normalize_screencap(img) -> np.ndarray | None:
    """Legacy actions also accept PIL screenshots and expect writable pixels."""
    if img is not None and not isinstance(img, np.ndarray) and not hasattr(img, "to_numpy"):
        try:
            from PIL import Image
            if isinstance(img, Image.Image):
                img = np.array(img)
        except Exception:
            pass
    return normalize_frame(img)


def scale_template(template, sx, sy):
    """礼物盒和强化按原尺寸截断缩放模板，点击坐标和识别区域则四舍五入。"""
    height, width = template.shape[:2]
    size = max(1, int(width * sx)), max(1, int(height * sy))
    return template if size == (width, height) else cv2.resize(template, size)


def scaled_region(image, roi, px, py):
    """返回裁剪后的画面和左上角在原图中的坐标。"""
    if roi is None:
        return image, 0, 0
    x, y, w, h = roi
    x, y = max(0, px(x)), max(0, py(y))
    w, h = min(px(w), image.shape[1] - x), min(py(h), image.shape[0] - y)
    if w <= 0 or h <= 0:
        return None
    return image[y:y+h, x:x+w], x, y


def match_template(image, template, roi, px, py, threshold, *, mask=None):
    """模板已缩放，返回相关系数和原图中的点击中心。"""
    cropped = scaled_region(image, roi, px, py)
    if cropped is None:
        return None
    region, ox, oy = cropped
    height, width = template.shape[:2]
    if region.shape[0] < height or region.shape[1] < width:
        return None
    if mask is None:
        scores = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
    else:
        scores = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED, mask=mask)
        # 使用遮罩时纯色背景会令归一化分母为零。
        scores[~np.isfinite(scores)] = -1
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < threshold:
        return None
    return float(score), int(ox + x + width // 2), int(oy + y + height // 2)
