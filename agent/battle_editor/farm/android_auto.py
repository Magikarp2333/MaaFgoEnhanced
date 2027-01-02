"""Account-bound Android native farming. No web server, external planner or login storage."""
from contextlib import contextmanager
from pathlib import Path
import json
import re
from time import monotonic
from types import SimpleNamespace
from uuid import uuid4

from .. import weekly_progress
from ..box_accounts import current
from ..box_scan import apply_versions
from ..capture_inventory import load_capture, project_capture
from ..catalog import build_catalog
from ..native_jobs import build_job
from ..stat_import import read_details, validate_login
from ..storage import BattleStorage, MAX_JSON_BYTES, digest, encode_json, within
from . import planner, routes
from .box import normalize_box
from .login import master_cost, project_login

if __package__.endswith(".battle_editor.farm"):
    from ...modules.farm.storm_pods import CAPACITY
else:
    from modules.farm.storm_pods import CAPACITY


def request(root, settings, count):
    day = routes.cn_day()
    ap = settings.get("max_ap")
    cost = settings.get("cost_limit")
    if (type(count) is not int or not 1 <= count <= 999 or type(ap) is not int or not 0 <= ap <= 99999
            or type(cost) is not int or not 0 <= cost <= 300):
        raise ValueError("请核对场数、自然 AP 和队伍 COST 上限")
    target = settings.get("target")
    if not isinstance(target, str):
        raise ValueError("请重新选择关卡")
    if re.fullmatch(r"[1-9][0-9]{1,9}", target):
        stage = routes.available(root, day, [int(target)]).get(int(target))
        if not stage:
            stage = routes.ordeal_stages(root, day).get(int(target))
    else:
        stage = next((s for s in routes.daily_stages(root, day).values()
                      if s["daily"] + "-" + s["level"] == target), None)
    if not stage or settings.get("stage_label") != f'{stage["name"]} · {stage["ap"]} AP':
        raise ValueError("未确认今天可导航的国服自由本或日常本，请重新选择")
    pods = settings.get("storm_pods", 0)
    if type(pods) is not int or pods != stage.get("stormPods", 0):
        raise ValueError("关卡风暴罐消耗已变化，请重新选择关卡")
    if pods:
        limit = settings.get("max_pods")
        if type(limit) is not int or not pods * count <= limit <= CAPACITY:
            raise ValueError(f"本批需要 {pods * count} 个风暴罐，请核对库存使用上限或减少场数。不会兑换风暴罐。")
    required = stage["ap"] * count
    if not 1 <= required <= 99999 or (ap and required > ap):
        raise ValueError(f"本批需要 {required} AP，请减少场数或核对自然 AP 上限")
    return day, stage, cost


def capture_box(root, key, payload):
    """Accept only the phone picker's content-addressed allowlist, never a caller's path."""
    home, info = current(root)
    if not info:
        raise ValueError("请先从国服终端首页核验好友 ID")
    if key == "local":
        if payload is not None:
            raise ValueError("登录快照来源与本次任务不一致")
        return planner._account(root)
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key):
        raise ValueError("请重新导入登录抓包 JSON")
    # Shizuku may have a different Android/data view. Consume the exact bytes
    # admitted on the app side instead of opening a second copy in the Agent.
    from android_grand_action import _payload
    try:
        raw = _payload(payload)
    except ValueError as exc:
        raise ValueError("未收到完整登录摘要，请在应用内重新导入") from exc
    if len(raw) > MAX_JSON_BYTES or digest(raw) != key:
        raise ValueError("所选快照已变化，请重新导入")
    doc = load_capture(raw)
    if (not isinstance(doc, dict) or type(doc.get("version")) is not int or doc["version"] != 1
            or doc.get("owner") != home.name):
        raise ValueError("登录抓包与当前游戏好友 ID 不符，未出击")
    tables = doc.get("tables")
    if not isinstance(tables, dict) or set(tables) != {"userSvt", "userSvtCollection", "userEquip"}:
        raise ValueError("缺少从者、羁绊或御主礼装数据，请重新导入")
    player = doc.get("userGame", {})
    if (not isinstance(player, dict) or player.keys() - {"costMax", "lv"}
            or any(type(value) is not int or not 1 <= value <= (300 if field == "costMax" else 2**31 - 1)
                   for field, value in player.items())):
        raise ValueError("御主等级或队伍 COST 数据无效，请重新导入")
    # The picker has verified a successful CN login and removed all user IDs.
    # Preserve the exact original numeric observations, never a fake friend code.
    capture = {"response": [{"nid": "login", "resCode": 0}],
               "cache": {"serverTime": doc.get("serverTime"), "replaced": {**tables, "userGame": [player]}}}
    validate_login(capture)
    catalog = build_catalog(root)
    summary = project_capture(capture, catalog, detailed_bond=True)
    summary["region"] = "CN"
    previous = read_details(home)
    if not summary["captured_at"] or previous and previous["capturedAt"] > summary["captured_at"]:
        raise ValueError("快照时间无效或早于本机记录，请重新导入较新的登录 JSON")
    projected = project_login(capture, catalog, [], summary=summary)
    known = {row["id"] for row in catalog["mysticCodes"]}
    projected["mysticCodes"] = {str(k): v for k, v in projected["mysticCodes"].items() if int(k) in known}
    box = normalize_box(projected)
    box["accountTag"] = info["tag"]
    for sid, row in box["servants"].items():
        apply_versions(sid, row, {})
    return planner.with_default_supports(box)


