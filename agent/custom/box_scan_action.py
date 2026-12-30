"""Maa foreground CN Box task. Never enter battle, enhance, equip or save a party."""
from __future__ import annotations

from pathlib import Path
import re
import time
import traceback

import cv2
from maa.agent.agent_server import AgentServer
from maa.pipeline import JOCR

from core.paths import instance_root
from modules.box import readings
from modules.box.observations import Observations, quest_row
from modules.box.stages import SCOPES, stage_for
from bond_rotation_inspect import _read_progress
from formation_action import _norm_img
from inventory_scan_action import BuildPlayerInventory, DEFAULT_MAX_SERVANT_SWIPES, DEFAULT_MAX_EQUIP_SWIPES
from interlude_recognition import scan_entries, _ocr_items
from resource_package import resolve_resource_package
from strengthening_recognition import scan_strengthening
from support_action import SupportAction
import box_vision as vision
import mfaalog
import mystic_code

ROOT = instance_root()
IMPORT_STAGES = tuple(stage_for(k) for k in SCOPES if k not in ("bind", "bind_legacy"))
STAGES = ("levels", "details", "skills", "append", "np", "equips", "mystic", "rank", "interlude",
          "full", "repair", "resume", "bind", "bind_legacy", *IMPORT_STAGES)


def _recognize(grey):
    return SupportAction._ocr_run(grey, 3) or ""


def _confirm(rows, kind, first, second):
    for sid in first.keys() | second.keys():
        rows.pair(kind, sid, first.get(sid, {}), second.get(sid, {}))


_lines = readings.ocr_lines


def _quest_rows(report, stage, complete, identify=None):
    return readings.quest_rows(report, stage, complete, identify, quest_row, _lines)


