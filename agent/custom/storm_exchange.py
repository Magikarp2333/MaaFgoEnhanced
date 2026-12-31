"""CN Grand exchange integration, confined to the active native repeat and instance."""
import json
import os
from pathlib import Path
import time

from battle.runtime import run_policy
from battle.runtime.progress import publish, wait_if_paused
from battle_editor.farm.routes import cn_day, grand_target
from battle_editor.farm.planner import check_saved
from battle_editor.storage import BattleStorage
from core.accounts import current
from core.device import is_android
from core.paths import instance_root
from modules.farm.storm_pods import CAPACITY, StormRun, usable_pods
from modules.farm.storm_stock import read_energy, read_stock
from modules.rewards.refill import ORDINARY_APPLES
from box_friend import FriendCheck
from farm_route_action import FarmCheckpoint, LogTour
from resource_package import resolve_resource_package
import finale_inventory
import mfaalog


def start_exchange(context, param, policy, limit, count):
    grant = policy.storm_exchange
    if (type(limit) is not int or not isinstance(grant, dict) or grant.get("limit") != limit
            or count != CAPACITY + limit or param.get("farm_strict") is not True
            or policy.recovery or policy.seals or any(policy.flame_limits.values())
            or not set(policy.apples).issubset(ORDINARY_APPLES)
            or resolve_resource_package(context, caller="自动清罐") != "cn"):
        raise ValueError("自动清罐授权与当前周回不一致")
    screen = GrandScreen(context, param, policy)
    return StormRun(limit, screen, publish)


class GrandScreen:
    def __init__(self, context, param, policy):
        from storm_shop import PodShop
        self.root = instance_root()
        self.folder = Path(os.environ["MAAFGO_PROGRESS_DIR"])
        self.context, self.param, self.policy = context, param, policy
        self.grant = policy.storm_exchange
        self.stage = grand_target(self.grant["stage"])
        if self.stage["stormPods"] != 1 or not (self.folder / "run.id").is_file():
            raise ValueError("清罐必须使用独立的国服冠位任务")
        # Never replay the parent action after a timeout, including lost replies.
        (self.folder / "storm.started").touch(exist_ok=False)
        self.snapshot = (self.folder / "policy.json").read_bytes()
        self.verify()
        scanner = FarmCheckpoint()
        scanner.context, scanner.controller = context, context.tasker.controller
        if scanner._init_scale() is None or abs(scanner.sx / scanner.sy - 1) > .02:
            raise ValueError("自动清罐需横屏 16:9 游戏截图")
        self.tour = LogTour(scanner, self.root, "identify")
        self.shop = PodShop(self.tour)
        self.affordable = 0

    def verify(self):
        wait_if_paused(self.context.tasker)
        self.policy.verify()
        _, account = current(self.root)
        if (self.context.tasker.stopping or not account or account["tag"] != self.grant["tag"]
                or cn_day() != self.grant["day"] or run_policy.ACTIVE.get(
                    self.context.get_task_job().job_id) is not self.policy
                or (self.folder / "policy.json").read_bytes() != self.snapshot
                or run_policy.load_policy(self.param, self.root).storm_exchange != self.grant):
            raise ValueError("清罐账号、日期或任务额度发生变化，已停止")
        project = BattleStorage(self.root).read_battle(self.policy.project.name)
        data = project["data"]
        if project["hash"] != self.policy.digest or data["_maaFarm"]["grandStage"] != self.stage:
            raise ValueError("冠位关卡或方案已经变化")
        if is_android():
            from battle_editor.farm.android_grand import check_android_saved
            check_android_saved(self.root, self.policy.project.name, data, 1)
        else:
            check_saved(self.root, "cn", data, 1)

    def victory(self, battle):
        progress = json.loads((self.folder / "progress.json").read_bytes())
        if (progress.get("battle") != battle or progress.get("battleResult") != "victory"
                or progress.get("stopReason") or progress.get("stormPending")):
            raise ValueError("未核实本场胜利或有未决兑换，停止自动清罐")

    def home(self, completed):
        self.verify()
        if completed and not self.tour.at_home(self.tour.s._frame()):
            ctx = self.context.clone()
            finale_inventory._reset(ctx, *finale_inventory._HOME)
            if not finale_inventory._run(ctx, "回主界面", "无弹窗", {
                    "主界面判断-返回": {"max_hit": 12}, "有弹窗返回": {"max_hit": 6},
                    "回主界面": {"on_error": []}, "回主界面-继续返回": {"on_error": []},
                    "回主界面-关闭仓满": {"enabled": False}, "其他异常": {"next": []}}):
                raise RuntimeError("冠位结算后无法确认已返回终端")
        _, info = FriendCheck(self.tour.s, self.root, "identify").identify(home_only=True, verify_only=True)
        if info["tag"] != self.grant["tag"]:
            raise ValueError("游戏账号与清罐授权不符")
        return self.stock()

    def stock(self):
        previous = None
        for _ in range(10):
            im = self.tour.s._frame()
            pods = read_stock(im) if self.tour.at_home(im) else None
            ap = read_energy(im) if pods == 0 else None
            if pods is not None and previous == (pods, ap):
                self.affordable = usable_pods(ap, self.policy) if ap else None
                mfaalog.progress(f"终端已确认库存 {pods}/{CAPACITY} 个风暴罐。")
                return pods
            previous = (pods, ap)
            time.sleep(.2)
        raise ValueError("未在终端连续两次读到一致的库存和行动力")

    def open_shop(self):
        self.verify()
        return self.shop.open()

    def prepare(self, offer, amount):
        self.shop.prepare(offer, amount)

    def confirm(self, offer, amount):
        self.verify()
        # Telemetry is normally best effort. A purchase additionally requires
        # the local record of this exact pending quantity before tapping.
        progress = json.loads((self.folder / "progress.json").read_bytes())
        if (progress.get("stormPending") != amount or progress.get("stopReason")
                or progress["stormPodsBought"] + amount > self.grant["limit"]):
            raise ValueError("本次风暴罐兑换预留未核实")
        return self.shop.confirm(offer, amount, self.grant["day"], self._before_click)

    def _before_click(self):
        # A stale observation after pausing must never be used to pay.
        if (self.folder / "pause").exists():
            raise ValueError("兑换前已暂停，未提交订单")
        self.verify()

    def leave_shop(self):
        self.shop.leave()

    def enter(self, stock):
        from storm_navigation import enter
        self.verify()
        if enter(self.tour, self.stage, self.grant["day"], self.policy, expected_stock=stock) != self.stage:
            raise ValueError("未能核实原冠位关卡")