def prepare(root, stage, cost, key, payload, tour):
    from modules.farm.screen_limits import read_home_level
    import mfaalog

    box = capture_box(root, key, payload)
    maximum, source = planner.resolve_cost(root, observed=box.get("costMax"))
    reason = {"screen": "登录抓包", "account": "本机账号", "default": "默认值"}[source]
    if source == "default":
        level = read_home_level(tour)
        inferred = master_cost({"lv": level})
        if inferred is not None:
            maximum, reason = inferred, f"终端御主等级 {level}"
    if cost and cost < maximum:
        reason = f"手动限制，{reason}上限 {maximum}"
    else:
        cost = maximum
    mfaalog.progress(f"本次配队 COST 上限 {cost}（{reason}）。")
    excluded = set(weekly_progress.live_caps(root))
    excluded.update(sid for sid, row in box["servants"].items()
                    if row.get("bond_level") is None or row.get("bond_limit") is None)
    if len(box["servants"].keys() - excluded) < 5:
        raise ValueError("可核验的从者不足五名。请检查抓包中的自然满级、技能、宝具和羁绊数据")
    data = planner.weekly_team(root, stage, {"costLimit": cost, "exclude": sorted(excluded)},
                               {"mode": "reserve", "autoStrategy": "native"}, box=box)["data"]
    if (planner._owned_ids(data["team"]) & excluded or data.get("actions")
            or data["_maaWeekly"]["questId"] != stage["questId"]
            or data["_maaWeekly"]["phase"] != stage["phase"]):
        raise ValueError("配队与本次关卡或账号状态不一致")
    return data


@contextmanager
def project(root, name, data):
    """Exclusive temporary Chaldea file. Emulated Android storage cannot hard-link."""
    storage = BattleStorage(root)
    path = root / "config/Battle" / name
    raw = encode_json(data)
    if within(path, root) != path:
        raise ValueError("临时作业路径异常")
    with path.open("xb") as stream:
        stream.write(raw)
    try:
        item = storage.read_battle(name)
        if item["hash"] != digest(raw):
            raise ValueError("临时作业已改变")
        runner = SimpleNamespace(root=root, layer="cn", window=None)
        job = build_job(runner, {"kind": "battle", "options": {
            "count": 1, "automatic": True, "stopOnBondMax": True}}, item, weekly_native=True)
        if job.blockers or job.snapshot["policy"] is not None:
            raise ValueError("、".join(job.blockers) or "临时作业不能使用预存额度")
        yield job
    finally:
        if path.resolve() == path and path.is_file() and path.stat().st_size == len(raw) and path.read_bytes() == raw:
            path.unlink()


def enter(context, scanner, tour, root, stage):
    entry, overrides, select = routes.navigation(root, stage)
    support = "OrdealCall-已到助战" if stage.get("warId") == 401 else "关卡选择-确认进入助战界面"
    end = "迦门-副本选择完毕" if "daily" in stage else support
    nav = context.clone()
    counters = {select}
    if stage.get("warId") == 401:
        # Android reuses a single task for the batch. Reset the capped card
        # and map scroll as well as the confirmation before the next run.
        counters.add("OrdealCall-滑动")
        counters.update(name for patch in overrides for name, node in patch.items() if node.get("max_hit") == 1)
    for patch in overrides + [{end: {"next": [], "on_error": []}}]:
        if not nav.override_pipeline(patch):
            raise ValueError("无法应用选关设置")
    for name in counters:
        if nav.get_hit_count(name) and not nav.clear_hit_count(name):
            raise ValueError("无法重置选关次数，已停止")
    result = nav.run_task(entry)
    if not result or not result.status.succeeded or nav.get_hit_count(select) != 1:
        raise ValueError("无法确认只进入了一次目标副本，保留当前画面")
    tour.wait(lambda image: scanner._marker(support, image), "未确认助战选择页", 12)


