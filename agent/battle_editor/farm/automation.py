"""One device lease, one verified battle at a time. No replay after an uncertain result."""
from copy import deepcopy
import json
from pathlib import Path
from uuid import uuid4

from ..box_accounts import current
from ..local_runner import options
from ..native_jobs import build_job
from ..project_runner import _checkpoint, _resume, _session
from ..storage import BattleStorage, EditorError
from . import planner
from .routes import available, cn_day, navigation

if __package__.endswith(".battle_editor.farm"):
    from ...mission_solver.data_loader import weekly_entry
    from ...mission_solver.live import next_battle, objective, validate_reading
else:
    from mission_solver.data_loader import weekly_entry
    from mission_solver.live import next_battle, objective, validate_reading


CHECK = "自动周回核验"
SEARCH = (set(planner.LIMITS) - {"count"}) | {"offline", "exclude"}


def _week(day):
    actual, week = weekly_entry()
    if not week or actual.isoformat() != day:
        raise ValueError("周常排期不可用，请刷新国服任务数据并重新预览")
    return week


def _digest(root):
    box = planner._account(root)
    if len(box["servants"]) < 5 or not box["mysticCodes"]:
        raise ValueError("请先导入至少五名自有从者和御主礼装")
    return planner.fingerprint({k: v for k, v in box.items() if k != "warnings"})


def configure(plan, runner, opts):
    weekly = plan.kind == "weekly"
    allowed = SEARCH | {"count", "maxAP", "rotation", "jpEnemyHashes"}
    allowed |= {"questIds", "maxWarId", "weeklyStrategy"} if weekly else {"questId", "phase"}
    if runner.layer != "cn" or not isinstance(opts, dict) or opts.keys() - allowed:
        raise ValueError("自动周回仅支持国服，请检查任务参数")
    for key, low, high in (("count", 1, 999), ("maxAP", 1, 99999)):
        if type(opts.get(key)) is not int or not low <= opts[key] <= high:
            raise ValueError(f"必须提供 {key}，范围 {low}～{high}")
    mode = opts.get("rotation", "reserve")
    if mode not in ("reserve", "replan"):
        raise ValueError("满绊处理方式无效")
    ids = opts.get("questIds") if weekly else [opts.get("questId")]
    limit = opts.get("maxWarId", 0)
    if (type(limit) is not int or not 0 <= limit <= 9999 or ("questIds" in opts and ids is None)
            or (ids is not None and (not isinstance(ids, list) or not 1 <= len(ids) <= 500
                                     or any(type(q) is not int or q < 1 for q in ids)))):
        raise ValueError("关卡或主线范围无效")
    search = {k: v for k, v in opts.items() if k in SEARCH}
    planner.settings("cn", 1, 1, search)
    day = cn_day()
    strategy = opts.get("weeklyStrategy", "native" if weekly else "laplace")
    if strategy not in ("native", "laplace"):
        raise ValueError("周常战斗方式无效")
    stages = available(runner.root, day, ids, min(limit or 101, 101) if strategy == "native" else limit)
    if not weekly:
        stages = {k: s for k, s in stages.items() if "daily" not in s}
    if not stages or (ids and set(ids) - stages.keys()):
        raise ValueError("指定关卡不在今日国服可导航的重复副本范围内")
    hashes = opts.get("jpEnemyHashes", {})
    if (not isinstance(hashes, dict) or hashes.keys() - {str(i) for i in stages if "daily" not in stages[i]}
            or (hashes and strategy != "laplace")
            or any(not isinstance(h, str) or not 1 <= len(h) <= 128 for h in hashes.values())):
        raise ValueError("敌方样本必须逐关指定")
    week = _week(day) if weekly else {}
    goals = [dict(id=str(g["id"]), description=g["description"], count=g["count"]) for g in week.get("missions", [])]
    if weekly and not goals:
        raise ValueError("本周没有可核验的任务")
    plan.entry, plan.action = CHECK, "farm_route_checkpoint"
    plan.count = opts["count"]
    plan.battle_options = deepcopy(opts)
    plan.policy = dict(maxAP=opts["maxAP"], refills={}, flameLimits={}, seals=0, disableRecovery=True)
    _, account = current(runner.root)
    plan.validation = dict(date=day, weekId=week.get("id"), rotation=mode, candidates=len(stages),
                           strategy=strategy, dailyStrategy="native" if weekly else None,
                           goals=goals, account=account and account["label"],
                           manual=[str(g["id"]) for g in week.get("missions", []) if not g["conds"] and not objective(g)])
    if not weekly:
        stage = stages[ids[0]]
        if "phase" in opts and (type(opts["phase"]) is not int or opts["phase"] != stage["phase"]):
            raise ValueError("只允许导航到本关可重复的小节")
        plan.validation["stage"] = stage
        if stage["ap"] * plan.count > opts["maxAP"]:
            plan.blockers.append("自然 AP 上限不足以完成指定场数")
    if not account:
        plan.blockers.append("须先从国服终端核验好友 ID 并导入 BOX")
        return
    plan.route = dict(stages=stages, search=search, hashes=hashes, tag=account["tag"],
                      box=_digest(runner.root), schedule=planner.fingerprint(week))
    if strategy == "laplace":
        try:
            planner.Laplace(planner.PublicData(runner.root, offline=True))
        except EditorError as exc:
            plan.blockers.append(str(exc))


