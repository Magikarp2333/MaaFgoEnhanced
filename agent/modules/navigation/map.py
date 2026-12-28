"""地图匹配和本次导航的重试预算。预测坐标不授予点击权限。"""
from dataclasses import dataclass
from statistics import median


def iou(a, b):
    xx1, yy1 = max(a[0], b[0]), max(a[1], b[1])
    xx2, yy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, xx2 - xx1) * max(0.0, yy2 - yy1)
    aa = (a[2] - a[0]) * (a[3] - a[1])
    bb = (b[2] - b[0]) * (b[3] - b[1])
    return inter / (aa + bb - inter + 1e-6)


def paired(nx, ny, nw, nh, tx, ty, tw, th):
    """nametag 与 tag 配对判定: tag 左边缘落在 nametag 右侧 40% 区域内, y 方向重叠"""
    return nx + nw * 0.4 <= tx <= nx + nw + 5 and ty < ny + nh and ty + th > ny


def exclusive_matches(scores, threshold):
    """按分数降序分配，一行和一列各使用一次。同分时保留原顺序。"""
    pairs = [(score, i, j) for i, row in enumerate(scores)
             for j, score in enumerate(row) if score >= threshold]
    pairs.sort(key=lambda match: (-match[0], match[1], match[2]))
    assigned, boxes, templates = [], set(), set()
    for score, i, j in pairs:
        if i in boxes or j in templates:
            continue
        assigned.append((i, j, score))
        boxes.add(i)
        templates.add(j)
    return assigned


def swipe_points(center, direction, distance, sign):
    """手指从目标一侧滑向中心。保留原屏幕坐标的逐轴取整。"""
    start = tuple(int(round(center[i] - sign * direction[i] * distance)) for i in (0, 1))
    return start, (int(center[0]), int(center[1]))


@dataclass
class NavigationState:
    empty_limit: int
    wait_limit: int
    stall_limit: int
    empty_count: int = 0
    wait_count: int = 0
    no_progress: int = 0
    last_dist: float | None = None
    last_dir: tuple[float, float] | None = None

    def translation(self, recognized, coords, scale):
        """只用本帧带地图坐标的锚点反推视角。无锚点时不能用旧视角预测。"""
        xs, ys = [], []
        for name, x, y, _score in recognized:
            point = coords.get(name)
            if point is not None:
                xs.append(x - scale * point[0])
                ys.append(y - scale * point[1])
        if not xs:
            self.empty_count += 1
            return None, 0
        self.empty_count = 0
        return (float(median(xs)), float(median(ys))), len(xs)

    @property
    def empty_exhausted(self):
        return self.empty_count >= self.empty_limit

    def retry_location(self):
        """到位但未复核出目标的等待次数按任务累计，不因再次滑动而重置。"""
        self.wait_count += 1
        return self.wait_count < self.wait_limit

    def track_distance(self, distance):
        """距中心缩短超过三像素才算本次滑动有进展。"""
        if self.last_dist is not None and distance >= self.last_dist - 3.0:
            self.no_progress += 1
        else:
            self.no_progress = 0
        self.last_dist = distance
        return self.no_progress < self.stall_limit

    def direction(self, center, target, distance):
        if distance < 1e-6:
            return None
        self.last_dir = ((center[0] - target[0]) / distance, (center[1] - target[1]) / distance)
        return self.last_dir
