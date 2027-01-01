"""Project-bound resource limits and counters shared by local tasks."""
from collections import Counter
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re

from .paths import instance_root
from .runtime_state import installation_value

ROOT = instance_root()
# The task owner inserts and removes policies. Repeated imports must see the same counters.
ACTIVE: dict[int, "RunPolicy"] = installation_value("policy.active", {})


# Keep the established validation errors and strict integers for existing plans.
def _require(ok, reason):
    if not ok:
        raise ValueError(f"maaTactics: {reason}")


def _fields(value, names):
    _require(isinstance(value, dict) and not value.keys() - set(names.split()), f"字段无效 {str(value)[:120]}")


def _in_range(value, low, high):
    return type(value) is int and low <= value <= high


def _check_label(value):
    _require(isinstance(value, str) and re.fullmatch(r"[\w.+-]{1,64}", value) and value not in (".", ".."),
             "模板名只能使用文字、数字、点、加号、减号和下划线")


@dataclass
class RunPolicy:
    apples: dict = field(default_factory=dict)
    flame_targets: dict = field(default_factory=dict)
    flame_limits: dict = field(default_factory=dict)
    seals: int = 0
    drop_goals: dict = field(default_factory=dict)
    recovery: dict = field(default_factory=dict)
    drops: Counter = field(default_factory=Counter)
    seen: set = field(default_factory=set)
    battle: int = 1
    spent: Counter = field(default_factory=Counter)
    project: Path | None = None
    digest: str = ""
    refill_reserves: dict = field(default_factory=dict)
    storm_exchange: dict | None = None

    def verify(self):
        if self.project:
            _require(hashlib.sha256(self.project.read_bytes()).hexdigest() == self.digest,
                     "周回期间作业已更改，请重新核对本机配置")

    @property
    def reached(self):
        return any(self.drops[k] >= n for k, n in self.drop_goals.items())

    def reserve(self, name, limit):
        # Reserve before a click. A lost confirmation must never grant another attempt.
        self.verify()
        _require(self.spent[name] < limit, f"{name} 本次任务额度已用尽")
        self.spent[name] += 1

    def allowed_flame_slots(self, slots):
        return tuple(i for i in slots if self.flame_targets and self.flame_limits.get(i, 0) > 0)

    def observe(self, counts):
        if self.battle not in self.seen:
            self.seen.add(self.battle)
            self.drops.update(counts)


RunPolicy = installation_value("policy.type", RunPolicy)


def load_policy(param, root=ROOT, *, policy_type=RunPolicy):
    """Resolve a local plan and apply only the restrictions accepted at preview."""
    source = param.get("chaldea_import_source") or param.get("chaldea_import_source_file")
    if not isinstance(source, str) or not source or "://" in source or "chaldea_share" in param:
        return None
    if len(source) > 1024 or any(c in source for c in "*?<>|\0") or source.startswith(("//", "\\\\")):
        return None
    directory = root / "config/Battle"
    candidate = Path(source)
    if not candidate.name or len(candidate.name) > 200 or ":" in candidate.name:
        return None
    if candidate.suffix.lower() != ".json":
        candidate = candidate.with_name(candidate.name + ".json")
    file = directory / candidate if candidate.parent == Path(".") else root / candidate
    if file.parent.resolve() != directory.resolve() or not file.is_file() or file.resolve() != file.absolute():
        return None
    settings = root / "config/Tactics/projects" / file.name
    data = read_settings(settings)
    # A native MCP child is bound to the file and exact permissions that were previewed.
    # Never pick up extra allowances while the controller is connecting.
    folder = os.environ.get("MAAFGO_PROGRESS_DIR")
    snapshot_file = Path(folder) / "policy.json" if folder else None
    exchange = None
    if snapshot_file and snapshot_file.is_file():
        snapshot = json.loads(snapshot_file.read_text("utf-8"))
        exchange = snapshot.get("stormExchange")
        _require(snapshot["name"] == file.name and snapshot["hash"] == hashlib.sha256(file.read_bytes()).hexdigest()
                 and json.dumps(snapshot["policy"]) == json.dumps(data), "作业或资源额度已改变，请重新预览")
        if data is not None:
            parse_policy(data, file, policy_type=policy_type)
        from .device import is_android
        if is_android() and (param.get("farm_strict") is True or param.get("weekly_native") is True):
            from .android_session import verify_snapshot
            verify_snapshot(file, snapshot)
            if data is None:
                apples = snapshot.get("androidApples", {})
                _require(isinstance(apples, dict) and set(apples) <= {"gold", "silver", "copper", "blue"}
                         and all(_in_range(n, 0, 9999) for n in apples.values()), "手机苹果上限无效")
                data = {"sha256": snapshot["hash"], "refills": apples}
        else:
            _require("androidApples" not in snapshot, "不能跨平台复用手机授权")
        data = restrict_policy(data, snapshot["limits"], snapshot["hash"])
    elif param.get("farm_strict") is True or param.get("weekly_native") is True:
        # A saved local cap alone is never permission to use apples in a farm job.
        raise ValueError("自动配队缺少本次任务额度，请重新预览")
    if data is None:
        return None
    policy = parse_policy(data, file, policy_type=policy_type)
    policy.storm_exchange = exchange
    return policy


