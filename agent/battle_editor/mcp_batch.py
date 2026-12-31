"""One explicitly approved MCP run at a time, with a verified continuation cursor."""
from copy import deepcopy
import json
import re

from . import run_history
from .box_accounts import current
from .storage import digest, project_identity

_SIZE = 999
_COUNT = "原生自动战斗次数"
_TASKS = ("日常战斗", "迦勒底之门", "芥雏子学姐连续代打")
_REFILLS = {"吃苹果", "消耗完后吃其他苹果", "铜苹果一次拉满", "本次苹果使用上限",
            *(f"苹果优先级{i}" for i in range(1, 5))}


def _split(target):
    if not isinstance(target, str) or not re.fullmatch("[1-9][0-9]*", target):
        raise ValueError("target 须为不带前导零的十进制正整数字符串")
    if len(target) <= 3:
        return int(target), "0"
    # Avoid Python's digit limit on converting untrusted decimal strings to ints.
    digits, borrow = list(target), _SIZE
    for i in range(len(digits) - 1, -1, -1):
        carry, digit = divmod(int(digits[i]) - borrow, 10)
        digits[i], borrow = str(digit), -carry
        if not borrow:
            break
    return _SIZE, "".join(digits).lstrip("0")


def _profile(runner):
    home = current(runner.root)[0] if runner.layer == "cn" else runner.root
    return project_identity(home)


def _set_count(options, key, count):
    value = options.get(key, count)
    if type(value) is not int or value != count:
        raise ValueError(f"{key} 与本批 {count} 场冲突，请省略或提供相同的整数")
    options[key] = count


def _normalize(request, count):
    options = request.setdefault("options", {})
    if not isinstance(options, dict) or "stormPodExchange" in options:
        raise ValueError("分批周回不允许自动兑换风暴罐")
    if request["kind"] == "battle":
        _set_count(options, "count", count)
        limits = options.get("limits", {})
        if not isinstance(limits, dict):
            raise ValueError("请重新核对本批资源上限")
        # A local policy only caps spending. Every batch needs a positive, explicit grant.
        options["limits"] = {"refills": {}, "flameLimits": {}, "seals": 0, "disableRecovery": True, **limits}
        return
    tasks = options.get("tasks")
    if (request["kind"] != "project" or not isinstance(tasks, list) or len(tasks) != 1
            or not isinstance(tasks[0], dict) or tasks[0].get("name") not in _TASKS):
        raise ValueError("分批周回仅支持已存方案或一个原生当前关卡、自由本、日常本任务")
    fields = tasks[0].setdefault("options", {})
    if not isinstance(fields, dict) or fields.get("battle_mode", "native") != "native":
        raise ValueError("分批周回需要原生自动战斗")
    _set_count(fields, _COUNT, count)


def _identity(plan, count):
    """Use the compiled task, including default quest/team settings and any local file versions."""
    if plan.kind == "battle":
        if plan.count != count or plan.policy.get("stormPodExchange"):
            raise ValueError("无法核对分批周回的本批场次或兑换设置")
        scope = [plan.name, plan.hash, plan.battle_options]
    else:
        step, = plan.steps
        if step.bbc or step.options.get(_COUNT) != count:
            raise ValueError("无法核对项目任务的原生周回场次")
        fixed = {k: v for k, v in step.options.items() if k != _COUNT and k not in _REFILLS}
        scope = [step.name, step.entry, fixed, step.files]
    return digest(json.dumps([plan.kind, plan.fusion, scope], ensure_ascii=False, sort_keys=True,
                             allow_nan=False, separators=(",", ":")).encode())


class BatchTracker:
    """No live launch permissions or task arguments are carried in the history cursor."""

    def __init__(self, runner):
        self.runner = runner

    def prepare(self, request):
        if "target" not in request and "afterRunId" not in request:
            return request, None
        request = deepcopy(request)
        if "afterRunId" in request:
            if "target" in request:
                raise ValueError("target 与 afterRunId 只能选择一个")
            previous = request.pop("afterRunId")
            old, cursor = self._verified(previous)
            if request["kind"] != old["kind"]:
                raise ValueError("任务类型与上批不符")
            target = _split(cursor["target"])[1]
            if target == "0":
                raise ValueError("目标已完成，无剩余场次")
            batch = {"afterRunId": previous, "task": cursor["task"]}
        else:
            target = request.pop("target")
            batch = {}
        count, _ = _split(target)
        _normalize(request, count)
        return request, {**batch, "target": target, "count": count}

    def bind(self, plan, batch):
        if batch is None:
            return None
        task = _identity(plan, batch["count"])
        if "task" in batch and task != batch["task"]:
            raise ValueError("方案版本、关卡或队伍设置与上批不符，请重新设置目标")
        return {**batch, "task": task, "profile": _profile(self.runner)}

    @staticmethod
    def describe(plan):
        data = plan.mcp_batch
        return {**{k: data[k] for k in ("target", "count", "afterRunId") if k in data},
                "remaining": _split(data["target"])[1],
                "note": "余数仅为预计值。整批完成后用 batch_remainder 核对，下一批须重新预检和确认额度。"}

    def launched(self, plan, result):
        if getattr(plan, "mcp_batch", None):
            return {**result, "batch": self.describe(plan)}
        return result

    def _verified(self, run_id):
        old = run_history.read(self.runner, run_id, latest=True, include_batch=True)
        cursor = old.get("_batch")
        if (not isinstance(cursor, dict) or cursor.get("profile") != _profile(self.runner)
                or not cursor.get("task") or old.get("stormPodExchange")):
            raise ValueError("未找到本账号可核对的分批周回记录")
        count, _ = _split(cursor.get("target"))
        progress = old["progress"]
        if (old["status"] != "completed" or old["endedAt"] is None or progress.get("stopReason")
                or cursor.get("count") != count or type(progress.get("completed")) is not int
                or progress["completed"] != count):
            raise ValueError("本批未完整结束或缺少胜场回执，不能带入余数")
        if old["kind"] == "project":
            if (old["requested"] != 1 or progress.get("stepIndex") != 1 or progress.get("stepsCompleted") != 1
                    or progress.get("stepName") not in _TASKS
                    or old["options"].get("tasks") != [progress["stepName"]]):
                raise ValueError("项目任务回执与本批不匹配")
        elif old["kind"] != "battle" or old["requested"] != count:
            raise ValueError("周回场次与本批不匹配")
        return old, cursor

    def remainder(self, run_id):
        old, cursor = self._verified(run_id)
        count, remaining = _split(cursor["target"])
        result = dict(kind=old["kind"], runId=run_id, target=cursor["target"], count=count, remaining=remaining)
        if remaining != "0":
            result.update(afterRunId=run_id, nextCount=_split(remaining)[0],
                          note="以 afterRunId 代替 target，重新提交同一任务和本批额度预检，不能自动启动。")
        return result
