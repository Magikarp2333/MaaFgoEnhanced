"""Battle integration for shared resource limits, progress and native overrides."""
from ..core.tactics import require

if __package__ and __package__.endswith(".battle.runtime"):
    from ...core import run_policy as _shared
else:
    from core import run_policy as _shared


ROOT = _shared.ROOT
ACTIVE = _shared.ACTIVE
read_settings = _shared.read_settings
restrict_policy = _shared.restrict_policy


class RunPolicy(_shared.RunPolicy):
    """Publish only after committing the reservation, even if reporting fails."""

    def reserve(self, name, limit):
        super().reserve(name, limit)
        from .progress import publish
        publish(spent=dict(self.spent))


def load_policy(param, root=ROOT):
    return _shared.load_policy(param, root, policy_type=RunPolicy)


def parse_policy(data, file):
    return _shared.parse_policy(data, file, policy_type=RunPolicy)


def verify_raid_policy(policy):
    """Require an explicit per-batch budget, including zero, for guarded CN raids."""
    require(policy is not None and not policy.recovery and not policy.seals
            and not any(policy.flame_limits.values()), "七柱周回须明确额度，禁止重启、令咒及梦火")
    enabled = [key for key, count in policy.apples.items() if count]
    require(len(enabled) <= 1 and all(key in ("gold", "silver", "copper") and
                                     policy.refill_reserves.get(key, 0) >= 100 for key in enabled),
            "七柱批次仅可启用一种已核实的金、银或铜苹果，至少保留100")


def count_icons(image, icons, threshold=.91):
    """Count visible icons once per cell. Stack size text is intentionally ignored."""
    import cv2
    counts = {}
    for key, icon in icons.items():
        field = image[105:365 if key == "ce5" else 594, 55:1225]
        h, w = icon.shape[:2]
        require(8 <= h <= field.shape[0] and 8 <= w <= field.shape[1], "掉落模板尺寸无效")
        scores = cv2.matchTemplate(field, icon, cv2.TM_CCOEFF_NORMED)
        hits = 0
        while hits < 64:
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            if score < threshold:
                break
            hits += 1
            scores[max(0, y-h+1):y+h, max(0, x-w+1):x+w] = -1
        counts[key] = hits
    return counts


def overrides(policy):
    result = {}
    if policy.drop_goals:
        for name in ("作战成功_结束战斗", "作战成功_结束战斗_继续"):
            result[name] = {"action": {"type": "Custom", "param": {"custom_action": "tactical_loot"}},
                            "on_error": []}
    if any(policy.apples.values()):
        result["全局-战前吃体力"] = {
            "recognition": {"type": "And", "param": {"all_of": ["全局-苹果接续-列表"]}},
            "next": ["全局-苹果接续-执行"]}
        result["全局-苹果接续-执行"] = {"attach": {"preferred": "custom"}}
        if policy.refill_reserves:
            result["全局-苹果接续-执行"]["attach"]["reserve_required"] = True
    else:
        # A bound policy with an empty refill map must override any desktop choice.
        result["全局-战前吃体力"] = {"next": ["全局-苹果接续-普通苹果耗尽"]}
    return result
