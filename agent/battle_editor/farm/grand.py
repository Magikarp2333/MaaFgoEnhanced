"""Project account presets into the single active Grand slot for a Grand quest."""
from __future__ import annotations

from itertools import zip_longest

from ..storage import EditorError
from .laplace import Rejected

SLOTS = ("equip1", "equip2", "equip3")
SWITCH = "grandBondEquipSkillChange"
# Chaldea's canBeGrandSvtRewardEquip checks every skill, including the MLB one.
REWARD_FUNCTIONS = {"servantFriendshipUp", "expUp", "qpUp", "qpDropUp", "userEquipExpUp",
                    "friendPointUp", "friendPointUpDuplicate", "eventDropRateUp"}


def stage_info(quest):
    """A closed edition may still be simulated, but cannot authorize a run."""
    from .routes import cn_day, grand_stage
    try:
        stage = grand_stage(quest, cn_day())
    except ValueError as exc:
        return None, {"executionBlocker": str(exc)}
    return stage, {"ap": stage["ap"], "stormPods": stage["stormPods"]}


def preset_blocker(owner, summary=None):
    """Grand slots are read-only during automatic formation."""
    preset = owner.get("grand") or {}
    if not all(preset.get(k) for k in SLOTS):
        return "自动出击需要登记本人冠位的普通、羁绊和奖励三槽礼装。"
    if any(preset[k].get("uncertain") for k in SLOTS) or type(preset.get(SWITCH)) is not bool:
        return "请补全冠位礼装的等级、满破状态和羁绊效果开关。"
    if summary is not None:
        if (summary.get("switchRequired") is not False
                or summary.get("bondMode") != ("np50" if preset[SWITCH] else "bond")):
            return "本方案与已登记的冠位羁绊效果不符，请先在游戏中切换、更新 BOX 并重新搜索。"
        if (summary.get("grandGraphId") != preset["grandGraphId"]
                or any(summary.get(k) != {f: preset[k][f] for f in ("id", "lv", "limitBreak")} for k in SLOTS)):
            return "冠位槽或三槽礼装与本人预设不符，请重新导入。"
    return None


def _modes(preset, mode):
    if not preset.get("equip2"):
        return [] if mode == "np50" else [None]
    current = preset.get(SWITCH)
    if mode == "auto":
        return [True, False] if current is not False else [False, True]
    if mode == "preset":
        if current is None:
            raise EditorError("farm_box", "未登记冠位羁绊礼装效果，请补录开关或选择自动比较、原效果、初始 50% NP。")
        return [current]
    return [mode == "np50"]


def _activate(member, change):
    active = dict(member, grandSvt=True, classBoardData={} if change is None else {SWITCH: change})
    for key in SLOTS:
        ce = member["grand"].get(key)
        if ce:
            active[key] = {k: ce[k] for k in ("id", "lv", "limitBreak")}
    return active


