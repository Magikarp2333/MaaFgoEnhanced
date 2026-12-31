"""Bridge a mobile CN fixed Grand task to the same checked native job as desktop."""
from pathlib import Path
from types import SimpleNamespace

from ..box_accounts import current
from ..catalog import build_catalog
from ..native_jobs import build_job
from ..storage import BattleStorage, battle_name, within
from ..validation import validate_battle
from . import planner
from .laplace import PublicData
from .mobile import FIELD, PortableEvidence, fixed_meta
from .routes import grand_stage, cn_day

if __package__ and __package__.endswith(".battle_editor.farm"):
    from ...core.run_policy import parse_policy
    from ...modules.farm.storm_pods import CAPACITY, MAX_EXCHANGE
    from ...modules.rewards.refill import ORDINARY_APPLES
else:
    from core.run_policy import parse_policy
    from modules.farm.storm_pods import CAPACITY, MAX_EXCHANGE
    from modules.rewards.refill import ORDINARY_APPLES


def _project(root, name):
    path = root / "config/Battle" / battle_name(name)
    if path.resolve() != path:
        raise ValueError("冠位方案必须是本机普通文件")
    return BattleStorage(root).read_battle(path.name)


def check_android_saved(root, filename, data, count):
    """Require a bound account and fixed-party proof even for non-shop runs."""
    root = Path(root).resolve()
    if _project(root, filename)["data"] != data:
        raise ValueError("手机冠位方案已改变")
    fixed_meta(data)
    if not current(root)[1]:
        raise ValueError("请先核验本机国服好友 ID")
    if FIELD not in data:
        return planner.check_saved(root, "cn", data, count)
    project = dict(data)
    evidence = PortableEvidence(root, project.pop(FIELD))
    forecast = planner._check_saved(root, "cn", project, count, mobile=evidence)
    evidence.formation_limits(project["team"])
    return forecast


def get_android_limits(root, filename, data, policy):
    """Use only the current job's offline tables. Never copy them into public caches."""
    root = Path(root).resolve()
    project = _project(root, filename)
    if (not policy or policy.project != Path(project["path"])
            or policy.digest != project["hash"] or project["data"] != data):
        raise ValueError("编队时手机方案与本次核验的作业不符")
    fixed_meta(data)
    if FIELD in data:
        return PortableEvidence(root, data[FIELD]).formation_limits(data["team"])
    return None  # A fully provisioned phone can use its own desktop-format cache.


def get_android_quest(root, filename, stage):
    """Read the same CN metadata used by the verified job, without network access."""
    root = Path(root).resolve()
    data = _project(root, filename)["data"]
    if fixed_meta(data)["grandStage"] != stage:
        raise ValueError("冠位任务和关卡不符")
    check_android_saved(root, filename, data, 1)
    source = PortableEvidence(root, data[FIELD]) if FIELD in data else PublicData(root, offline=True)
    quest = source.get("quest", stage["questId"], stage["phase"])
    if grand_stage(quest, cn_day()) != stage:
        raise ValueError("当前国服冠位关卡已变化")
    return quest


def prepare_grand(root, name, count, *, limit=None, apples=None, max_pods=None):
    """Construct, but never dispatch, a checked job for the current mobile session."""
    root = Path(root).resolve()
    project = _project(root, name)
    name, data = project["name"], project["data"]
    if type(count) is not int or not 1 <= count <= 999:
        raise ValueError("单批应为 1～999 场")
    if limit is not None:
        if (type(limit) is not int or not 1 <= limit <= MAX_EXCHANGE or count != CAPACITY + limit
                or max_pods is not None and (type(max_pods) is not int or max_pods != count)):
            raise ValueError("清罐时场次和耗罐上限应等于库存容量加本次兑换额度")
        max_pods = count
    elif max_pods is not None and (type(max_pods) is not int or not 0 <= max_pods <= CAPACITY):
        raise ValueError("不兑换时，风暴罐上限不能超过库存容量")
    apples = {} if apples is None else apples
    if (not isinstance(apples, dict) or not set(apples) <= set(ORDINARY_APPLES)
            or any(type(v) is not int or not 0 <= v <= 9999 for v in apples.values())):
        raise ValueError("仅支持金、银、铜、蓝苹果，额度应为 0～9999")
    apples = {k: v for k, v in apples.items() if v}
    account = current(root)[0]
    forecast = check_android_saved(root, name, data, count)
    report = validate_battle({k: v for k, v in data.items() if k != FIELD}, build_catalog(root))
    if not report["valid"]:
        raise ValueError("手机冠位方案校验未通过，请重新核对队伍、礼装和资源")
    if forecast is not None:
        report["grandBondForecast"] = forecast
    # Build the same fixed-party chain, including its support, pod, tea, and
    # capped-bond protections. Android grants never modify desktop preferences.
    settings = within(root / "config/Tactics/projects" / name, root)
    standalone = not settings.exists()
    options = dict(count=count, automatic=True, stopOnBondMax=True,
                   maxStormPods=0 if max_pods is None else max_pods,
                   limits={"refills": {} if standalone else apples})
    if limit is not None:
        options["stormPodExchange"] = limit
    runner = SimpleNamespace(root=root, layer="cn", window=None)
    plan = build_job(runner, {"kind": "battle", "options": options}, project)
    if plan.blockers:
        raise ValueError("、".join(plan.blockers))
    plan.validation = report
    if (account != current(root)[0] or _project(root, name)["hash"] != plan.hash
            or standalone != (plan.snapshot["policy"] is None)):
        raise ValueError("预检时账号、方案或本机额度已改变")
    if standalone and apples:
        parse_policy({"sha256": plan.hash, "refills": apples}, Path(project["path"]))
        plan.snapshot["androidApples"] = dict(apples)
        plan.snapshot["limits"]["refills"] = dict(apples)
        plan.policy["refills"] = dict(apples)
    return plan
