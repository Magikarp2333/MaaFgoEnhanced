"""Read-only CN screen tour. All transitions are bounded and positively identified."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from maa.pipeline import JOCR

from modules.box.observations import Observations, load, save_report as _atomic, utc_now
from modules.box.stages import FIRST_PASS, REPORT, STEPS, plan_steps
from modules.box.tour import TRACK, gap_stages, missing_ids, resume, scan_queue, step_fields
from core.storage import within
from interlude_recognition import _ocr_items
from box_vision import compact

ORDER = FIRST_PASS
SORT = {"levels": "等级顺序", "np_list": "宝具等级顺序", "atkFou": "攻击力强化",
        "hpFou": "生命值强化", "equips": "等级顺序", "details": "等级顺序"}
TITLES = {"skills": "技能强化", "append": "追加技能强化", "np": "宝具强化",
          "rank": "强化任务", "interlude": "幕间物语", "mystic": "御主装备"}
MENU = "个人库存-打开菜单"
HOME = "幕间-主界面确认"
GATE = "幕间-迦勒底之门界面"


def missing(root, stage):
    """Missing from the current roster, excluding known duplicate servant instances."""
    kind = "equips" if stage == "equips" else "servants"
    path = root / "config/Inventory" / f"player_{kind}.json"
    if not path.is_file():
        return None
    base = json.loads(path.read_bytes())
    if base.get("region") not in (None, "CN"):
        raise ValueError("库存区服不匹配")
    scan = load(root)[kind]
    return missing_ids(base, scan, stage)


class Tour:
    def __init__(self, scanner, root, mode):
        self.s = scanner
        self.root = Path(root).resolve()
        self.mode = mode
        self.importing = mode.startswith("import_")
        path = REPORT if self.importing else "config/Inventory/box_run_cn.json"
        self.path = within(self.root / path, self.root)
        if mode not in ("identify", "single"):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.state = {"mode": mode, "done": [], "issues": {}, "reports": {}, "started": utc_now()}
        if mode in ("import_resume", "resume"):
            old = json.loads(self.path.read_bytes()) if self.path.is_file() else None
            self.mode, self.state = resume(mode, old)
        self.title_roi = (892, 0, 388, 85)

    def record(self, status, stage=None):
        self.state.update(status=status, stage=stage, updated=utc_now())
        _atomic(self.path, json.dumps(self.state, ensure_ascii=False, indent=2).encode())

    def title(self, im, text):
        return text in (compact(line) for line in self.s._text(im, self.title_roi))

    def words(self, im, roi, pattern):
        rec = self.s.context.run_recognition_direct("OCR", JOCR(roi=roi, threshold=.72), im)
        for word in _ocr_items(rec):
            if word["score"] >= .72 and re.fullmatch(pattern, compact(word["text"])):
                x, y, w, h = word["box"]
                return (x+w//2, y+h//2)
        return None

    def wait(self, check, message, seconds=6):
        deadline = time.monotonic() + seconds
        previous = False
        while time.monotonic() < deadline:
            image = self.s._frame()
            value = check(image)
            if value and previous:
                if not isinstance(value, tuple) or max(abs(a-b) for a,b in zip(value,previous)) <= 10:
                    return value
            previous = value
            time.sleep(.14)
        raise RuntimeError(message + "，保留现场")

    def tap(self, x, y, delay=.65):
        self.s._check()
        if not self.s.controller.post_click(round(x*self.s.sx), round(y*self.s.sy)).wait().succeeded:
            raise RuntimeError("导航点击失败")
        time.sleep(delay)

    def guarded(self, check, point, label):
        hit = self.wait(check, "未确认" + label)
        self.tap(*(point or hit))

    def back(self, title):
        self.guarded(lambda im: self.s._marker("主线-列表后退", im) and self.title(im, title), (94, 40), title)

    def at_home(self, im):
        return self.s._marker(HOME, im) and self.s._marker(MENU, im)

    def menu(self, team):
        # "Terminal" can reappear while the fade is still consuming the first tap.
        def opened(im):
            return self.s._marker("个人库存-打开编队菜单", im)
        for attempt in range(2):
            self.guarded(lambda im: self.at_home(im) and not opened(im), (1180, 650), "终端首页与菜单")
            try:
                self.wait(opened, "未确认底部菜单", 3)
                break
            except RuntimeError:
                if attempt or not self.at_home(self.s._frame()):
                    raise
        if team:
            self.guarded(opened, (300, 589), "编队入口")
        else:
            self.guarded(lambda im: self.s._marker("个人库存-打开编队菜单", im)
                         and self.words(im, (385, 515, 185, 189), "强化"), None, "强化入口")

    def find(self, check, label, roi=(684, 96, 527, 498), marker=None):
        """Scroll up to find the start if the menu retained a previous offset, then scan down."""
        self.wait(check, "无法确认列表")
        def locate(im):
            if check(im):
                if marker:
                    r = self.s.context.run_recognition(marker, im)
                    if r and r.hit and r.box is not None:
                        x, y, w, h = r.box
                        return x+w//2, y+h//2
                return self.words(im, roi, label)
        for d in (0, 1, 1, 1, 1, *([-1]*13)):
            if d:
                self.wait(check, "列表已变化")
                self.s._move(935, 188 if d > 0 else 535, 935, 535 if d > 0 else 188, 590)
            if locate(self.s._frame()):
                self.guarded(locate, None, label)
                return
        raise RuntimeError("未找到入口 " + label)

    def sort(self, stage):
        want = SORT[stage]
        def current(im):
            return self.title(im, "灵基一览") and self.words(im, (1030, 90, 185, 76), want)
        if current(self.s._frame()):
            return
        self.guarded(lambda im: self.title(im, "灵基一览") and self.s._active_inventory_tab(im),
                     (1112, 125), "灵基排序入口")
        def modal(im):
            return self.words(im, (455, 15, 389, 142), "可切换排列条件")
        self.guarded(lambda im: modal(im) and self.words(im, (168, 154, 946, 281), want),
                     None, "排序选项 " + want)
        self.guarded(lambda im: modal(im) and self.words(im, (714, 574, 300, 122), "决定"),
                     None, "排序决定")
        self.wait(current, "排序未切换到 " + want)

    def open_stage(self, stage):
        self.empty = False
        if stage in SORT or stage == "mystic":
            self.menu(True)
            team = lambda im: self.title(im, "编制") and self.s._marker("个人库存-点击灵基一览", im)
            if stage == "mystic":
                self.guarded(lambda im: team(im) and self.words(im, (770, 98, 431, 147), "队伍编制"),
                             None, "队伍编制")
                self.guarded(lambda im: self.title(im, "队伍编制")
                             and self.s._marker("御主礼装-识别编队并打开", im), (73, 676), "御主装备")
                self.wait(lambda im: self.s._marker("御主礼装-检测选择界面", im), "御主装备列表")
                return
            self.guarded(team, (982, 466), "灵基一览")
            self.wait(lambda im: self.title(im, "灵基一览") and self.s._active_inventory_tab(im), "灵基一览")
            tab = "equip" if stage == "equips" else "servant"
            if self.s._active_inventory_tab() != tab:
                self.tap(280 if tab == "equip" else 95, 122)
                self.wait(lambda im: self.s._active_inventory_tab(im) == tab, "灵基分类")
            self.sort(stage)
        elif stage in ("rank", "interlude"):
            self.find(self.at_home, "迦勒底之门", marker="幕间-进入迦勒底之门")
            self.find(lambda im: self.s._marker(GATE, im), TITLES[stage], (620, 85, 600, 575),
                      "幕间-选择幕间页签" if stage == "interlude" else None)
            node = "强化" if stage == "rank" else "幕间"
            def screen(im):
                if self.s._marker(node+"-列表界面", im):
                    return (1, 1)
                if (self.title(im, "迦勒底之门")
                        and self.words(im, (466, 230, 370, 145), "没有关卡")
                        and self.words(im, (510, 520, 261, 87), "关闭")):
                    return (640, 565)
            if self.wait(screen, TITLES[stage]) == (640, 565):
                self.tap(640, 565)
                self.wait(lambda im: self.s._marker(GATE, im), "迦勒底之门")
                self.empty = True
                return
            if not self.s._run_pipeline(node+"-列表复位"):
                raise RuntimeError("关卡列表归位失败")
        else:
            self.menu(False)
            self.find(lambda im: self.title(im, "强化"), "从者技能强化" if stage == "skills" else "追加技能强化")
            title = TITLES[stage]
            self.guarded(lambda im: self.title(im, title) and self.words(im, (10, 450, 365, 172), "点击选择"),
                         (184, 396), "空白从者选择框")
            grid = lambda im: self.title(im, title) and self.words(im, (854, 87, 220, 87), "筛选")
            self.guarded(grid, (971, 128), "技能列表筛选")
            self.guarded(lambda im: self.s._marker("个人库存-从者筛重置", im), (229, 638), "回到初始设定")
            self.guarded(lambda im: self.s._marker("个人库存-从者筛清空点决定", im),
                         (1050, 637), "筛选决定")
            self.wait(grid, "未返回技能列表")
            self.tap(1020 if stage == "skills" else 1240, 200)
            self.wait(grid, "未确认技能列表顶部")

    def leave(self, stage):
        if stage in SORT:
            self.back("灵基一览")
            self.back("编制")
        elif stage == "mystic":
            self.back("御主装备")
            self.back("队伍编制")
            self.back("编制")
        elif stage in ("rank", "interlude"):
            if not self.empty:
                self.back(TITLES[stage])
            if not self.at_home(self.s._frame()):
                self.back("迦勒底之门")
        else:
            self.back(TITLES[stage])
            self.back(TITLES[stage])
            self.back("强化")
        self.wait(self.at_home, "未返回终端首页", 12)

    def run(self):
        self.wait(self.at_home, "请从国服终端首页开始")
        s = self.s
        queue = scan_queue(self.mode, self.importing, ORDER)
        if self.importing and "levels" not in queue:
            if not (self.root / "config/Inventory/player_servants.json").is_file():
                raise ValueError("该账号还没有从者清单，请先运行完整导入或从者清单导入")
        for step in queue:
            if step in self.state["done"]:
                continue
            stage, retry, only = step_fields(step, self.mode, self.importing)
            targets = missing(self.root, stage) if retry and stage in TRACK else None
            if targets == set():
                self.state["issues"].pop(stage, None)
                self.state["done"].append(step)
                continue
            self.record("running", step)
            try:
                s._check()
                s.stage, s.obs, s.pages, s.inspected = stage, Observations(stage, only=only), 0, set()
                s.targets = targets
                s._focus(f"Box 第 {len(self.state['done'])+1}/{len(queue)} 项 · {STEPS.get(stage, step)}")
                self.open_stage(stage)
                if self.empty:
                    self.state["reports"][step] = {"written": 0, "empty": True, "at": utc_now()}
                    self.leave(stage)
                    self.state["issues"].pop(step, None)
                    self.state["done"].append(step)
                    self.record("running", step)
                    continue
                if stage in SORT:
                    document = s._overview()
                    if stage in ("levels", "equips") and (not retry or targets is None):
                        self.save_inventory(document)
                else:
                    s._paged()
                s._check()
                if targets is not None:
                    for kind, sid in list(s.obs.rows):
                        if sid not in targets:
                            s.obs.rows.pop((kind, sid))
                try:
                    report = s.obs.save(self.root, s.pages)
                    self.state["reports"][step] = report
                    self.state["issues"].pop(step, None)
                    if retry and stage in TRACK and not missing(self.root, stage):
                        self.state["issues"].pop(stage, None)
                except ValueError as exc:
                    if any(s.obs.rows.values()) and "没有可靠的新读数" not in str(exc):
                        raise
                    self.state["issues"][step] = str(exc)
                self.leave(stage)
                if step not in self.state["issues"]:
                    self.state["done"].append(step)
                self.record("running", step)
            except Exception as exc:
                self.state["issues"][step] = str(exc)[:240]
                self.record("interrupted", step)
                raise
        gaps = {}
        for key in gap_stages(queue, self.importing):
            ids = missing(self.root, key)
            if ids:
                gaps[key] = sorted(ids, key=int)
        self.state["missing"] = gaps
        self.record("partial" if self.state["issues"] or gaps else "complete")
        return self.state

    def save_inventory(self, document):
        file = within(self.root / "config/Inventory" / ("player_" + document["kind"] + ".json"), self.root)
        if file.exists():
            previous = json.loads(file.read_bytes())
            if previous.get("source") != "scan" or previous.get("count", 0) > document["count"] * 1.1:
                return
            _atomic(file.with_suffix(".json.pre-box.bak"), file.read_bytes())
        self.s._atomic_write_json(str(file), document)