class GrandQuest:
    """One immutable set of public mechanics, shared by all candidate replays."""

    def __init__(self, public, box, quest):
        if (quest.get("extraDetail") or {}).get("isUseGrandBoard") != 1:
            raise Rejected("关卡资料未开启冠位刻痕，无法确认冠位机制")
        self.public = public
        self.box = box
        self.graphs = {g["id"]: g for g in public.get("grand_graph")}
        self.details = {d["baseClassId"]: d for g in self.graphs.values() for d in g["details"]}
        self.boards = public.get("class_board") if box.get("classBoards") else []
        self.by_class = {c["classId"]: b for b in self.boards for c in b["classes"]}
        self.stats = list(box.get("classStatistics", []))
        explicit = {s["classId"] for s in self.stats if s["type"] == 1}
        for board in self.boards:
            if board["id"] >= 10000 or str(board["id"]) not in box["classBoards"]:
                continue
            # EX shares one counter per board. Never count unlocked but unenhanced nodes.
            ids = [c["classId"] for c in board["classes"]]
            if ids and explicit.isdisjoint(ids):
                self.stats.append(dict(classId=ids[0], type=1, typeVal=len(self._squares(ids[0]))))
        self.registered = {sid for sid, m in box["servants"].items() if m.get("grand")}
        self.warnings = []
        if not self.boards:
            self.warnings.append("未登记本人刻痕，按未强化回放。")
        elif not box.get("classStatistics"):
            self.warnings.append("缺少职阶统计，按已强化刻痕数计算，其他养成统计按零处理。")
        self.warnings.append("助战不套用本人的刻痕和冠位预设，请核对实际助战。")
        if any(m.get("grand") for m in box["supports"]):
            self.warnings.append("助战列表无法确认礼装等级，冠位助战的礼装按 1 级回放，保留满破要求。")

    def _squares(self, class_id):
        board = self.by_class.get(class_id)
        if not board:
            return []
        squares = self.box["classBoards"].get(str(board["id"]), {}).get("enhancedSquares", [])
        if set(squares) - {s["id"] for s in board["squares"]}:
            raise EditorError("farm_box", f"刻痕盘 {board['id']} 有无法识别的强化节点，请核对国服数据。")
        return squares

    def _validate(self, member):
        sid, preset = member["svtId"], member["grand"]
        svt = self.public.get("servant", sid)
        graph = self.graphs.get(preset["grandGraphId"])
        if not graph or not any(d["baseClassId"] == svt["classId"] for d in graph["details"]):
            raise EditorError("farm_box", f"从者 #{sid} 不符合登记的冠位槽，请核对冠位编号。")
        if member["lv"] < graph["condSvtLv"] or min(member["skillLvs"]) < graph["condSkillLv"]:
            raise EditorError("farm_box", f"从者 #{sid} 的等级或主动技能不符合冠位选定条件，请补全练度。")
        ids = [preset[k]["id"] for k in SLOTS if k in preset]
        if len(ids) != len(set(ids)):
            raise EditorError("farm_box", f"从者 #{sid} 的冠位预设重复使用同一礼装。")
        if preset.get("equip2") and preset["equip2"]["id"] != svt.get("bondEquip"):
            raise EditorError("farm_box", f"冠位第二槽必须使用从者 #{sid} 本人的羁绊礼装。")
        if preset.get("equip3"):
            ce = self.public.get("equip", preset["equip3"]["id"])
            types = {f["funcType"] for s in ce["skills"] for f in s["functions"]}
            if ce.get("collectionNo", 0) <= 0 or not types or types - REWARD_FUNCTIONS:
                raise EditorError("farm_box", f"从者 #{sid} 的冠位第三槽只能装备奖励提升礼装。")
        return svt["classId"]

    def _board_np(self, class_id):
        """Estimate self-charge from active Grand signs for route generation only."""
        grand_class = self.details[class_id]["grandClassId"]
        active = set(self._squares(grand_class))
        charge = 0
        for square in self.by_class.get(grand_class, {}).get("squares", []):
            if square["id"] not in active:
                continue
            for fn in (square.get("targetSkill") or {}).get("functions", []):
                if fn["funcType"] != "gainNp" or fn["funcTargetType"] != "self":
                    continue
                value = fn["svals"][0]
                charge += value["Value"]
                if value.get("CondParamRangeType") == 2 and value.get("CondParamRangeMaxCount"):
                    cap = value["CondParamRangeMaxCount"]
                    bond = sum(s["typeVal"] for s in self.stats
                               if s["type"] == 2 and s["classId"] in value["CondParamRangeTargetId"])
                    charge += min(cap, bond) * value["CondParamRangeMaxValue"] // cap
        return charge / 100

    def variations(self, options):
        allowed = self.registered - set(options["exclude"])
        if not allowed:
            raise EditorError("farm_box", "本人冠位均在排除或满绊名单内，助战不能替代本人冠位。")
        if options.get("_automatic"):
            allowed = {sid for sid in allowed if not preset_blocker(self.box["servants"][sid])}
            if not allowed:
                raise EditorError("farm_box", "没有可用的本人冠位，请核对三槽礼装、羁绊开关、满绊及排除名单。")
        supports = []
        for support in self.box["supports"]:
            if support.get("grand"):
                self._validate(support)
                support = _activate(support, _modes(support["grand"], "preset")[0])
                for key in SLOTS:
                    if support.get(key):
                        support[key]["lv"] = 1
            supports.append(support)
        for sid in sorted(allowed, key=lambda n: (n != options.get("attacker"), n)):
            own = self.box["servants"][sid]
            class_id = self._validate(own)
            for switch in _modes(own["grand"], options.get("grandBondMode", "preset")):
                active = _activate(own, switch)
                active["_boardNp"] = self._board_np(class_id)
                servants = {**self.box["servants"], sid: active}
                yield {**self.box, "servants": servants, "supports": supports}, {**options, "_grandId": sid}

    def candidates(self, generate, quest, catalog, options, *, pinned=None, reserve=False):
        def routes(box, opts):
            for item in generate(box, quest, catalog, opts):
                yield box, opts, item

        # A single maxTrials budget, round-robin across EX choices and bond modes.
        variants = list(self.variations(options))
        if pinned:
            selected = next(((box, opts) for box, opts in variants
                             if opts["_grandId"] == pinned.get("grandId")), None)
            if selected:
                yield selected[0], selected[1], pinned
            if reserve:
                if not selected:
                    raise Rejected("本人冠位已不可用，只换后排模式停止")
                return
        pools = [routes(box, opts) for box, opts in variants]
        if not pools:
            raise EditorError("farm_box", "初始 50% NP 需要在冠位第二槽登记本人羁绊礼装。")
        for group in zip_longest(*pools):
            yield from (entry for entry in group if entry is not None)

    def board(self, row, class_id):
        board = dict(row.get("classBoardData", {}))
        if row["supportType"] != "friend":
            board.update(classBoardSquares=self._squares(class_id), classStatistics=self.stats)
            if row.get("grandSvt"):
                board["grandClassBoardSquares"] = self._squares(self.details[class_id]["grandClassId"])
        return board

    def add_player(self, player, row, svt):
        player["grand_svt"] = bool(row.get("grandSvt"))
        player["class_board_data"] = self.board(row, svt["classId"])
        if not player["is_friend"] and not player["grand_svt"] and row["svtId"] in self.registered:
            # A second EX Grand outside the dedicated slot retains its stat bonus only.
            detail = self.details[svt["classId"]]
            player["atk_fou"] += detail["adjustAtk"]
            player["hp_fou"] += detail["adjustHp"]

    def summary(self, team):
        slot, row = next((i, m) for i, m in enumerate(team, 1)
                         if m.get("grandSvt") and m["supportType"] == "none")
        sid = row["svtId"]
        board = self.board(row, self.public.get("servant", sid)["classId"])
        preset = self.box["servants"][sid]["grand"]
        return dict(verified=True, slot=slot, svtId=sid, grandGraphId=preset["grandGraphId"],
                    bondMode="none" if not row.get("equip2") else "np50" if board[SWITCH] else "bond",
                    switchRequired=board.get(SWITCH) != preset.get(SWITCH) and bool(row.get("equip2")),
                    baseSquares=len(board["classBoardSquares"]), grandSquares=len(board["grandClassBoardSquares"]),
                    **{k: row[k] for k in SLOTS if k in row})
