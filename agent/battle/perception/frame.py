"""Normalize Maa frames without reordering their existing color channels."""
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
