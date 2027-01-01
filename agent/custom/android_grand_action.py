"""MaaFwApp entry for one verified CN fixed-party run, always starting at the terminal."""
import base64
import hashlib
import html
import json
import zlib
from types import SimpleNamespace

from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction

from core import android_session
from core.device import is_android
from core.paths import instance_root
from modules.battle.repeat import _NODE_REPEAT
from modules.farm.storm_pods import CAPACITY, MAX_EXCHANGE
from modules.rewards.android_refills import limited_policy
from resource_package import resolve_resource_package
import mfaalog

ENTRY = "国服冠位固定队"
_MAX_BYTES = 4 * 1024 * 1024


def _selection(context):
    settings = (context.get_node_data(ENTRY) or {}).get("attach", {})
    name = settings.get("grand_plan")
    mode = settings.get("grand_mode")
    if mode == "exchange":
        limit = settings.get("storm_limit")
        if type(limit) is not int or not 1 <= limit <= MAX_EXCHANGE:
            raise ValueError("请核对本次兑换上限（1～40 个）")
        count, stock = CAPACITY + limit, None
    elif mode == "repeat":
        limit = None
        count = (context.get_node_data(_NODE_REPEAT) or {}).get("attach", {}).get("battle_count")
        stock = settings.get("max_pods")
        if (type(count) is not int or not 1 <= count <= 999
                or type(stock) is not int or not 0 <= stock <= CAPACITY):
            raise ValueError("请核对本批场数和库存风暴罐上限")
    else:
        raise ValueError("请重新选择冠位固定队周回方式")
    return name, settings.get("grand_payload"), count, limit, stock


def _payload(value):
    # Shizuku and the app may see different files in Android/data. The host
    # supplies its original JSON bytes in the same bounded format as battle imports.
    if not isinstance(value, str) or not value.startswith("data=G") or len(value) > 256 * 1024:
        raise ValueError("手机冠位方案传输无效或过大")
    try:
        compressed = base64.b64decode(value[6:] + "=" * (-len(value[6:]) % 4), altchars=b"-_", validate=True)
        decoder = zlib.decompressobj(zlib.MAX_WBITS + 16)
        raw = decoder.decompress(compressed, _MAX_BYTES + 1)
        if not decoder.eof or decoder.unused_data or not 0 < len(raw) <= _MAX_BYTES:
            raise ValueError
        return raw
    except (ValueError, zlib.error) as exc:
        raise ValueError("请重新导入完整的安卓冠位方案") from exc


def _read(root, name, payload):
    from battle_editor.storage import battle_name, within
    if not name or battle_name(name) != name:
        raise ValueError("请先选择已验证的冠位方案文件")
    path = within(root / "config/Battle" / name, root)
    if payload is not None:
        content = _payload(payload)
        if not path.exists():
            # Only materialize an imported plan missing in the Agent's view.
            # Never overwrite an existing file, including after an import race.
            from battle_editor.farm.mobile import fixed_meta
            fixed_meta(json.loads(content))
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(content)
    if not path.is_file() or path.stat().st_size > _MAX_BYTES:
        raise ValueError("请从桌面方案库导出安卓冠位方案并在手机上导入")
    raw = path.read_bytes()
    if payload is not None and raw != content:
        raise ValueError("本机方案和导入内容不一致，请重新选择")
    return hashlib.sha256(raw).hexdigest()


def _identify(context, root):
    from box_friend import FriendCheck
    from box_scan_action import ScanBox
    scanner = ScanBox()
    scanner.context, scanner.controller = context, context.tasker.controller
    if scanner._init_scale() is None or abs(scanner.sx / scanner.sy - 1) > .02:
        raise ValueError("冠位固定队需要横屏 16:9 游戏截图")
    FriendCheck(scanner, root, "identify").identify(home_only=True)


def enter_fixed(context, policy, stage, count):
    """An ordinary fixed run can re-enter its own quest, never open the shop."""
    from battle_editor.farm.routes import cn_day
    from box_scan_action import ScanBox
    from farm_route_action import LogTour
    from modules.farm.storm_stock import read_stock
    from storm_navigation import enter

    scanner = ScanBox()
    scanner.context, scanner.controller = context, context.tasker.controller
    if scanner._init_scale() is None or abs(scanner.sx / scanner.sy - 1) > .02:
        raise ValueError("请使用横屏 16:9 游戏截图")
    tour = LogTour(scanner, instance_root(), "identify")
    stock = None
    if stage["stormPods"]:
        for _ in range(2):
            image = scanner._frame()
            value = read_stock(image) if tour.at_home(image) else None
            if type(value) is not int or not count <= value <= CAPACITY or stock not in (None, value):
                raise ValueError("未确认库存足够本批周回，未出击。请减少场数或选择自动清罐")
            stock = value
    enter(tour, stage, cn_day(), policy, expected_stock=stock, fixed_count=count)


