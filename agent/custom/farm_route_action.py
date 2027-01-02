"""Shared CN Grand navigation and desktop-only farm runner checkpoints."""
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
from core.device import is_android
from interlude_recognition import _ocr_items
from mission_solver.data_loader import weekly_entry
from mission_solver.live import read_rows, shared_progress, validate_reading
from resource_package import resolve_resource_package
import mfaalog


def _weekly_bar_matches(image, cy, current, total):
    """Veto contradictory OCR only. Never derive a value from the progress bar."""
    # In a normalized CN card the upper half of the bar is clear of the
    # counter glyphs. Ignore unclassified columns (text, overlays, highlights).
    y = round(cy)
    strip = image[y-16:y-7, 607:963, :3].astype("int16")
    b, g, r = strip.transpose(2, 0, 1)
    green = ((g > 135) & (g > b+42) & (g > r+45)).sum(axis=0) >= 4
    gray = ((g > 45) & (g < 150) & (abs(b-g) < 15) & (abs(r-g) < 15)).sum(axis=0) >= 4
    if (green | gray).mean() < .70:
        return True
    boundary = round(len(green) * current / total)
    # Small fills have a minimum width. Only reject substantial disagreement
    # on either side of the expected transition, allowing for that offset.
    return green[boundary:].sum() <= 30 and gray[:boundary].sum() <= 30


