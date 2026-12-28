"""Desktop-only checkpoints for the lease-bound CN farm runner."""
import json
import os
from pathlib import Path
import re
import time

from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction
from maa.pipeline import JOCR

from box_friend import FriendCheck
from box_scan_action import ROOT, ScanBox
from box_tour import SORT, Tour
from interlude_recognition import _ocr_items
from mission_solver.data_loader import weekly_entry
from mission_solver.live import read_rows, validate_reading
from resource_package import resolve_resource_package
import mfaalog


class LogTour(Tour):
    def _icon(self, image):
        # 1280x720 terminal. The mission sheet is to the right of the red gift box.
        tile = image[626:698, 490:565]
        return (self.at_home(image) and .28 < (tile.min(axis=2) > 185).mean() < .73
                and tile[32:42, 31:44].mean() > 172)

    def tab(self, image):
        if self.at_home(image):
            return None
        return self.words(image, (0, 0, 1280, 245), r"(每周任务|本周任务|周常任务|每周|周常|周任务|周限定任务)")

    def _page(self, goals, required):
        image = self.s._frame()
        if not self.tab(image):
            raise ValueError("周常页签已消失")
        rec = self.s.context.run_recognition_direct("OCR", JOCR(roi=(0, 100, 1280, 590), threshold=.78), image)
        return read_rows(goals, _ocr_items(rec), required=required)

    def weekly(self, goals, mission_ids=None):
        ids = {g["id"] for g in goals}
        required = ids if mission_ids is None else set(mission_ids)
        if not required or not required <= ids:
            raise ValueError("周常核对范围与当周任务不符")
        self.guarded(self._icon, (529, 666), "终端的御主任务入口")
        self.guarded(self.tab, None, "每周任务页签")
        remaining = {}
        # Walk both directions as the game can retain the last scroll offset.
        for step in range(14):
            first = self._page(goals, required)
            time.sleep(.28)
            second = self._page(goals, required)
            for key, value in first.items():
                if key in second:
                    if second[key] != value or remaining.setdefault(key, value) != value:
                        raise ValueError("两帧或跨页周常读数不一致")
            if len(remaining) == len(required):
                break
            if step < 13:
                start, end = (520, 275) if step < 5 else (275, 520)
                self.s._move(655, start, 655, end)
        validate_reading([g for g in goals if g["id"] in required], remaining)
        self.guarded(lambda im: self.tab(im) and self.s._marker("主线-列表后退", im),
                     (90, 40), "御主任务返回按钮")
        self.wait(self.at_home, "未从周常页返回终端", 12)
        return remaining


@AgentServer.custom_action("farm_route_checkpoint")
class FarmCheckpoint(ScanBox):
    def repair(self, cmd):
        from battle_editor.box_accounts import current
        from battle_editor.box_management import _revision
        from battle_editor.farm import planner, repair
        from modules.box.observations import Observations

        home, info = current(ROOT)
        if not info or info["tag"] != cmd["tag"]:
            raise ValueError("BOX 补读前账号发生变化")
        revision = _revision(ROOT)
        requests = repair.requests(ROOT, planner._account(ROOT), cmd["options"])
        if not requests or planner.fingerprint(requests) != cmd["requestDigest"]:
            raise ValueError("BOX 缺项与预检不一致")
        self.importing = True
        self.page_limit = self.detail_limit = 0
        self._init_paths()
        tour = Tour(self, home, "identify")
        batch = Observations("farm_ocr")
        pages = 0
        for stage, targets in requests.items():
            self._check()
            tour.wait(tour.at_home, "请先返回国服终端")
            self.stage, self.pages, self.inspected = stage, 0, set()
            self.targets = set(targets)
            self.obs = Observations(stage, only=repair.STAGES["details"] if stage == "details" else None)
            tour.open_stage(stage)
            if stage in SORT:
                self._overview()  # Never save the scanned inventory over the login roster.
            else:
                self._paged()
            tour.leave(stage)
            repair.collect(batch, self.obs, stage, targets)
            pages += self.pages
        FriendCheck(self, ROOT, "identify").identify(home_only=True, verify_only=True)

        def check():
            self._check()
            if current(ROOT)[0] != home or revision != _revision(ROOT):
                raise ValueError("补读时账号或 BOX 已变化，未写入")

        check()
        if not batch.rows:
            raise ValueError("没有可靠的 BOX 补读结果，未出击")
        report = batch.save(home, pages, before_write=check)
        return {"written": report["written"], "revision": _revision(ROOT)}

    def run(self, context, argv):
        self.context, self.controller = context, context.tasker.controller
        try:
            folder = Path(os.environ["MAAFGO_PROGRESS_DIR"])
            cmd = context.get_node_data(argv.node_name)["attach"]
            token, step = cmd["nonce"], cmd["step"]
            if not re.fullmatch("[a-f0-9]{32}", token) or resolve_resource_package(context, caller="自动周回") != "cn":
                raise ValueError("周回核验参数无效")
            if self._init_scale() is None or abs(self.sx / self.sy - 1) > .02:
                raise ValueError("需要横屏 16:9 游戏截图")
            tour = LogTour(self, ROOT, "identify")
            response = {}
            if step == "account":
                _, info = FriendCheck(self, ROOT, "identify").identify(home_only=True, verify_only=True)
                response["tag"] = info["tag"]
            elif step == "box":
                response.update(self.repair(cmd))
            elif step == "weekly":
                day, week = weekly_entry()
                if not week or day.isoformat() != cmd["day"] or week["id"] != cmd["weekId"]:
                    raise ValueError("周常日期或任务已变更")
                goals = [dict(g, id=str(g["id"])) for g in week["missions"]]
                response["remaining"] = tour.weekly(goals, cmd.get("missionIds"))
            elif step == "home":
                tour.wait(tour.at_home, "未确认终端首页", 12)
            elif step == "support":
                select = cmd["select"]
                if select not in ("关卡选择", "迦门-选择种火副本", "迦门-选择修炼场副本") or context.get_hit_count(select) != 1:
                    raise ValueError("未确认唯一目标副本点击")
                tour.wait(lambda im: self._marker("关卡选择-确认进入助战界面", im), "未确认助战选择页")
            else:
                raise ValueError("未知周回核验步骤")
            self._check()
            (folder / "route.json").write_text(json.dumps(dict(response, nonce=token)), "utf8")
            return CustomAction.RunResult(success=True)
        except Exception as exc:
            mfaalog.error(f"自动周回核验停止：{exc}")
            return CustomAction.RunResult(success=False)
