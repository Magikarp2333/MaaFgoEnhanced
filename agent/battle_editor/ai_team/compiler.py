"""Compile an isolated MCP workshop preview without running the browser or a device."""
from __future__ import annotations

from copy import deepcopy

from ..catalog import build_catalog
from ..special_choices import match_special_skill
from ..storage import EditorError, encode_json
from ..validation import DEFAULTS, MAX_ACTIONS, ORDER_CHANGE_IDS, card_color, validate_battle
from .chat_tools import WorkshopTools, merge_plan, note, plan_from, plan_schema, preview_roster
from .plan import MAX_IMPORTED_TURNS


def _fail(message, details=None):
    raise EditorError("workshop_compile", message, details=details)


def _roster(plan):
    # A subsequent write can put requirements on a slot first filled by the
    # bond optimizer. Explicit edits win, just as they do in _members.
    slots = preview_roster({"team": []}, plan)
    if plan:
        slots.update({row["slot"]: row for row in plan["team"]})
    return slots


def _check_changes(previous, plan, replaced):
    """Do not silently redirect an existing action when a slot changes hands."""
    before = _roster(previous)
    after = _roster(plan)
    changed = {slot for slot, row in before.items() if slot not in after or
               (row["svtId"], row["support"]) != (after[slot]["svtId"], after[slot]["support"])}
    for row in previous["turns"]:
        if row["turn"] in replaced:
            continue
        refs = {action.get(key) for action in row["actions"] for key in ("actor", "target", "in", "out")}
        if slots := changed & refs:
            plan["unresolved"].append(note(
                f'第 {row["turn"]} 回合涉及已变更的成员，请用 replace 重新指定该回合。',
                sorted(slots), row["turn"]))


class HeadlessWorkshopTools(WorkshopTools):
    """Each call edits this session's preview. There is no separate browser draft."""

    _active_quest = None
    _team_errors = ()

    @staticmethod
    def definitions():
        tools = WorkshopTools.definitions()
        for row in tools:
            if row["function"]["name"] == "write_plan":
                row["function"]["parameters"] = plan_schema(headless=True)
        return tools

    def _check_team(self, plan, quest):
        if quest:
            plan["quest"] = {"key": quest["key"], "name": quest["name"]}
        roster = _roster(plan)
        issues = self._team_issues(roster.values(), quest)
        plan["unresolved"].extend(issues)
        return [issue["text"] for issue in issues]

    def write_plan(self, questKey, **parameters):
        previous = self.preview
        quest = self._quest(questKey) if questKey is not None else self._active_quest
        base = _roster(previous)
        change, issues, skipped = plan_from(parameters, self.plan_names, self.current_plan, base, headless=True)
        # Browser previews are changes against the editor document. Here
        # append refers to a turn already in the session.
        turns = {r["turn"]: r for r in (previous or {}).get("turns", [])}
        replaced = {r["turn"] for r in parameters["turns"] if r["mode"] == "replace"}
        for row in change["turns"]:
            prior = turns.get(row["turn"])
            if row["mode"] == "append" and prior:
                row["actions"] = prior["actions"] + row["actions"]
        change["turns"].extend(deepcopy(r) for r in parameters["turns"]
                               if r["mode"] == "replace" and not r["actions"])
        notices = []
        plan = merge_plan(previous, change, bond_notes=notices)
        plan["turns"].sort(key=lambda row: row["turn"])
        if sum(len(row["actions"]) for row in plan["turns"]) > 3 * MAX_ACTIONS:
            _fail("动作过多，请拆分方案。")
        if previous:
            touched = {r["slot"]: r for r in parameters["team"]}
            changed = {r["slot"] for r in change["team"] if r["slot"] in base
                       and base[r["slot"]]["svtId"] != r["svtId"]}
            for issue in previous["unresolved"]:
                if issue["text"] in self._team_errors:
                    continue  # Recomputed below, including quest changes and bond fills.
                if issue["turn"] is not None:
                    fixed = issue["turn"] in replaced
                elif issue["slots"]:
                    fixed = any(s in changed or touched.get(s, {}).get(issue.get("field")) is not None
                                for s in issue["slots"])
                else:
                    fixed = parameters["mysticCode"] is not None
                if not fixed and issue not in plan["unresolved"]:
                    plan["unresolved"].append(issue)
            _check_changes(previous, plan, replaced)
            warnings = [*previous.get("warnings", []), *(notice["text"] for notice in notices)]
            if warnings:
                plan["warnings"] = list(dict.fromkeys(warnings))
        self._team_errors = self._check_team(plan, quest)
        self.preview, self._active_quest = plan, quest
        has_draft = bool(plan["team"] or plan["turns"] or plan.get("bond") or plan["mysticCodeId"])
        status = "preview" if has_draft else "clarification_needed"
        return {"status": status, "plan": plan, "quest": plan.get("quest"),
                "nameIssues": issues, "teamIssues": self._team_errors, "skipped": skipped}, None

    def optimize_bond(self, questKey, **parameters):
        previous = self.preview
        quest = self._quest(questKey) if questKey is not None else self._active_quest
        result, event = self._optimize_bond(quest, parameters)
        self._active_quest = quest
        self.preview.pop("warnings", None)
        if previous:
            self.preview["unresolved"] = [i for i in previous["unresolved"] if i["text"] not in self._team_errors]
            _check_changes(previous, self.preview, set())
        self._team_errors = self._check_team(self.preview, self._active_quest)
        result["unresolved"] = self.preview["unresolved"]
        return result, event