def _execute(context):
    if (not is_android() or context.tasker.stopping
            or resolve_resource_package(context, caller=ENTRY) != "cn"):
        raise ValueError("请在安卓国服终端首页单独启动固定冠位任务")
    from auto_battle_repeat_action import AutoBattleRepeatAction
    from battle_editor.storage import BattleStorage
    from battle_editor.farm.android_grand import prepare_grand

    root = instance_root()
    name, payload, count, limit, stock = _selection(context)
    digest = _read(root, name, payload)
    budget = limited_policy(context)
    apples = budget.apples.copy() if budget else {}
    task_id = context.get_task_job().job_id
    with android_session.job(root, task_id, name, digest, count, limit, apples) as folder:
        _identify(context, root)
        plan = prepare_grand(root, name, count, limit=limit, apples=apples, max_pods=stock)
        project = BattleStorage(root).read_battle(name)
        if (project["hash"] != digest or plan.entry != _NODE_REPEAT or context.tasker.stopping
                or context.get_task_job().job_id != task_id):
            raise ValueError("当前任务或方案已变化，停止出击")
        stage = project["data"]["_maaFarm"]["grandStage"]
        android_session.install(plan, stage)
        ctx = context.clone()
        if not ctx.override_pipeline(plan.override):
            raise ValueError("无法应用已验证的冠位队伍")
        source = plan.override[plan.entry]["action"]["param"]["custom_action_param"]
        # Keep the root job ID and the same battle session throughout every
        # re-entry. Do not let a navigation task re-run the purchase action.
        args = SimpleNamespace(node_name=plan.entry, custom_action_param=source)
        mfaalog.progress(f"已核对「{stage['name']}」和固定队。"
                         + (f"本次最多兑换 {limit} 个风暴罐。" if limit else f"本批 {count} 场，不兑换。"))
        result = AutoBattleRepeatAction().run(ctx, args)
        if limit is not None:
            path = folder / "progress.json"
            if not path.is_file():
                raise ValueError("清罐状态未核实，请先检查游戏库存和商店余量")
            progress = json.loads(path.read_bytes())
            _report(progress)
        return result


def _report(progress):
    reasons = {
        "storm_depleted": "库存和商店均已用尽", "storm_limit": "已达本次兑换上限",
        "storm_prisms_low": "绿方块不足", "storm_ap_low": "体力和苹果额度不足",
        "storm_exchange_unconfirmed": "兑换结果未核实，请检查商店余量与库存",
        "storm_check_failed": "核验失败，请检查当前画面",
    }
    reason = reasons.get(progress.get("stopReason"), "任务已停止，请核对进度")
    mfaalog.progress(f"{reason}。已完成 {progress.get('completed', 0)} 场，"
                     f"确认兑换 {progress.get('stormPodsBought', 0)} 个，"
                     f"消耗 {progress.get('manaPrismsSpent', 0)} 绿方块。")


@AgentServer.custom_action("android_verified_grand")
class AndroidGrand(CustomAction):
    def run(self, context, argv):
        try:
            return _execute(context)
        except Exception as exc:
            mfaalog.progress("冠位固定队已停止。" + html.escape(str(exc)[:180]))
            return self.RunResult(success=False)


@AgentServer.custom_action("android_auto_farm")
class AndroidAutoFarm(CustomAction):
    def run(self, context, argv):
        try:
            entry = "国服全自动周回"
            if (not is_android() or argv.node_name != entry or context.tasker.stopping
                    or resolve_resource_package(context, caller=entry) != "cn"):
                raise ValueError("请从安卓国服终端首页单独启动全自动周回")
            from battle_editor.farm.android_auto import run
            settings = context.get_node_data(entry)["attach"]
            count = context.get_node_data(_NODE_REPEAT)["attach"]["battle_count"]
            return self.RunResult(success=run(context, settings, count, instance_root()))
        except Exception as exc:
            mfaalog.progress("全自动周回已停止。" + html.escape(str(exc)[:180]))
            return self.RunResult(success=False)