def read_settings(path):
    if not path.is_file():
        return None
    data = json.loads(path.read_text("utf-8-sig"))
    _require(isinstance(data, dict), "本机资源额度格式无效")
    return data


def restrict_policy(original, limits, digest):
    """A job may lower resource caps, choose drop goals, or disable local recovery."""
    _fields(limits, "refills seals flameLimits drops disableRecovery")
    if not limits:
        return original
    result = dict(original or {"sha256": digest})
    for key in ("refills", "flameLimits"):
        if key in limits:
            values = limits[key]
            _require(isinstance(values, dict) and all(_in_range(n, 0, result.get(key, {}).get(k, 0))
                                                        for k, n in values.items()), f"{key} 超出本机额度")
            # Per-job limits can remove entries or reduce budgets, never reorder local preferences.
            result[key] = {name: values[name] for name in result.get(key, {}) if name in values}
    if "seals" in limits:
        _require(_in_range(limits["seals"], 0, result.get("seals", 0)), "令咒超出本机额度")
        result["seals"] = limits["seals"]
    if "drops" in limits:
        goals = limits["drops"]
        _require(isinstance(goals, dict), "掉落目标格式无效")
        result["drops"] = {**result.get("drops", {})}
        for name, count in goals.items():
            _require(_in_range(count, 1, result["drops"].get(name, 9999)), "不能放宽本机掉落停止目标")
            result["drops"][name] = count
    _require(type(limits.get("disableRecovery", False)) is bool, "恢复开关无效")
    if limits.get("disableRecovery"):
        result.pop("recovery", None)
    return result


def parse_policy(data, file, *, policy_type=RunPolicy):
    _fields(data, "sha256 refills refillReserves flames flameLimits seals drops recovery")
    _require(data.get("sha256") == hashlib.sha256(file.read_bytes()).hexdigest(), "作业已更改，本机资源额度未重新确认")
    policy = policy_type(seals=data.get("seals", 0), project=file, digest=data["sha256"])
    _require(_in_range(policy.seals, 0, 3), "令咒额度必须在 0～3 之间")
    for key, result, low, high in (("refills", policy.apples, 0, 9999), ("flames", policy.flame_targets, 11, 15),
                                   ("refillReserves", policy.refill_reserves, 0, 999999),
                                   ("flameLimits", policy.flame_limits, 0, 5), ("drops", policy.drop_goals, 1, 9999)):
        values = data.get(key, {})
        _require(isinstance(values, dict) and len(values) <= 100, f"{key} 设置无效")
        for name, value in values.items():
            _require(_in_range(value, low, high), f"{key} 数量无效")
            if key == "refills":
                _require(name in ("gold", "silver", "blue", "copper", "colorful"), "补体类型无效")
            elif key == "refillReserves":
                _require(name in ("gold", "silver", "blue", "copper"), "库存底线仅适用于普通苹果")
            elif key == "drops":
                _check_label(name)
            else:
                _require(name.isascii() and name.isdigit() and 0 < int(name) <= (6 if key == "flameLimits" else 10**9),
                         "羁绊从者 ID 或位置无效")
                name = int(name)
            result[name] = value
    if policy.refill_reserves:
        _require(all(not limit or name in policy.refill_reserves for name, limit in policy.apples.items()),
                 "启用库存底线时禁止圣晶石，每种启用的苹果均需指定保留数量")
        # Caller-supplied per-job limits may change insertion order. Keep gold
        # ahead of silver whenever inventory protection is enabled.
        policy.apples = {k: policy.apples[k] for k in ("gold", "silver", "blue", "copper") if k in policy.apples}
    if "recovery" in data:
        recovery = data["recovery"]
        _fields(recovery, "layer launcher frozenSeconds")
        _require(recovery.get("layer") in ("cn", "jp") and type(recovery.get("launcher", False)) is bool,
                 "游戏重启设置无效")
        if "frozenSeconds" in recovery:
            _require(_in_range(recovery["frozenSeconds"], 45, 600), "卡死检测需连续 45～600 秒")
        policy.recovery = recovery
    return policy