class LogTour(Tour):
    def _grand_words(self, im, roi, *, line=False):
        rec = self.s.context.run_recognition_direct("OCR", JOCR(roi=roi, threshold=.40, only_rec=line), im)
        return _ocr_items(rec)

    def open_grand_card(self, target, day):
        from battle_editor.farm.laplace import PublicData
        from battle_editor.farm.routes import grand_card, grand_stage, grand_target
        from storm_navigation import _card_words

        stage = grand_target(target)
        if target != stage or any(self.s.context.get_hit_count(node) != 1 for node in (
                "冠位戴冠战列表", "冠位戴冠战-职介", "冠位戴冠战-进入副本", "戴冠战-先下滑到最下面")):
            raise ValueError("未确认唯一的冠位战入口、目标职阶和挑战入口")
        if is_android():
            from battle.runtime import run_policy
            from battle_editor.farm.android_grand import get_android_quest
            policy = run_policy.ACTIVE[self.s.context.get_task_job().job_id]
            policy.verify()
            quest = get_android_quest(self.root, policy.project.name, stage)
        else:
            quest = PublicData(self.root, offline=True).get("quest", stage["questId"], stage["phase"])
        if grand_stage(quest, day) != stage:
            raise ValueError("冠位关卡的开放条件或入场消耗与预览不一致")

        def words(im, roi, *, line=False):
            return _card_words(im, self._grand_words(im, roi, line=line))

        def card(im):
            if self.s._marker("戴冠战-确定弹窗有打开", im) or self.s._marker("冠位戴冠战-助战确认", im):
                return None
            return grand_card(words(im, (650, 82, 581, 626)), stage, lambda roi: words(im, roi, line=True))

        # The class page can remember its last scroll position. Walk toward
        # the first card, then cover both sets of seven EX encounters.
        for direction in (0, *([1] * 8), *([-1] * 10)):
            if direction:
                start, end = (214, 555) if direction > 0 else (555, 214)
                self.s._move(944, start, 944, end, 640)
            hit = self.wait(card, "未在冠位列表中确认目标职阶")
            if hit != (-1, -1):
                self.tap(*hit)
                return stage, quest
        raise ValueError("未唯一识别冠位钻研战名称、难度及 AP 消耗")

    def grand_select(self, target, day):
        from battle_editor.farm.routes import grand_dialog, grand_stage
        from core.paths import program_root
        from storm_navigation import _dialog

        stage, quest = self.open_grand_card(target, day)
        words = self._grand_words

        def entry(im):
            if self.s._marker("风暴罐不足", im) or self.s._marker("戴冠战-体力不足", im):
                raise ValueError("风暴罐或自然 AP 不足，未补充道具")
            if self.s._marker("冠位戴冠战-助战确认", im):
                if stage["stormPods"]:
                    raise ValueError("未核验风暴罐副本的确认弹窗，停在助战页")
                return (0, 0)
            if not self.s._marker("戴冠战-确定弹窗有打开", im):
                return None
            start = self.s.context.run_recognition("进本-点击任务开始", im)
            if not start or not start.hit or start.box is None:
                return None
            if not grand_dialog(words(im, (174, 53, 932, 425)), stage, lambda roi: words(im, roi, line=True),
                                check_header=lambda: _dialog(im, program_root(self.root), stage, None)):
                return None
            x, y, w, h = start.box
            return x + w // 2, y + h // 2

        start = self.wait(entry, "冠位钻研战确认弹窗的职阶、难度或消耗不匹配")
        if start != (0, 0):
            self.tap(*start)
        self.wait(lambda im: self.s._marker("冠位戴冠战-助战确认", im), "未进入冠位助战页", 12)
        return grand_stage(quest, day)

    def _icon(self, image):
        # 1280x720 terminal. The mission sheet is to the right of the red gift box.
        tile = image[626:698, 490:565]
        return (self.at_home(image) and .28 < (tile.min(axis=2) > 185).mean() < .73
                and tile[32:42, 31:44].mean() > 172)

    def tab(self, image):
        if self.at_home(image):
            return None
        return self.words(image, (0, 0, 1280, 245), r"(每周任务|本周任务|周常任务|每周|周常|周任务|周限定任务)")

    def _filter(self, image):
        # All tabs are labelled even when inactive. Require the blue selected
        # weekly tab and the filter text inside its own button, left of 统一领取.
        blue, _, red = image[120:158, 728:818, :3].mean(axis=(0, 1))
        if blue < red + 45:
            return None
        rec = self.s.context.run_recognition_direct("OCR", JOCR(roi=(704, 101, 398, 138), threshold=.78), image)
        labels = []
        weekly = False
        for word in _ocr_items(rec):
            x, y, w, h = word["box"]
            if word["score"] < .80:
                continue
            text = re.sub(r"\s", "", word["text"])
            if 711 < x+w/2 < 844 and 105 < y+h/2 < 173 and text == "周常":
                weekly = True
            if 951 < x+w/2 < 1091 and 188 < y+h/2 < 236 and text in ("全部", "进行中", "已达成"):
                labels.append(text)
        return labels[0] if weekly and len(labels) == 1 else None

    def _show_all(self):
        transitions = {"进行中": "已达成", "已达成": "全部"}
        expected = None
        for _ in range(3):
            current = self.wait(self._filter, "未确认周常筛选")
            if ((expected and current != expected) or self._filter(self.s._frame()) != current):
                raise ValueError("周常筛选状态已变化，保留现场")
            if current == "全部":
                return
            expected = transitions[current]
            self.tap(1020, 212)
        raise ValueError("未切换至全部周常")

    def _page(self, goals, required):
        image = self.s._frame()
        if self._filter(image) != "全部":
            raise ValueError("未确认全部周常，保留现场")
        self._panel = image[250:680:4, 665:1000:4, :3].astype("int16")
        rec = self.s.context.run_recognition_direct("OCR", JOCR(roi=(588, 239, 499, 474), threshold=.78), image)
        return read_rows(goals, _ocr_items(rec), required=required, weekly_panel=True,
                         counter_matches=lambda key, cy, n, total: _weekly_bar_matches(image, cy, n, total),
                         retry_rows=getattr(self, "_retry_rows", None))

    def weekly(self, goals, mission_ids=None):
        ids = {g["id"] for g in goals}
        required = ids if mission_ids is None else set(mission_ids)
        if not required or not required <= ids:
            raise ValueError("周常核对范围与当周任务不符")
        self.guarded(self._icon, (529, 666), "终端的御主任务入口")
        self.guarded(self.tab, None, "每周任务页签")
        self._show_all()
        remaining = {}
        previous = self._panel = None
        reverse = False
        repositioned = set()
        # Walk both directions as the game can retain the last scroll offset.
        for step in range(14):
            self._retry_rows = {}
            first = self._page(goals, required)
            time.sleep(.28)
            second = self._page(goals, required)
            for key, value in first.items():
                if key in second:
                    if second[key] != value or remaining.setdefault(key, value) != value:
                        raise ValueError("两帧或跨页周常读数不一致")
            resolved = shared_progress(goals, remaining, required)
            if len(resolved) == len(required):
                break
            # Revisit a covered row above the help text once. Do not commit
            # estimates or count one frame twice, even after a short swipe.
            covered = [(y, key) for key, y in self._retry_rows.items()
                       if key not in resolved and key not in repositioned]
            if covered and step < 13:
                top, key = min(covered)
                repositioned.add(key)
                shift = min(230, max(115, round((top - 300) * .85)))
                self.s._move(655, 520, 655, 520-shift)
                previous = None
                continue
            # Compare only the list body, excluding the animated help area.
            # A stationary list changes direction once, never implies completion.
            if previous is not None and abs(previous - self._panel).mean() < 2:
                if reverse:
                    break
                reverse = True
            previous = self._panel
            if step < 13:
                reverse = reverse or step >= 5
                start, end = (275, 520) if reverse else (520, 275)
                self.s._move(655, start, 655, end)
        validate_reading([g for g in goals if g["id"] in required], resolved)
        self.guarded(lambda im: self.tab(im) and self.s._marker("主线-列表后退", im),
                     (90, 40), "御主任务返回按钮")
        self.wait(self.at_home, "未从周常页返回终端", 12)
        return resolved