def capped(data, receipt):
    """Translate confirmed reward columns through this exact party, excluding the borrowed slot."""
    if receipt.get("stopReason") != "bond_max":
        return set()
    slots, columns = receipt.get("bondSlots"), receipt.get("bondColumns")
    team = data["team"]
    rows = team["onFieldSvts"] + team["backupSvts"]
    own = [i for i, member in enumerate(rows, 1) if member["supportType"] == "none"]
    if (len(own) != 5 or not isinstance(slots, list) or not slots or not isinstance(columns, list)
            or any(type(i) is not int for i in slots + columns) or len(set(slots)) != len(slots)
            or any(c not in range(1, 6) for c in columns) or [own[c-1] for c in columns] != slots):
        raise ValueError("满绊号位与本场自有从者不一致，保留结算现场")
    return {rows[i-1]["svtId"] for i in slots}


class Route:
    def __init__(self, runner, plan, tasker):
        self.runner, self.plan, self.tasker = runner, plan, tasker
        self.root, self.folder = runner.root, Path(runner.temp.name)
        self.cfg, self.preview = plan.route, plan.validation
        self.weekly = plan.kind == "weekly"
        self.stages = dict(self.cfg["stages"])
        self.saved, self.excluded = {}, set()
        self.done = self.ap = 0
        self.base = options(self.root, "资源包类型", "资源包类型-cn", "cn")
        self.base["资源包配置"]["attach"]["equip_fusion"] = plan.fusion["equip"]
        self.storage = BattleStorage(self.root)

    def update(self, **values):
        with self.runner.lock:
            self.runner.info.setdefault("route", {}).update(values, completed=self.done, apReserved=self.ap,
                                                            stepIndex=self.done,
                                                            requested=self.plan.count, rotatedOut=sorted(self.excluded))
            _checkpoint(self.runner)

    def guard(self, **_):
        if not _resume(self.runner, self.folder):
            raise RuntimeError("自动周回已停止")
        _, bound = current(self.root)
        if not bound or bound["tag"] != self.cfg["tag"]:
            raise ValueError("已绑定的 BOX 账号发生变化")
        if cn_day() != self.preview["date"]:
            raise ValueError("国服日期变化，请重新读取任务和当日关卡")

    def post(self, entry, overrides):
        self.guard()
        with self.runner.lock:
            if self.runner.stop.is_set():
                raise RuntimeError("已停止")
            job = self.tasker.post_task(entry, [self.base, *overrides])
        if not job.wait().succeeded or self.runner.stop.is_set():
            raise RuntimeError(f"未确认「{entry}」成功，未重试")

    def screen(self, step, stage=None):
        token = uuid4().hex
        attach = dict(step=step, nonce=token, day=self.preview["date"], weekId=self.preview["weekId"] or 0)
        self.update(stage=step)
        entry, overrides = CHECK, []
        if stage:
            entry, overrides, select = navigation(self.root, stage)
            attach["select"] = select
            end = "迦门-副本选择完毕" if "daily" in stage else "关卡选择-确认进入助战界面"
            overrides.append({end: {"next": [CHECK]}})
        path = self.folder / "route.json"
        path.unlink(missing_ok=True)
        self.post(entry, [*overrides, {CHECK: {"attach": attach}}])
        result = json.loads(path.read_text("utf8")) if path.is_file() else {}
        if result.get("nonce") != token:
            raise RuntimeError(f"未取得本次 {step} 画面核验结果")
        return result

    def read(self, old=None):
        if planner.fingerprint(_week(self.preview["date"])) != self.cfg["schedule"]:
            raise ValueError("周常排期已变化")
        remaining = self.screen("weekly").get("remaining")
        validate_reading(self.preview["goals"], remaining, old)
        self.update(remaining=remaining)
        return remaining

    def prepare(self, stage):
        self.guard()
        qid, phase = stage["questId"], stage["phase"]
        previous = self.saved.get(qid)
        if previous and previous["party"] == stage.get("party") and not self.excluded.intersection(previous["owned"]):
            return previous["project"]
        opts = deepcopy(self.cfg["search"])
        opts["exclude"] = sorted(self.excluded.union(opts.get("exclude", ())))
        if str(qid) in self.cfg["hashes"]:
            opts["jpEnemyHash"] = self.cfg["hashes"][str(qid)]
        rotation = dict(party=stage.get("party"), mode=self.preview["rotation"], stage=stage,
                        pinned=previous and previous["pinned"])
        native = self.weekly and ("daily" in stage or self.preview["strategy"] == "native")
        if native:
            result = planner.weekly_team(self.root, stage, opts, rotation)
        else:
            result = planner.plan(self.root, "cn", qid, phase, opts, rotation=rotation, notify=self.guard)
        self.guard()
        data = result["data"]
        if data["_maaWeekly" if native else "_maaFarm"]["boxDigest"] != self.cfg["box"]:
            raise ValueError("BOX 已变化，未创建作业")
        team = data["team"]
        owned = {m["svtId"] for m in team["onFieldSvts"] + team["backupSvts"] if m["supportType"] == "none"}
        if self.excluded.intersection(owned):
            raise ValueError("新队伍仍含满绊成员")
        name = f"Farm-CN-{qid}-{uuid4().hex[:12]}.json"
        project = self.storage.save_battle(name, data, create=True)
        self.saved[qid] = dict(project=project, pinned=result["pinned"], owned=owned, party=stage.get("party"))
        return project

    def battle(self, stage, project):
        data = project["data"]
        args = dict(kind="battle", fusion=self.plan.fusion, options=dict(count=1, automatic=True, stopOnBondMax=True))
        native = self.weekly and "_maaWeekly" in data
        child = build_job(self.runner, args, project, weekly_native=native)
        if child.blockers:
            raise ValueError("，".join(child.blockers))
        self.screen("home")
        self.screen("support", stage)
        self.guard()
        if native:
            if _digest(self.root) != self.cfg["box"]:
                raise ValueError("BOX 与预览不一致")
        else:
            planner.check_saved(self.root, "cn", data, 1)
        if self.weekly and planner.fingerprint(_week(self.preview["date"])) != self.cfg["schedule"]:
            raise ValueError("求解后周常排期已变化，未出击")
        if self.storage.read_battle(child.name)["hash"] != child.hash:
            raise ValueError("自动作业在启动前已改变")
        with self.runner.lock:
            (self.folder / "progress.json").unlink(missing_ok=True)
            self.runner.info["route"].pop("stopReason", None)
            (self.folder / "policy.json").write_text(json.dumps(child.snapshot), "utf8")
            self.ap += stage["ap"]
            self.update(stage="battle", battle=self.done+1, stepName=child.name)
        self.post(child.entry, [child.override])
        receipt = json.loads((self.folder / "progress.json").read_text("utf8"))
        if (type(receipt.get("completed")) is not int or receipt["completed"] != 1
                or receipt.get("battleResult") != "victory"
                or receipt.get("stopReason") not in (None, "bond_max")):
            raise RuntimeError("未确认单场胜利和羁绊结算，禁止自动重试")
        self.done += 1
        self.update(stage="settlement")
        full = capped(data, receipt)
        if full:
            self.excluded.update(full)
            self.update(stage="bond_max")
            self.post("结束战斗_不回主界面", [{"结算-羁绊满停止": {"enabled": False}}])
            self.update(stage="settled", stopReason=None)
        self.post("回主界面", [])
        self.screen("home")

    def run(self):
        self.update(stage="start", weekId=self.preview["weekId"])
        if self.screen("account").get("tag") != self.cfg["tag"] or _digest(self.root) != self.cfg["box"]:
            raise ValueError("账号或 BOX 与预览不一致")
        remaining = self.read() if self.weekly else None
        while True:
            self.guard()
            if self.weekly:
                if not any(remaining.values()):
                    break
                stage = next_battle(self.preview["date"], self.preview["goals"], remaining, self.stages)
            elif self.done == self.plan.count:
                break
            else:
                stage = self.preview["stage"]
            if self.done >= self.plan.count or self.ap + stage["ap"] > self.plan.policy["maxAP"]:
                raise ValueError("场数或自然 AP 预算不足，周常仍有未完成目标")
            self.update(stage="planning", questId=stage["questId"])
            project = self.prepare(stage)
            self.battle(stage, project)
            if self.weekly:
                after = self.read(remaining)
                if not any(after[k] < remaining[k] for k in stage["targets"]):
                    raise ValueError("本场目标进度未增加，暂停以避免重复消耗 AP")
                remaining = after
        self.update(stage="done", stopReason=None)


def run_route(runner, plan):
    with runner.lock:
        runner.info.update(status="running")
    with _session(runner, plan) as tasker:
        Route(runner, plan, tasker).run()
