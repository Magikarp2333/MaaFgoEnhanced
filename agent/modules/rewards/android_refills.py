"""One set of Android apple counters for a root task, including pre-battle AP prompts."""
from threading import RLock

from .refill import ORDINARY_APPLES, PREFIX, RefillUnconfirmed, priority_order

if __package__ and __package__.endswith(".modules.rewards"):
    from ...core.device import is_android
    from ...core.run_policy import ACTIVE, RunPolicy
    from ...core.runtime_state import installation_value
else:
    from core.device import is_android
    from core.run_policy import ACTIVE, RunPolicy
    from core.runtime_state import installation_value


_JOBS = installation_value("android.refills.jobs", {})
_LOCK = installation_value("android.refills.lock", RLock())
_FIELDS = {f"limit_{apple}" for apple in ORDINARY_APPLES}


def _limits(settings):
    if (settings.get("android_limited") is not True or settings.get("preferred") != "custom"
            or settings.get("maximize", False) is not False
            or {key for key in settings if key.startswith("limit_")} != _FIELDS
            or any(type(settings[key]) is not int or not 0 <= settings[key] <= 9999 for key in _FIELDS)):
        raise RefillUnconfirmed("安卓苹果使用上限无效，请核对四种苹果的数量和顺序")
    return tuple((apple, settings[f"limit_{apple}"]) for apple in priority_order(settings)
                 if settings[f"limit_{apple}"] > 0)


def limited_policy(context, settings=None):
    """Read the PI selection. Never let a nested repeat reset or expand its parent allowance."""
    if settings is None:
        node = context.get_node_data(PREFIX + "执行") or {}
        settings = node.get("attach", {})
    if not isinstance(settings, dict) or any(not isinstance(key, str) for key in settings):
        raise RefillUnconfirmed("无法读取安卓苹果用量")
    requested = "android_limited" in settings or any(key.startswith("limit_") for key in settings)
    if not is_android():
        if requested:
            raise RefillUnconfirmed("安卓苹果额度不能作为桌面任务授权")
        return None
    root = context.get_task_job().job_id
    if type(root) is not int or root <= 0:
        raise RefillUnconfirmed("无法核对安卓任务编号，已停止补体")
    with _LOCK:
        previous = _JOBS.get(root)
        active = ACTIVE.get(root)
        if not requested:
            if previous is None:
                return None
            # A verified job can override the action with its own policy.
            if not active or settings.get("preferred") != "custom" or settings.get("maximize"):
                raise RefillUnconfirmed("安卓苹果额度已丢失，已停止补体")
            limits = previous[0]
        else:
            limits = _limits(settings)
        if previous and previous[0] != limits:
            raise RefillUnconfirmed("任务中途修改了苹果用量或顺序，已停止补体")
        policy = previous[1] if previous else RunPolicy(apples=dict(limits))
        if active is not None and active is not policy:
            # Navigation may have spent apples before the repeat loaded the
            # verified plan. Keep one counter even if the repeat later exits.
            active.apples = {key: min(n, active.apples[key]) for key, n in policy.apples.items()
                             if active.apples.get(key, 0) > 0}
            if active.spent is not policy.spent:
                active.spent.update(policy.spent)
            policy = active
        _JOBS[root] = (limits, policy)
        return policy


def reserve(context, policy, apple):
    root = context.get_task_job().job_id
    with _LOCK:
        job = _JOBS.get(root)
        if not job or job[1] is not policy or ACTIVE.get(root, policy) is not policy:
            raise RefillUnconfirmed("任务的补体额度已失效")
        try:
            policy.reserve(apple, min(dict(job[0]).get(apple, 0), policy.apples.get(apple, 0)))
        except ValueError as exc:
            raise RefillUnconfirmed(str(exc)) from exc


def finish(root):
    with _LOCK:
        _JOBS.pop(root, None)