def run(context, settings, count, root):
    from auto_battle_repeat_action import AutoBattleRepeatAction
    from box_friend import FriendCheck
    from box_scan_action import ScanBox
    from core import android_session
    from modules.battle.repeat import _NODE_REPEAT
    from modules.farm.storm_stock import read_home_ap, read_home_stock
    from modules.farm.support_recovery import confirmed_rejection, verify_resources
    import mfaalog

    root = Path(root).resolve()
    day, stage, cost = request(root, settings, count)
    task = context.get_task_job().job_id
    name = f"Android-Farm-{uuid4().hex}.json"
    scanner = ScanBox()
    scanner.context, scanner.controller = context, context.tasker.controller
    if scanner._init_scale() is None or abs(scanner.sx / scanner.sy - 1) > .02:
        raise ValueError("需要横屏 16:9 游戏截图")
    tour = FriendCheck(scanner, root, "identify")
    with android_session.job(root, task, name, None, 1, None, {}) as folder:
        home, account = tour.identify(home_only=True)
        data = prepare(root, stage, cost, settings.get("capture_ref"), settings.get("capture_payload"), tour)
        with project(root, name, data) as plan:
            if plan.entry != _NODE_REPEAT:
                raise ValueError("无法生成原生自动战斗任务")
            source = plan.override[plan.entry]["action"]["param"]["custom_action_param"]
            args = SimpleNamespace(node_name=plan.entry, custom_action_param=source)
            android_session.install_native(plan, stage)
            result_path = folder / "progress.json"

            def check():
                if (context.tasker.stopping or context.get_task_job().job_id != task or current(root)[0] != home
                        or routes.cn_day() != day or BattleStorage(root).read_battle(name)["hash"] != plan.hash):
                    raise ValueError("本次任务、账号、日期或方案发生变化，已停止")

            def attempt(*, retry=False):
                check()
                enter(context, scanner, tour, root, stage)
                check()
                if stage.get("warId") == 401 and stage.get("stormPods") == 1:
                    # The mandatory pod was checked at entry. The party screen
                    # may offer only the teapot, which must still be off.
                    plan.override["原生战斗-风暴罐配置"]["attach"]["ordeal_entry_pod"] = True
                ctx = context.clone()
                if not ctx.override_pipeline(plan.override):
                    raise ValueError("无法应用自动编队")
                if retry and (result_path.is_symlink() or not confirmed_rejection(json.loads(result_path.read_bytes()))):
                    raise ValueError("重新选择助战时战斗进度已变化，已停止")
                result_path.unlink(missing_ok=True)
                weekly_progress.record(root, account["tag"], spent=True)
                result = AutoBattleRepeatAction().run(ctx, args)
                receipt = json.loads(result_path.read_bytes()) if result_path.is_file() else {}
                return result.success, receipt

            for i in range(count):
                check()
                if i:
                    tour.identify(home_only=True, verify_only=True)
                started = monotonic()
                balance = read_home_ap(tour)
                before = dict(apCurrent=balance)
                if balance is not None and balance < stage["ap"]:
                    raise ValueError(f'已完成 {i}/{count} 场，当前仅剩 {balance} AP，本关每场需要 {stage["ap"]} AP。')
                energy = f"当前 {balance} AP，" if balance is not None else ""
                if stage.get("stormPods"):
                    stock = read_home_stock(tour)
                    before["podsCurrent"] = stock
                    if stock is None or stock < stage["stormPods"]:
                        reason = "未能确认风暴罐库存" if stock is None else "风暴罐库存不足"
                        raise ValueError(f"已完成 {i}/{count} 场，{reason}。已停止，不会兑换风暴罐。")
                    energy += f"风暴罐库存 {stock} 个，本场消耗 {stage['stormPods']} 个，"
                mfaalog.progress(f'已核对{account["label"]}，{energy}每场 {stage["ap"]} AP，'
                                 f'正在进入「{stage["name"]}」第 {i+1}/{count} 场。')
                success, receipt = attempt()
                if success is False and not result_path.is_symlink() and confirmed_rejection(receipt):
                    from farm_relogin import recover_terminal
                    check()
                    mfaalog.progress("助战已失效，正在重新登录并核对账号和资源。")
                    recover_terminal(tour)
                    check()
                    verified, bound = tour.identify(home_only=True, verify_only=True)
                    if verified != home or bound["tag"] != account["tag"]:
                        raise ValueError("重登录后账号不一致，已停止")
                    after = dict(apCurrent=read_home_ap(tour))
                    if stage.get("stormPods"):
                        after["podsCurrent"] = read_home_stock(tour)
                    verify_resources(stage, before, after, monotonic() - started)
                    mfaalog.progress("已核实本场未扣资源，重新进入原关卡选择助战。")
                    success, receipt = attempt(retry=True)
                    if not success and confirmed_rejection(receipt):
                        raise ValueError("重新选择的助战再次失效，已停止，不再重试")
                if (not success or type(receipt.get("completed")) is not int or receipt["completed"] != 1
                        or receipt.get("battleResult") != "victory" or receipt.get("stopReason") not in (None, "bond_max")):
                    raise ValueError(f"已确认 {i}/{count} 场。未确认本场胜利和结算，停止且不重试")
                if receipt.get("stopReason") == "bond_max":
                    mfaalog.progress(f"已完成 {i+1}/{count} 场，检测到满绊，保留结算画面。")
                    return True
                if i + 1 < count:
                    check()
                    back = context.run_task("回主界面")
                    if not back or not back.status.succeeded:
                        raise ValueError("未返回国服终端，已停止")
            mfaalog.progress(f"已完成 {count} 场全自动周回。")
            return True
