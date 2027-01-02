"""Only retry an explicitly refused, unstarted battle with two verified HUD readings."""
from math import ceil, isfinite

from .storm_pods import CAPACITY


def confirmed_rejection(receipt):
    if not isinstance(receipt, dict) or receipt.get("stopReason") != "support_unavailable":
        return False
    expected = {"battle": 1, "requested": 1, "completed": 0, "settledTurns": 0}
    return (all(type(receipt.get(k)) is int and receipt[k] == n for k, n in expected.items())
            and "state" in receipt and "battleResult" in receipt
            and all(receipt.get(k) is None for k in
                    ("state", "battleResult", "observedAt", "evidenceAt", "wave", "planIndex"))
            and all(receipt.get(k, {}) == {} for k in ("_frames", "spent", "drops")))


def verify_resources(stage, before, after, elapsed):
    # The first regeneration tick may be imminent. Even allowing every possible
    # tick, a paid entry must be inconsistent with the second reading.
    if not isfinite(elapsed) or not 0 <= elapsed <= 600:
        raise RuntimeError("助战失效后资源核对超时，已停止")
    cost, pods = stage.get("ap"), stage.get("stormPods", 0)
    start, end = before.get("apCurrent"), after.get("apCurrent")
    if (type(cost) is not int or cost <= 0 or type(pods) is not int or pods not in (0, 1)
            or any(type(v) is not int or not cost <= v <= 999 for v in (start, end))):
        raise RuntimeError("无法核实助战失效前后的 AP 或关卡消耗，已停止")
    ticks = ceil(elapsed / 300)
    if not 0 <= end - start <= ticks or end - start + cost <= ticks:
        raise RuntimeError("无法排除已扣除 AP，已停止，不再出击")
    if pods:
        pair = before.get("podsCurrent"), after.get("podsCurrent")
        if any(type(v) is not int or not 1 <= v <= CAPACITY for v in pair) or pair[0] != pair[1]:
            raise RuntimeError("助战失效前后风暴罐库存不一致或无法核实，已停止")
