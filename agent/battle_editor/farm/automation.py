"""One device lease, one verified battle at a time. No replay after an uncertain result."""
from copy import deepcopy
import json
from pathlib import Path
from time import monotonic
from uuid import uuid4

from ..box_accounts import current
from .. import weekly_progress
from ..local_runner import options, write_policy
from ..native_jobs import build_job, configure_storm_budget
from ..project_runner import _checkpoint, _resume, _session
from ..storage import BattleStorage, EditorError
from . import planner, repair
from .routes import available, cn_day, daily_stages, grand_stage, navigation

if __package__.endswith(".battle_editor.farm"):
    from ...modules.farm.support_recovery import confirmed_rejection, verify_resources
    from ...mission_solver.data_loader import weekly_entry
    from ...mission_solver.live import next_battle, objective, validate_reading
else:
    from modules.farm.support_recovery import confirmed_rejection, verify_resources
    from mission_solver.data_loader import weekly_entry
    from mission_solver.live import next_battle, objective, validate_reading


CHECK = "自动周回核验"
SEARCH = (set(planner.LIMITS) - {"count"}) | {"offline", "exclude"}


def _week(day):
    actual, week = weekly_entry()
    if not week or actual.isoformat() != day:
        raise ValueError("周常排期不可用，请刷新国服任务数据并重新预览")
    return week


def _digest(root, *, box=None, repair_mystic=False, group=None):
    box = planner._account(root, group) if box is None else box
    if len(box["servants"]) < 5 or (not box["mysticCodes"] and not repair_mystic):
        raise ValueError("请先导入至少五名自有从者和御主礼装")
    return planner.fingerprint({k: v for k, v in box.items() if k != "warnings"})


