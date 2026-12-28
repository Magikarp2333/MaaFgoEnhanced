"""终章地图与地点列表共用的地名判定及地图补点。"""

import json

import numpy as np
from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

if __package__ and __package__.endswith(".custom"):
    from ..modules.events import finale
else:
    from modules.events import finale

ATLAS_SPOTS = finale.ATLAS_SPOTS
_edge_position = finale.edge_position
label_key = finale.label_key


def _labels(result):
    return finale.merge_labels(result.filtered_results) if result and result.hit else []


def _project(target, labels):
    """用同屏其他完整地名估计缩放和平移。参照点不足或相互矛盾时不推算。"""
    anchors = finale.projection_anchors(target, labels)
    if anchors is None:
        return None

    # 保留原 NumPy 运算与舍入顺序，避免改变临界点的局部 OCR 搜索区域。
    def position(name):
        return np.array(finale.atlas_position(name))

    atlas = np.array([position(name) for name in anchors])
    screen = np.array(list(anchors.values()))
    delta = atlas - atlas.mean(axis=0)
    scale = (delta * (screen - screen.mean(axis=0))).sum() / (delta ** 2).sum()
    if scale <= 0 or np.ptp(screen, axis=0).max() < 100:
        return None
    offset = screen.mean(axis=0) - scale * atlas.mean(axis=0)
    if np.linalg.norm(atlas * scale + offset - screen, axis=1).max() > 18:
        return None
    return tuple(map(round, position(target) * scale + offset))


def _local_labels(context, image, predicted, width, height):
    roi = finale.local_roi(predicted, width, height)
    if roi is None:
        return []
    node = "终章-地图地名"
    return _labels(context.clone().run_recognition(node, image, {
        node: {"recognition": {"param": {"roi": roi}}}
    }))


@AgentServer.custom_recognition("finale_map_point")
class FinaleMapPoint(CustomRecognition):
    def analyze(self, context, argv):
        config = (context.get_node_data("终章-地名中心") or {}).get("attach", {})
        target = label_key(config.get("target", ""))
        params = json.loads(argv.custom_recognition_param or "{}") or {}
        if params.get("invalid_target"):
            return None if target else self.AnalyzeResult(box=[0, 0, 1, 1], detail="missing_target")
        if not target:
            return None
        if params.get("retry"):
            foreground = context.run_recognition("终章-补点遮挡", argv.image)
            if foreground is None or foreground.hit:
                return None
            # 缩放后相邻地名可能连在一起。先复用局部识别，地图已移动时再按当前画面找地名。
            if context.get_hit_count("终章-坐标选点"):
                point = self._find(context, argv.image, target, atlas="read")
                if point:
                    return point
        return self._find(context, argv.image, target, params.get("atlas"), params.get("panel", False))

    def _find(self, context, image, target, atlas=None, panel=False):
        point = finale.find_point(
            target, atlas, panel,
            read=lambda node: _labels(context.run_recognition(node, image)),
            read_local=lambda predicted, w, h: _local_labels(context, image, predicted, w, h),
            project=_project,
        )
        return self.AnalyzeResult(**point) if point else None


@AgentServer.custom_action("finale_retry_map_point")
class FinaleRetryMapPoint(CustomAction):
    def run(self, context, argv):
        # 首次打开地点超时仍按配置选关。已点过副本才启用直达，保留仓满返回时的设置。
        if context.get_hit_count("终章-进入副本"):
            if not context.override_pipeline({"终章-重进上次执行": {"enabled": True}}):
                return False
        if context.get_hit_count("终章-换行") and not context.clear_hit_count("终章-换行"):
            return False
        result = context.run_action("终章-打开地点", argv.reco_detail.box)
        return bool(result and result.success)