def _members(plan):
    members = [None] * 6
    edits = (plan.get("bond") or {}).get("patch", [])
    for edit in edits:
        if edit["added"]:
            members[edit["slot"] - 1] = deepcopy(edit["member"])
    for item in plan["team"]:
        index = item["slot"] - 1
        member = members[index] or deepcopy(DEFAULTS["servant"])
        if member.get("svtId", item["svtId"]) != item["svtId"]:
            _fail(f'第 {index + 1} 位和羁绊补位冲突，请重新规划。')
        member.update(svtId=item["svtId"], supportType="friend" if item["support"] else "none")
        for key in ("lv", "tdLv", "limitCount", "skillLvs", "appendLvs", "grandSvt"):
            if item.get(key) is not None:
                member[key] = deepcopy(item[key])
        if item.get("equips") is not None:
            for key in ("equip1", "ceId", "ceLv", "ceLimitBreak"):
                member.pop(key, None)
            options = [{k: v for k, v in equip.items() if v is not None} for equip in item["equips"]]
            if options:
                member["equip1"] = options[0]
                if len(options) > 1:
                    options[0]["candidates"] = options[1:]
        elif item.get("equipId") is not None:
            member["equip1"] = {"id": item["equipId"]}
        members[index] = member
    for edit in edits:
        if edit["added"]:
            continue
        member = members[edit["slot"] - 1]
        if not member or member["svtId"] != edit["svtId"]:
            _fail(f'第 {edit["slot"]} 位已变更，请重新规划羁绊。')
        for key, value in edit["equips"].items():
            if key == "equip1":
                for legacy in ("ceId", "ceLv", "ceLimitBreak"):
                    member.pop(legacy, None)
            if value is None:
                member.pop(key, None)
            else:
                member[key] = deepcopy(value)
    return members