@AgentServer.custom_action("scan_cn_box")
class ScanBox(BuildPlayerInventory):
    def _check(self):
        if self.context.tasker.stopping:
            raise RuntimeError("扫描已停止，保留旧数据")

    def _frame(self):
        self._check()
        image = _norm_img(self.controller.post_screencap().wait().get())
        if image is None or abs(image.shape[1]/image.shape[0] - 16/9) > .02:
            raise RuntimeError("需要横屏 16:9 游戏截图")
        return self._to_base(image)

    def _text(self, image, roi):
        raw = self.context.run_recognition_direct("OCR", JOCR(roi=roi, threshold=.72), image)
        return _lines(_ocr_items(raw))

    def _marker(self, name, image, override=None):
        found = (self.context.run_recognition(name, image, override) if override
                 else self.context.run_recognition(name, image))
        return bool(found and found.hit)

    def _move(self, x, y, end_x, end_y, duration=520):
        self._check()
        job = self.controller.post_swipe(round(x*self.sx), round(y*self.sy),
                                         round(end_x*self.sx), round(end_y*self.sy), duration)
        job.wait()
        if not job.status.succeeded:
            raise RuntimeError("滑动失败，已停止")
        time.sleep(.9)

    def _clothes(self, image):
        hits = []
        for sid, icons in self.icons.items():
            match = mystic_code.match_icon(image, icons, "list")
            if match and match.score >= mystic_code.THRESHOLD:
                hits.append((sid, match))
        result = {}
        for sid, hit in hits:
            x = hit.center[0]
            if any(abs(other.center[0]-x) < 30 and hit.score-other.score < .035
                   for other_id, other in hits if sid != other_id):
                continue
            roi = image[668:691, x-25:x+32]
            result[sid] = vision.mystic_level(roi, _recognize)
        return result

    def _quest(self, image):
        report = (scan_strengthening(self.context, image) if self.stage == "rank"
                  else scan_entries(self.context, image))

        def clear(y):
            return self._marker("Free-完成角标", image, {
                "Free-完成角标": {"recognition": {"param": {"roi": [624, y+100, 200, min(75, 720-y-100)]}}}
            }) if y + 120 < 720 else False

        def identify(ids, y, h):
            # Several classes can have the exact same rank-up title, including ordinal.
            # Only a matching owner portrait can break this tie.
            if len(ids) < 2 or h < 90:
                return None
            region = image[max(0, y-12):y+h+12, 617:777]
            ranks = []
            for sid in ids:
                best = -1
                for name in self.quest_faces.get(sid, []):
                    template = self._read_first_template(self.face_dirs, name)
                    if template is None:
                        continue
                    for size in (132, 140, 148, 158):
                        inner = cv2.resize(template, (size, size))[33:103, 23:115]
                        score = cv2.minMaxLoc(cv2.matchTemplate(region, inner, cv2.TM_CCOEFF_NORMED))[1]
                        best = max(best, score)
                if best < 0:
                    return None
                ranks.append((best, sid))
            ranks.sort(reverse=True)
            if ranks[0][0] >= .76 and ranks[0][0]-ranks[1][0] >= .09:
                return ranks[0][1]
            return None
        return _quest_rows(report, self.stage, clear, identify)

    def _check_page(self, frame):
        node = {"rank": "强化-列表界面", "interlude": "幕间-列表界面",
                "mystic": "御主礼装-检测选择界面"}.get(self.stage)
        if node:
            if self._marker(node, frame):
                return
        else:
            title = vision.compact("".join(self._text(frame, (400, 0, 880, 168))))
            if self.stage == "np" and "宝具强化" in title:
                return
            append = bool(re.search("追加|附加|被动", title))
            if (self.stage in ("skills", "append") and (self.stage == "append") == append
                    and re.search("技能强化|强化技能|技能升级|选择从者|从者选择|技能提升", title)):
                return
        raise RuntimeError("当前画面与所选项目不匹配，请停在指定列表，关闭筛选或弹窗")

    def _paged(self):
        if self.stage in ("skills", "append", "np"):
            catalog = [v for v in self._load_catalog("servant_list.json", "servants")
                       if v.get("collection_no") is not None]
            matrix, variants = vision.portrait_index(
                catalog, lambda name: self._read_first_template(self.face_dirs, name))
            kind = "servants"
            count = 3 if self.stage == "skills" else 5

            def read(frame):
                if self.stage == "np":
                    result = {}
                    for sid, x, y in vision.find_faces(frame, matrix, variants, 5):
                        lines = self._text(frame, (x, y, 157, 157))
                        result[sid] = {"tdLv": vision.np_card(lines) if sid not in result else None}
                    return result
                # The game remembers the sort mode separately on each screen.
                # Neither a filter reset nor "X/Y" proves this is a level.
                levels = not getattr(self, "importing", False) and vision.shows_level(self._text(frame, (1030, 90, 185, 76)))
                return vision.skill_cards(frame, matrix, variants, count, _recognize, read_levels=levels)
            drag, crop = (508, 552, 508, 330), (85, 190, 920, 435)
        elif self.stage == "mystic":
            self.icons = {sid: mystic_code._icons(self, item) for sid, item in mystic_code._catalog().items()}
            read, kind = self._clothes, "mysticCodes"
            drag, crop = (1135, 653, 690, 653), (553, 612, 657, 78)
        else:
            self.quest_faces = {int(i["id"]): i.get("images", []) for i in
                                self._load_catalog("servant_list.json", "servants")}
            read, kind = self._quest, "quests"
            drag, crop = (970, 560, 970, 256), (624, 108, 591, 486)
        x, y, w, h = crop
        signatures = []
        unchanged = 0
        for page in range(1, 21 if kind == "mysticCodes" else 401):
            frame = self._frame()
            self._check_page(frame)
            area = frame[y:y+h, x:x+w]
            sig = cv2.resize(cv2.cvtColor(area, cv2.COLOR_BGR2GRAY), (96, 48), interpolation=cv2.INTER_AREA)
            if signatures and cv2.absdiff(sig, signatures[-1]).mean() < 3:
                unchanged += 1
                if unchanged >= 2:
                    return
            elif kind == "mysticCodes" and any(cv2.absdiff(sig, old).mean() < 3 for old in signatures):
                return
            else:
                unchanged = 0
            signatures.append(sig)
            first = read(frame)
            time.sleep(.25)
            check = self._frame()
            self._check_page(check)
            second = read(check)
            if page == 1 and kind == "servants" and not any(
                    any(row.get(k) is not None for k in ("skillLvs", "appendLvs", "tdLv")) for row in first.values()):
                if not first:
                    raise RuntimeError("未定位到卡片，请选用中等图标、核对界面并回到顶部")
            _confirm(self.obs, kind, first, second)
            if self.stage in ("skills", "append"):
                field = "skillLvs" if self.stage == "skills" else "appendLvs"
                verified = sum(field in row for row in self.obs.rows.values())
                mfaalog.info(f"[Box] {self.stage} 第{page}屏，累计定位 {len(self.obs.rows)}，已确认技能 {verified}")
            self.pages = page
            self._focus(f"国服 Box 第 {page} 屏，已定位 {len(self.obs.rows)} 项")
            if self.page_limit and page >= self.page_limit:
                return
            self._move(*drag)
        if kind != "mysticCodes":
            raise RuntimeError("达到页面上限，无法确认到底")

    def _status(self, image):
        found, pair = _read_progress(self.context, image)
        if not found:
            raise RuntimeError("未确认从者详情页，已停止，不再点击")
        result = vision.detail(self._text(image, (733, 118, 539, 552)))
        anchor = self.context.run_recognition("羁绊换人-详情等级标签", image)
        if anchor and anchor.hit:
            _, y, _, _ = anchor.best_result.box
            # The CN detail pane lists HP on the left and ATK on the right.
            for key, x in (("hpFou", 797), ("atkFou", 994)):
                value = vision.counter(image[y-136:y-105, x:x+153], _recognize)
                if value is not None:
                    result[key] = value
        if pair:
            result.update(bond_level=pair[0], bond_limit=pair[1])
        return result

    def _inspect(self, sid, x, y, reference):
        self._check()
        fresh = self._frame()
        left, top = x-42, y-28
        def same(image):
            return cv2.absdiff(image[top:top+48, left:left+84],
                               reference[top:top+48, left:left+84]).mean() < 8
        if not same(fresh) or self._active_inventory_tab(fresh) != "servant" or not self._current_icon_layout_active(fresh):
            raise RuntimeError("从者列表已移动，停止详情读取")
        self._move(x, y, x, y, 1100)
        first = self._frame()
        a = self._status(first)
        time.sleep(.25)
        b = self._status(self._frame())
        self.obs.pair("servants", sid, a, b)
        if (not self.obs.only or "tdLv" in self.obs.only) and ("tdLv" not in a or a.get("tdLv") != b.get("tdLv")):
            # Scroll the information pane only; never open enhancement controls.
            previous = first[230:480, 750:1190]
            for _ in range(10):
                self._move(1000, 502, 1000, 224, 420)
                image = self._frame()
                if not self._marker("羁绊换人-详情等级标签", image) and not self._marker("Box-详情关闭标记", image):
                    raise RuntimeError("详情滚动后界面未知，停止操作")
                current = image[230:480, 750:1190]
                if cv2.absdiff(previous, current).mean() < 2:
                    break
                previous = current
                left_np = vision.detail(self._text(image, (721, 146, 550, 546))).get("tdLv")
                if left_np:
                    time.sleep(.2)
                    right_np = vision.detail(self._text(self._frame(), (721, 146, 550, 546))).get("tdLv")
                    self.obs.pair("servants", sid, {"tdLv": left_np}, {"tdLv": right_np})
                    if left_np == right_np:
                        break
        self._check()
        if not self._marker("Box-详情关闭标记", self._frame()):
            raise RuntimeError("未确认详情关闭按钮，保留现场")
        if not self._run_pipeline("个人库存-详情返回列表"):
            raise RuntimeError("从者详情返回失败")
        returned = self._frame()
        if not same(returned) or not self._current_icon_layout_active(returned):
            raise RuntimeError("未回到原从者列表，已停止")
        self.inspected.add(sid)

    def _observe_box(self, hits, first, second):
        self.pages += 1
        a, b = self._to_base(first), self._to_base(second)
        ce = self.stage == "equips"
        kind = "equips" if ce else "servants"
        for sid, (_, (cx, cy), _) in hits.items():
            self._check()
            targets = getattr(self, "targets", None)
            if targets is not None and sid not in targets:
                continue
            x, y = round(cx/self.sx), round(cy/self.sy)
            top = y - (45 if ce else 62)
            if top < 161 or top+32 > 706:
                continue
            def read(image):
                return vision.inventory_field(image, x, y, self.stage, _recognize)
            self.obs.pair(kind, sid, read(a), read(b))
            if (self.stage == "details" and sid not in self.inspected and 220 <= y <= 612
                    and (not self.detail_limit or len(self.inspected) < self.detail_limit)):
                self._inspect(sid, x, y, b)

    def _overview(self):
        if not self._in_inventory_overview():
            raise RuntimeError("请从编成打开灵基一览后再启动")
        # Maa keeps max_hit counters across run_task calls within one tour.
        # Each fresh filter pass needs its own budget, including a retry.
        for node in ("个人库存-从者筛小幅下滑找从者", "个人库存-从者删除活动筛选", "个人库存-礼装删除活动筛选"):
            if self.context.get_hit_count(node) and not self.context.clear_hit_count(node):
                raise RuntimeError("无法重置库存筛选次数，已停止")
        self.rarity_dirs = [str(Path(d) / "个人库存/稀有度") for d in self.image_roots]
        self._load_rarity_anchor()
        self.current_list = None
        self.current_scan_recoveries = 0
        self.bond_equips_only = False
        self.max_servant_swipes = DEFAULT_MAX_SERVANT_SWIPES
        self.max_equip_swipes = DEFAULT_MAX_EQUIP_SWIPES
        document = self._build_equip_inventory() if self.stage == "equips" else self._build_servant_inventory()
        if not document:
            raise RuntimeError("灵基一览未确认到底，旧数据未更改")
        return document

    def run(self, context, argv):
        self.context, self.controller = context, context.tasker.controller
        try:
            if resolve_resource_package(context, caller="Box 练度扫描") != "cn":
                raise ValueError("Box 练度扫描仅支持国服")
            opts = (context.get_node_data(argv.node_name) or {}).get("attach", {})
            self.stage = opts.get("stage")
            self.importing = self.stage in IMPORT_STAGES
            self.detail_limit = int(opts.get("detail_limit", 0))
            self.page_limit = int(opts.get("page_limit", 0))
            if self.stage not in STAGES or not 0 <= self.detail_limit <= 1000 or not 0 <= self.page_limit <= 400:
                raise ValueError("扫描范围无效")
            self.targets = None
            self.obs = Observations(self.stage)
            self.inspected = set()
            self.pages = 0
            self._init_paths()
            frame = self._init_scale()
            if frame is None or abs(self.sx/self.sy - 1) > .02:
                raise ValueError("无法读取横屏 16:9 截图")
            from box_friend import identify
            from box_tour import Tour
            if self.stage in ("bind", "bind_legacy"):
                _, info = identify(self, ROOT, adopt=self.stage == "bind_legacy")
                action = "已建立" if info["created"] else "已加载"
                if info["legacyFiles"]:
                    action += f"并接续 {info['legacyFiles']} 份原有记录"
                return self._result(True, f"{info['label']} · {action} Box")
            if self.stage in ("full", "repair", "resume", *IMPORT_STAGES):
                home, account = identify(self, ROOT, home_only=True)
                report = Tour(self, home, self.stage).run()
                gaps = sum(len(v) for v in report.get("missing", {}).values())
                return self._result(bool(report["done"]), f"{account['label']} · Box 已完成 {len(report['done'])} 项，"
                                    f"{len(report['issues'])} 项需重试，{gaps} 条字段缺失，可在战斗工坊查看。")
            tour = Tour(self, ROOT, "single")
            tour.empty = False
            if self.stage in ("levels", "details", "equips"):
                if not self._in_inventory_overview():
                    raise RuntimeError("请先进入灵基一览")
                tab = "equip" if self.stage == "equips" else "servant"
                if self._active_inventory_tab() != tab:
                    tour.guarded(lambda im: tour.title(im, "灵基一览") and self._active_inventory_tab(im),
                                 (280 if tab == "equip" else 95, 122), "灵基一览")
                    tour.wait(lambda im: self._active_inventory_tab(im) == tab, "灵基分类")
                tour.sort(self.stage)
                self._overview()
            else:
                self._paged()
            self._check()
            # A manually opened page carries no player identifier. Hold all
            # observations in memory until the same session has returned home.
            tour.leave(self.stage)
            home, account = identify(self, ROOT, home_only=True)
            self._check()
            report = self.obs.save(home, self.pages)
            return self._result(True, f"{account['label']} · Box 本次更新 {report['written']} 项，"
                                f"待复查 {len(report['review'])} 项。未识别字段保留历史值。")
        except Exception as exc:
            mfaalog.error(f"[Box] {exc}\n{traceback.format_exc()}")
            return self._result(False, f"Box 扫描中断：{exc}")