def _desktop_checkpoint(cls):
    return cls if is_android() else AgentServer.custom_action("farm_route_checkpoint")(cls)


@_desktop_checkpoint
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
            elif step == "relogin":
                from farm_relogin import recover_terminal
                recover_terminal(tour)
            elif step == "box":
                response.update(self.repair(cmd))
            elif step == "weekly":
                day, week = weekly_entry()
                if not week or day.isoformat() != cmd["day"] or week["id"] != cmd["weekId"]:
                    raise ValueError("周常日期或任务已变更")
                goals = [dict(g, id=str(g["id"])) for g in week["missions"]]
                response["remaining"] = tour.weekly(goals, cmd.get("missionIds"))
            elif step == "home":
                from modules.farm.storm_stock import read_home_ap, read_home_stock
                tour.wait(tour.at_home, "未确认终端首页", 12)
                if (energy := read_home_ap(tour)) is not None:
                    response["apCurrent"] = energy
                if cmd.get("readPods") and (stock := read_home_stock(tour)) is not None:
                    response["podsCurrent"] = stock
            elif step == "support":
                select = cmd["select"]
                if isinstance(select, dict):
                    response["grandStage"] = tour.grand_select(select, cmd["day"])
                elif (select not in ("关卡选择", "迦门-选择种火副本", "迦门-选择修炼场副本", "迦门-QP本识别等级", "任务开始")
                      or context.get_hit_count(select) != 1):
                    raise ValueError("未确认唯一目标副本点击")
                else:
                    marker = "OrdealCall-已到助战" if select == "任务开始" else "关卡选择-确认进入助战界面"
                    tour.wait(lambda im: self._marker(marker, im), "未确认助战选择页")
            else:
                raise ValueError("未知周回核验步骤")
            self._check()
            (folder / "route.json").write_text(json.dumps(dict(response, nonce=token)), "utf8")
            return CustomAction.RunResult(success=True)
        except Exception as exc:
            mfaalog.error(f"自动周回核验停止：{exc}")
            return CustomAction.RunResult(success=False)