def configure(plan, runner, opts):
    weekly = plan.kind == "weekly"
    allowed = SEARCH | {"count", "maxAP", "rotation", "jpEnemyHashes"}
    allowed |= {"questIds", "maxWarId", "weeklyStrategy"} if weekly else {
        "questId", "phase", "maxStormPods", "autoStrategy"}
    if runner.layer != "cn" or not isinstance(opts, dict) or opts.keys() - allowed:
        raise ValueError("自动周回仅支持国服，请检查任务参数")
    for key, low, high in (("count", 1, 999), ("maxAP", 1, 99999)):
        if key == "maxAP" and key not in opts:
            continue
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
    auto = opts.get("autoStrategy")
    if "autoStrategy" in opts and auto not in ("native", "speed", "bond"):
        raise ValueError("请选择通用挂机、效率优先或羁绊优先")
    strategy = opts.get("weeklyStrategy", "native" if weekly or auto == "native" else "laplace")
    if strategy not in ("native", "laplace"):
        raise ValueError("周常战斗方式无效")
    hashes = opts.get("jpEnemyHashes", {})
    if (not isinstance(hashes, dict) or (hashes and strategy != "laplace")
            or any(not isinstance(h, str) or not 1 <= len(h) <= 128 for h in hashes.values())):
        raise ValueError("敌方样本必须逐关指定")
    phase = opts.get("phase", 1)
    if type(phase) is not int or not 1 <= phase <= 999:
        raise ValueError("小节编号无效")
    group = None if weekly else planner.grand_quest_class(ids[0], phase)
    if group:
        if auto == "native":
            raise ValueError("冠位钻研战需要验证本人冠位和回放，请选择效率优先或羁绊优先")
        public = planner.PublicData(runner.root, offline=search.get("offline", False))
        quest, source = public.quest(ids[0], phase, hashes.get(str(ids[0])), allow_preview=True)
        stages = {ids[0]: grand_stage(quest, day)}
    else:
        stages = available(runner.root, day, ids, min(limit or 101, 101) if weekly and strategy == "native" else limit)
        if not weekly:
            stages = {k: s for k, s in stages.items() if "daily" not in s}
            if auto and not stages:
                from .routes import ordeal_stages
                ordeal = ordeal_stages(runner.root, day).get(ids[0])
                if ordeal:
                    if auto != "native":
                        raise ValueError("白纸化地球全自动周回请选择通用挂机")
                    stages[ids[0]] = ordeal
            if auto and not stages:
                gate = daily_stages(runner.root, day).get(ids[0])
                if gate:
                    if auto != "native":
                        raise ValueError("日常本全自动周回请选择通用挂机")
                    stages[ids[0]] = gate
    if not stages or (ids and set(ids) - stages.keys()):
        if auto:
            raise ValueError("当前关卡不在今日国服全自动导航目录内。活动本可从「普通周回 → 当前关卡」接手。")
        raise ValueError("指定关卡不在今日国服可导航的重复副本范围内")
    if hashes.keys() - {str(i) for i in stages if "daily" not in stages[i]}:
        raise ValueError("敌方样本必须逐关指定")
    week = _week(day) if weekly else {}
    goals = [dict(id=str(g["id"]), description=g["description"], count=g["count"]) for g in week.get("missions", [])]
    if weekly and not goals:
        raise ValueError("本周没有可核验的任务")
    plan.entry, plan.action = CHECK, "farm_route_checkpoint"
    plan.count = opts["count"]
    plan.battle_options = deepcopy(opts)
    from ..current_quest_screen import recent_limits
    screen = recent_limits(runner, None if weekly else stages[ids[0]])
    if "apCost" in screen and not group and stages[ids[0]]["ap"] != screen["apCost"]:
        stage = stages[ids[0]]
        if stage.get("stormPods"):
            raise ValueError("实际关卡消耗和目录不符，请重新核对")
        stages[ids[0]] = {**stage, "catalogAP": stage["ap"], "ap": screen["apCost"]}
    # Weekly missions can change routes after every result. Show a ceiling
    # based on the most expensive eligible quest, not a predicted spend.
    required = max(s["ap"] for s in stages.values()) * plan.count
    maximum = opts.get("maxAP", required)
    if not 1 <= maximum <= 99999:
        raise ValueError(f"预计本批需要 {required} AP，请减少场数或核对上限")
    plan.policy = dict(maxAP=maximum, refills={}, flameLimits={}, seals=0, disableRecovery=True)
    home, account = current(runner.root)
    plan.validation = dict(date=day, weekId=week.get("id"), rotation=mode, candidates=len(stages),
                           strategy=strategy, dailyStrategy="native" if weekly else None,
                           goals=goals, account=account and account["label"],
                           manual=[str(g["id"]) for g in week.get("missions", []) if not g["conds"] and not objective(g)])
    plan.validation["apSource"] = "screen" if "apCost" in screen else "weekly" if weekly else "catalog"
    if "apCurrent" in screen:
        plan.validation["apCurrent"] = screen["apCurrent"]
    if not weekly:
        stage = stages[ids[0]]
        if "phase" in opts and (type(opts["phase"]) is not int or opts["phase"] != stage["phase"]):
            raise ValueError("只允许导航到本关可重复的小节")
        plan.validation["stage"] = stage
        configure_storm_budget(plan, stage if group or stage.get("stormPods") else None, opts)
        if stage.get("warId") == 401 and (plan.count > 9 or opts.get("maxStormPods", 0) > 9):
            plan.blockers.append("白纸化地球仅用库存，每批最多消耗 9 个风暴罐。")
        if auto:
            plan.validation["autoStrategy"] = auto
            plan.policy["apRequired"] = stage["ap"] * plan.count
        if group:
            plan.validation.update(enemySource=source, enemyHash=quest.get("enemyHash"))
        if required > maximum:
            plan.blockers.append("自然 AP 上限不足以完成指定场数")
    if not account:
        plan.blockers.append("须先从国服终端核验好友 ID 并导入 BOX")
        return
    cost, cost_source = planner.resolve_cost(runner.root, search.get("costLimit"), screen.get("costMax"))
    search["costLimit"] = cost
    plan.validation.update(costLimit=cost, costSource=cost_source)
    if auto:
        from ..stat_import import read_details
        details = read_details(home) or {}
        if "roster" in details:
            plan.validation.update(boxSource="capture", capturedAt=details["capturedAt"])
        elif (home / "config/Farm/CN/box.json").exists():
            plan.validation["boxSource"] = "standalone"
        else:
            plan.validation["boxSource"] = "inventory"
    box = planner._account(runner.root, group)
    caps = sorted(weekly_progress.live_caps(runner.root))
    scope = dict(exclude=sorted(set(caps).union(search.get("exclude", ()))),
                 mysticCodeId=search.get("mysticCodeId", 0))
    if group:
        roster = planner.BondPlanner(runner.root, planner.build_catalog(runner.root))
        scoped = planner.rules.class_pool(box, roster.public, group)
        planner._exclude_caps(roster, scoped, scope)
        available_ids = scoped["servants"].keys() - set(scope["exclude"])
        scope["exclude"] = sorted(set(scope["exclude"]) | (box["servants"].keys() - available_ids))
        if len(available_ids) < 5 or not scoped["supports"]:
            plan.blockers.append("需要五名未满绊的同职阶组自有从者和一名同组助战")
        if "attacker" in search and search["attacker"] not in available_ids | {s["svtId"] for s in scoped["supports"]}:
            plan.blockers.append("指定冠位打手不可用")
        if not any(not planner.preset_blocker(scoped["servants"][sid]) for sid in available_ids):
            plan.blockers.append("请登记可用的本人冠位、三槽礼装和羁绊效果，助战不能替代本人冠位")
    gaps = repair.requests(runner.root, box, scope)
    plan.validation["boxOCR"] = {stage: len(rows) for stage, rows in gaps.items()}
    plan.route = dict(stages=stages, search=search, hashes=hashes, tag=account["tag"], caps=caps,
                      repairOptions=scope, requestDigest=planner.fingerprint(gaps),
                      box=_digest(runner.root, box=box, repair_mystic="mystic" in gaps),
                      schedule=planner.fingerprint(week))
    plan.validation["confirmedMaxCount"] = len(plan.route["caps"])
    if group:
        plan.route.update(grandClass=group, questDigest=planner.fingerprint(quest))
    if weekly:
        initial, progress = weekly_progress.resolve(home, week, for_battle=True)
        plan.route["initial"] = initial
        plan.route["cleared"] = sorted(weekly_progress.cleared_quests(home).intersection(stages))
        plan.validation["clearedCandidates"] = len(plan.route["cleared"])
        plan.validation.update(progress=progress, remaining=initial)
    if strategy == "laplace":
        try:
            if group:
                if not plan.blockers:
                    grand = planner.GrandQuest(public, scoped, quest)
                    planner.GrandLaplace(public, grand, quest)
                    next(grand.variations({**scope, "_automatic": True}))
            else:
                planner.Laplace(planner.PublicData(runner.root, offline=True))
        except (EditorError, planner.Rejected) as exc:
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
        self.cfg, self.preview = dict(plan.route), plan.validation
        self.weekly = plan.kind == "weekly"
        self.stages = dict(self.cfg["stages"])
        self.saved, self.excluded = {}, set(self.cfg["caps"])
        self.done = self.ap = self.pods = 0
        self.base = options(self.root, "资源包类型", "资源包类型-cn", "cn")
        self.base["资源包配置"]["attach"]["equip_fusion"] = plan.fusion["equip"]
        self.storage = BattleStorage(self.root)

    def update(self, **values):
        with self.runner.lock:
            self.runner.info.setdefault("route", {}).update(values, completed=self.done, apReserved=self.ap,
                                                            stormPodsReserved=self.pods,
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

    def post(self, entry, overrides, *, battle=False):
        self.guard()
        with self.runner.lock:
            if self.runner.stop.is_set():
                raise RuntimeError("已停止")
            job = self.tasker.post_task(entry, [self.base, *overrides])
        result = job.wait()
        if self.runner.stop.is_set():
            raise RuntimeError("已停止")
        if not result.succeeded:
            path = self.folder / "progress.json"
            if (battle and result.failed and path.is_file() and not path.is_symlink()
                    and confirmed_rejection(json.loads(path.read_bytes()))):
                return False
            raise RuntimeError(f"未确认「{entry}」成功，未重试")
        return True

    def screen(self, step, stage=None, *, missing=None):
        token = uuid4().hex
        attach = dict(step=step, nonce=token, day=self.preview["date"], weekId=self.preview["weekId"] or 0)
        if missing is not None:
            attach["missionIds"] = sorted(missing)
        if step == "home" and self.preview.get("stage", {}).get("stormPods") and self.done < self.plan.count:
            attach["readPods"] = True
        if step == "box":
            attach.update(tag=self.cfg["tag"], requestDigest=self.cfg["requestDigest"],
                          options=self.cfg["repairOptions"])
        self.update(stage=step)
        entry, overrides = CHECK, []
        if stage:
            entry, overrides, select = navigation(self.root, stage)
            attach["select"] = select
            end = "迦门-副本选择完毕" if "daily" in stage else "关卡选择-确认进入助战界面"
            if stage.get("grandClass"):
                end = "戴冠战-先下滑到最下面"
            elif stage.get("warId") == 401:
                end = "OrdealCall-已到助战"
            overrides.append({end: {"next": [CHECK]}})
        path = self.folder / "route.json"
        path.unlink(missing_ok=True)
        self.post(entry, [*overrides, {CHECK: {"attach": attach}}])
        result = json.loads(path.read_text("utf8")) if path.is_file() else {}
        if result.get("nonce") != token:
            raise RuntimeError(f"未取得本次 {step} 画面核验结果")
        if stage and stage.get("grandClass") and result.get("grandStage") != select:
            raise RuntimeError("未取得本次冠位关卡与消耗的画面核验结果")
        return result

    def read(self, old=None):
        week = _week(self.preview["date"])
        if planner.fingerprint(week) != self.cfg["schedule"]:
            raise ValueError("周常排期已变化")
        self.guard()
        home, info = current(self.root)
        if not info or info["tag"] != self.cfg["tag"]:
            raise ValueError("读取任务时账号已变化")
        remaining, sources = weekly_progress.resolve(home, week, for_battle=True)
        if old is None and remaining != self.cfg["initial"]:
            raise ValueError("预检后周常进度已变化，请重新预览")
        if old is not None:
            # Completion is monotonic within a fixed weekly schedule.
            remaining.update({k: 0 for k, value in old.items() if not value})
        missing = {g["id"] for g in self.preview["goals"]} - remaining.keys()
        if missing:
            result = self.screen("weekly", missing=missing).get("remaining")
            if not isinstance(result, dict) or missing - result.keys():
                raise ValueError("缺失的周常进度未能从游戏中确认")
            remaining.update({k: result[k] for k in missing})
        validate_reading(self.preview["goals"], remaining, old)
        if missing:
            weekly_progress.record(self.root, self.cfg["tag"], week_id=week["id"],
                                   remaining={k: remaining[k] for k in missing})
        self.update(remaining=remaining, snapshotIds=sources["ids"], ocrIds=sorted(missing))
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
        if "autoStrategy" in self.preview:
            rotation["autoStrategy"] = self.preview["autoStrategy"]
            # Forecast usable bond across all remaining runs, including after a replacement.
            opts["count"] = self.plan.count - self.done
        native = self.preview["strategy"] == "native" or "daily" in stage
        if native:
            result = planner.weekly_team(self.root, stage, opts, rotation)
        else:
            result = planner.plan(self.root, "cn", qid, phase, opts, rotation=rotation, notify=self.guard)
        self.guard()
        data = result["data"]
        if data["_maaWeekly" if native else "_maaFarm"]["boxDigest"] != self.cfg["box"]:
            raise ValueError("BOX 已变化，未创建作业")
        if stage.get("grandClass") and (data["_maaFarm"].get("grandStage") != stage or
                                       data["_maaFarm"]["questDigest"] != self.cfg["questDigest"]):
            raise ValueError("冠位关卡或敌方样本与预览不一致，请重新预览")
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
        pods = stage.get("stormPods", 0)
        if self.pods + pods > self.plan.policy.get("maxStormPods", 0):
            raise ValueError("本批风暴罐预算不足，未进入关卡")
        if stage.get("grandClass"):
            args["options"]["maxStormPods"] = pods
            planner.check_saved(self.root, "cn", data, 1)
        native = "_maaWeekly" in data and (self.weekly or self.preview.get("autoStrategy") == "native")
        child = build_job(self.runner, args, project, weekly_native=native)
        if child.blockers:
            raise ValueError("，".join(child.blockers))
        started = monotonic()
        home = self.screen("home")
        balance = home.get("apCurrent")
        if stage.get("warId") == 401:
            stock = home.get("podsCurrent")
            if type(stock) is not int or not 1 <= stock <= 9:
                raise ValueError("未核实可用的库存风暴罐，未进入关卡，未兑换。")
        elif pods and home.get("podsCurrent") == 0:
            raise ValueError("当前无可用风暴罐，已停止，未兑换。")
        if balance is not None:
            self.update(apCurrent=balance)
            if balance < stage["ap"]:
                raise ValueError(f'当前仅剩 {balance} AP，本关每场需 {stage["ap"]} AP。已停止，未补体。')
        if not self._attempt(stage, child, data, native, retry=False):
            self.update(stepName="助战失效，正在重新登录并核对账号和资源")
            self.screen("relogin")
            if self.screen("account").get("tag") != self.cfg["tag"]:
                raise RuntimeError("重登录后账号不一致，已停止")
            after = self.screen("home")
            verify_resources(stage, home, after, monotonic() - started)
            self.update(apCurrent=after["apCurrent"], stepName="已确认未扣资源，正在重新选择助战")
            if not self._attempt(stage, child, data, native, retry=True):
                raise RuntimeError("重新选择的助战再次失效，已停止，不再重试")
        self._settle(data)

    def _attempt(self, stage, child, data, native, *, retry):
        # Enter from the terminal again to fetch a new list, then recheck the
        # original project and run the same strict support and CE filters.
        pods = stage.get("stormPods", 0)
        self.screen("support", stage)
        self.guard()
        if stage.get("warId") == 401 and pods == 1:
            # Only the budgeted, inventory-checked Ordeal Call route proves
            # the mandatory entry fee. A saved party alone is insufficient.
            child.override["原生战斗-风暴罐配置"]["attach"]["ordeal_entry_pod"] = True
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
            if self.runner.stop.is_set():
                raise RuntimeError("已停止")
            progress = self.folder / "progress.json"
            if retry and (progress.is_symlink() or not confirmed_rejection(json.loads(progress.read_bytes()))):
                raise RuntimeError("重新选择助战时战斗进度已变化，已停止")
            weekly_progress.record(self.root, self.cfg["tag"], spent=True)
            progress.unlink(missing_ok=True)
            self.runner.info["route"].pop("stopReason", None)
            write_policy(self.folder, child.snapshot)
            if not retry:
                self.ap += stage["ap"]
                self.pods += pods
            self.update(stage="battle", battle=self.done+1, stepName=child.name)
        return self.post(child.entry, [child.override], battle=True)

    def _settle(self, data):
        # A login recorded while the battle was in flight cannot prove its outcome.
        weekly_progress.record(self.root, self.cfg["tag"], spent=True)
        receipt = json.loads((self.folder / "progress.json").read_text("utf8"))
        if (type(receipt.get("completed")) is not int or receipt["completed"] != 1
                or receipt.get("battleResult") != "victory"
                or receipt.get("stopReason") not in (None, "bond_max")):
            raise RuntimeError("未确认单场胜利和羁绊结算，禁止自动重试")
        self.done += 1
        self.update(stage="settlement")
        full = capped(data, receipt)
        if full:
            weekly_progress.record(self.root, self.cfg["tag"], caps=full)
            self.excluded.update(full)
            self.update(stage="bond_max")
            self.post("结束战斗_不回主界面", [{"结算-羁绊满停止": {"enabled": False}}])
            self.update(stage="settled", stopReason=None)
        self.post("回主界面", [])
        self.screen("home")

    def run(self):
        self.update(stage="start", weekId=self.preview["weekId"])
        gaps = self.preview["boxOCR"]
        if (self.screen("account").get("tag") != self.cfg["tag"] or
                _digest(self.root, group=self.cfg.get("grandClass"), repair_mystic="mystic" in gaps) != self.cfg["box"]):
            raise ValueError("账号或 BOX 与预览不一致")
        remaining = self.read() if self.weekly else None
        if gaps and (not self.weekly or any(remaining.values())):
            from ..box_management import _revision
            report = self.screen("box")
            self.guard()
            box = planner._account(self.root, self.cfg.get("grandClass"))
            unresolved = repair.requests(self.root, box, self.cfg["repairOptions"])
            if report.get("revision") != _revision(self.root):
                raise ValueError("补读后 BOX 发生变化，请重新预览")
            self.cfg["box"] = _digest(self.root, box=box)
            # Do not put an unconfirmed owned servant on the team as a bond filler.
            self.excluded.update(map(int, unresolved.get("details", {})))
            self.update(boxOCRWritten=report["written"], boxGaps={k: len(v) for k, v in unresolved.items()})
        while True:
            self.guard()
            if self.weekly:
                if not any(remaining.values()):
                    break
                stage = next_battle(self.preview["date"], self.preview["goals"], remaining, self.stages,
                                    cleared=self.cfg["cleared"])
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