class _Actions:
    def __init__(self, members, mystic, catalog, guards):
        self.members, self.mystic, self.guards = members, mystic, guards
        self.meta = {row["id"]: row for row in catalog["servants"]}
        for row in catalog["servants"]:
            for alias in row.get("aliases", []):
                if type(alias) is int:
                    self.meta.setdefault(alias, row)
        # Entries are initial party indexes, never servant IDs (own + support).
        self.order = [i if member else None for i, member in enumerate(members)]
        self.actions, self.delegate, self.menus = [], {}, []
        self.queues, self.explicit = {}, set()

    def position(self, ref, *, back=False):
        if type(ref) is not int or not 1 <= ref <= 6 or ref - 1 not in self.order:
            _fail(f"{self.where}所指的编队位 {ref} 为空或从者已经退场。")
        slot = self.order.index(ref - 1)
        if (slot >= 3) != back:
            _fail(f"{self.where}编队第 {ref} 位此时不在{'后排' if back else '前排'}。")
        return slot

    def binding(self, slot):
        initial = self.order[slot]
        return {"actor": {"initialSlot": initial, "svtId": self.members[initial]["svtId"]}} if self.guards else {}

    def menu(self, slot, skill, choice):
        member = self.members[self.order[slot]]
        group, known = match_special_skill(member, skill, self.meta.get(member["svtId"]))
        if choice is not None and (not known or type(choice) is not int or not 1 <= choice <= len(group["options"])):
            _fail(f"{self.where}选项无效或无法确认技能菜单，请核对技能版本。")
        if not known:
            return
        options, field = group["options"], group["field"]
        value = group["defaultValue"] if choice is None else options[choice - 1]["value"]
        if choice is not None:
            self.explicit.add(field)
        self.queues.setdefault(field, []).append(value)
        self.menus.append({"turn": self.turn, "action": self.index, "slot": self.order[slot] + 1,
                           "skill": skill + 1, "options": [row["label"] for row in options],
                           "choice": next(i for i, row in enumerate(options, 1) if row["value"] == value),
                           "defaulted": choice is None})

    def card(self, action, used):
        kind = action["kind"]
        if kind == "auto":
            return {"isAuto": True}
        if kind == "np":
            slot = self.position(action["actor"])
            return {"svt": slot, "card": -1, "isTD": True, **self.binding(slot)}
        color = action["color"]
        number = {"arts": 1, "buster": 2, "quick": 3}[color]
        if action["actor"] is None:
            return {"anyServant": True, "cardType": number, "isTD": False}
        slot = self.position(action["actor"])
        deck = self.meta.get(self.members[self.order[slot]]["svtId"], {}).get("cards") or []
        taken = {card["card"] for card in used if card.get("svt") == slot}
        if len(deck) == 5:
            for index, item in enumerate(deck):
                if card_color(item) == color and index not in taken:
                    return {"svt": slot, "card": index, "cardType": number, "isTD": False, **self.binding(slot)}
        _fail(f"{self.where}缺少完整牌组或没有剩余的 {color} 卡。")

    def skill(self, action):
        kind = action["kind"]
        if kind == "swap":
            if self.mystic not in ORDER_CHANGE_IDS:
                _fail(f"{self.where}当前御主礼装不能换人。")
            a, b = self.position(action["out"]), self.position(action["in"], back=True)
            self.delegate.setdefault("replaceMemberIndexes", []).append([a, b - 3])
            self.order[a], self.order[b] = self.order[b], self.order[a]
            return {"type": "skill", "svt": None, "skill": 2}
        if kind == "retire":
            slot = self.position(action["actor"])
            raw = {"type": "retire", "svt": slot, **self.binding(slot)}
            incoming = next((i for i in range(3, 6) if self.order[i] is not None), None)
            if incoming is None:
                _fail(f"{self.where}退场后没有可递补的从者。")
            self.order[slot] = self.order.pop(incoming)
            self.order.append(None)
            return raw
        if kind not in ("skill", "master"):
            _fail(f"{self.where}无法编译未知动作 {kind}。")
        skill = action["skill"] - 1
        raw = {"type": "skill", "skill": skill, "svt": None}
        if kind == "skill":
            slot = self.position(action["actor"])
            raw.update(svt=slot, **self.binding(slot))
            self.menu(slot, skill, action.get("choice"))
        elif skill == 2 and self.mystic in ORDER_CHANGE_IDS:
            _fail(f"{self.where}请用 swap 指明换入与换出的从者。")
        options = {}
        if action.get("target") is not None:
            options["playerTarget"] = self.position(action["target"])
        if action.get("enemy") is not None:
            options["enemyTarget"] = action["enemy"] - 1
        if options:
            raw["options"] = options
        return raw

    def compile(self, rows):
        turns = {row["turn"]: row for row in rows}
        last = max(turns, default=0)
        if len(turns) != len(rows) or any(type(t) is not int or not 1 <= t <= MAX_IMPORTED_TURNS for t in turns):
            _fail("回合编号重复或超出工坊范围。")
        for turn in range(1, last + 1):
            row = turns.get(turn, {"mode": "replace", "actions": []})
            if row.get("mode") not in ("append", "replace"):
                _fail(f"第 {turn} 回合没有明确使用编队位，请用 write_plan 指定 mode 和动作。")
            cards = []
            for index, action in enumerate(row["actions"], 1):
                self.turn, self.index = turn, index
                self.where = f"第 {turn} 回合第 {index} 个动作，"
                if action["kind"] in ("np", "card", "auto"):
                    if len(cards) == 3:
                        _fail(self.where + "每回合最多安排三张卡。")
                    cards.append(self.card(action, cards))
                elif cards:
                    _fail(self.where + "出卡后不能再安排技能、换人或退场。")
                else:
                    self.actions.append(self.skill(action))
            self.actions.append({"type": "attack", "attacks": cards})
        for field in sorted(self.explicit):
            self.delegate[field] = self.queues[field]


def compile_workshop(root, preview, catalog=None):
    """Build a fresh editor document. No partial result, save or automatic launch."""
    if not preview:
        _fail("当前工坊没有预览，请先调用 write_plan。")
    if preview.get("unresolved"):
        _fail("当前预览仍有未确认的项目，请先修正。", {"unresolved": preview["unresolved"]})
    catalog = build_catalog(root) if catalog is None else catalog
    members = _members(preview)
    if not any(members[:3]):
        _fail("请先指定至少一名前排从者。")
    data = deepcopy(DEFAULTS["newBattle"])
    team = data["team"]
    team.update(onFieldSvts=members[:3], backupSvts=members[3:])
    if preview.get("mysticCodeId") is not None:
        team["mysticCode"]["mysticCodeId"] = preview["mysticCodeId"]
    guards = any(a["kind"] == "retire" for row in preview["turns"] for a in row["actions"])
    compiler = _Actions(members, team["mysticCode"]["mysticCodeId"], catalog, guards)
    compiler.compile(preview["turns"])
    data["actions"] = compiler.actions
    if compiler.delegate:
        data["delegate"] = compiler.delegate
    report = validate_battle(data, catalog)
    if not report["valid"]:
        raise EditorError("validation_failed", "编译后的作业未通过校验，请按问题位置修正。", details=report)
    encode_json(data)
    warnings = [issue["message"] for issue in report["issues"]]
    warnings.extend(preview.get("warnings", []))
    warnings.extend((preview.get("bond") or {}).get("warnings", []))
    if preview.get("mysticCodeId") is None:
        warnings.append("未指定御主礼装，沿用工坊新作业预设 210。")
    if any(menu["defaulted"] for menu in compiler.menus):
        warnings.append("有特殊技能采用默认选项，请核对 skillChoices 并按需指定 choice。")
    if preview.get("quest"):
        warnings.append("关卡用于工坊出战限制核对，本作业不包含自动选关。")
    return {"data": data, "validation": report, "warnings": warnings, "skillChoices": compiler.menus}
