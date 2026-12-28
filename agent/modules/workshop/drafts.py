"""Resolve, merge and summarize draft plans. Only the caller can apply a preview."""
from __future__ import annotations

from .schema import invalid

if __package__ and __package__.endswith(".modules.workshop"):
    from ...core.storage import ProjectError as EditorError
else:
    from core.storage import ProjectError as EditorError


def _resolve_name(names, kind, spelling, issues):
    if spelling is None:
        return None
    if type(spelling) is int:
        if names.row(kind, spelling) is None:
            raise invalid(f"目录里没有 ID {spelling}。")
        return names.canonical_id(spelling) if kind == "servants" else spelling
    identity, issue = names.resolve(kind, spelling)
    if issue is not None:
        issues.append(issue)
    return identity


_ACTION_PEOPLE = {"skill": ("actor", "target"), "master": ("target",),
                  "swap": ("out", "in"), "np": ("actor",), "card": ("actor",),
                  "auto": (), "retire": ("actor",)}


def _action_slot(reference, roster, names, issues):
    if reference is None:
        return None
    slot, spelling = reference["slot"], reference["name"]
    identity = roster.get(slot)
    if identity is None:
        raise invalid(f"第 {slot} 位尚未确定从者，请先确认编队。")
    if spelling is not None:
        candidates = names.slot_candidates(spelling)
        if not any(row["id"] == names.canonical_id(identity) for row in candidates):
            reason = f'第 {slot} 位的从者和“{spelling}”对不上。'
            issues.append({"name": spelling, "kind": "servants", "candidates": candidates,
                           "message": reason})
            raise invalid(reason)
    return slot


def plan_from(result, names, current, base=None, *, headless=False):
    """The requested change only; merge_plan lays it over the earlier preview. base: slot -> {svtId, support}."""
    base = base or {}
    slots, requested_turns = result["team"], result["turns"]
    if (len({row["slot"] for row in slots}) != len(slots)
            or len({row["turn"] for row in requested_turns}) != len(requested_turns)):
        raise invalid("编队位置和回合各只能写一次。")

    issues, skipped, team, turns, notes = [], [], [], [], []

    def attribute(first, text=None, field=None, **where):
        """Notes name the slot or turn they are about, so the preview card can mark it without reading the text."""
        if text is not None:
            skipped.append(text)
        texts = [issue["message"] for issue in issues[first:]] + ([text] if text is not None else [])
        extra = {"field": field} if headless and field else {}
        notes.extend({**note(item, **where), **extra} for item in texts)

    for row in sorted(slots, key=lambda item: item["slot"]):
        where, first = f'编队第 {row["slot"]} 位', len(issues)
        def report(text, field="equips"):
            attribute(len(issues), f"{where}：{text}", field=field, slots=[row["slot"]])

        field = "servant"
        try:
            prior = base.get(row["slot"])
            if row["servant"] is None:
                if prior is None:
                    raise invalid("这个位置还没有从者，请写出 servant。")
                identity = prior["svtId"]
            else:
                identity = _resolve_name(names, "servants", row["servant"], issues)
            if identity is None:
                attribute(first, field=field, slots=[row["slot"]])
                continue
            support = row["support"] if row["support"] is not None else bool(prior and prior["support"])
            field = "equips"  # Remaining name lookups all concern equipment.
            fields = _member_fields(row, names, issues, report)
            # Only the fields this call sets travel with the preview; absent means unchanged.
            member = {"slot": row["slot"], "svtId": identity, "support": support,
                      "equipId": fields["equips"][0]["id"] if fields["equips"] else None,
                      **{key: value for key, value in fields.items() if value is not None}}
            team.append(member)
            attribute(first, field=field, slots=[row["slot"]])
        except EditorError as exc:
            attribute(first, f"{where}：{exc.message}", field=field, slots=[row["slot"]])

    code, first = None, len(issues)
    try:
        code = _resolve_name(names, "mysticCodes", result["mysticCode"], issues)
        attribute(first)
    except EditorError as exc:
        attribute(first, f"御主礼装：{exc.message}")

    roster = {member["slot"]: member["svtId"] for member in [*current["team"], *base.values(), *team] if member}
    for row in requested_turns:
        turn, actions = row["turn"], []
        for index, action in enumerate(row["actions"], 1):
            kind, first = action["kind"], len(issues)
            try:
                people = {key: _action_slot(action[key], roster, names, issues) for key in _ACTION_PEOPLE[kind]}
                if kind == "swap" and people["in"] == people["out"]:
                    raise invalid("换入与换出必须是不同的编队位。")
                actions.append({key: people.get(key, value) for key, value in action.items()})
                attribute(first, turn=turn)
            except EditorError as exc:
                attribute(first, f"第 {turn} 回合第 {index} 个动作：{exc.message}", turn=turn)
        if actions:
            turns.append({"turn": turn, "mode": row["mode"], "actions": actions})

    unique = {}
    for item in notes:
        key = (item["text"], tuple(item["slots"]), item["turn"], item.get("field")) if headless else item["text"]
        unique.setdefault(key, item)
    plan = {"team": team, "mysticCodeId": code, "turns": turns, "unresolved": list(unique.values())}
    return plan, issues, skipped


def note(text, slots=(), turn=None):
    """One line on the preview card's 待确认 list, with the editor slots (1–6) or turn it concerns."""
    return {"text": text, "slots": sorted(slots), "turn": turn}

# Member requirement fields: the model's name, the editor's key, and the range the editor's member panel accepts.
_RANGES = {"level": ("lv", 1, 120, "等级"), "np": ("tdLv", 1, 5, "宝具等级"), "ascension": ("limitCount", 0, 4, "灵基阶段")}
MEMBER_FIELDS = ("lv", "tdLv", "limitCount", "skillLvs", "appendLvs", "grandSvt", "equips")
_EQUIP_CANDIDATES = 3


def _member_fields(row, names, issues, report):
    """Requested member fields; None keeps the current value. Out-of-range values are reported and left out."""
    fields = dict.fromkeys(MEMBER_FIELDS)
    for name, (key, low, high, label) in _RANGES.items():
        value = row[name]
        if value is not None and not low <= value <= high:
            report(f"{label} {value} 超出 {low}–{high}，未写入。", name)
        elif value is not None:
            fields[key] = value
    for name, key, count, low, label in (("skills", "skillLvs", 3, 0, "技能等级"), ("appends", "appendLvs", 5, 0, "追加技能等级")):
        values = row[name]
        if values is None:
            continue
        if not values or len(values) > count or any(not low <= value <= 10 for value in values):
            report(f"{label} {values} 应为最多 {count} 项、每项 {low}–10，未写入。", name)
        else:
            fields[key] = values
    fields["grandSvt"] = row["grand"]
    if row["equips"] is not None:
        if len(row["equips"]) > _EQUIP_CANDIDATES:
            report(f"礼装候选最多 {_EQUIP_CANDIDATES} 个，只写入前 {_EQUIP_CANDIDATES} 个。")
        equips = []
        for item in row["equips"][:_EQUIP_CANDIDATES]:
            identity = _resolve_name(names, "equips", item["equip"], issues)
            if identity is None:
                continue
            level = item["level"]
            if level is not None and not 1 <= level <= 100:
                report(f"礼装等级 {level} 超出 1–100，未写入。")
                level = None
            equips.append({"id": identity, "lv": level, "limitBreak": item["limitBreak"]})
        # A list whose names all failed is a question, not a request to clear the slot's equipment.
        if equips or not row["equips"]:
            fields["equips"] = equips
    return fields


def merge_plan(earlier, change, *, bond_notes=None):
    """Lay a write_plan change over the earlier preview: named slots and fields, named turns, a named mystic code."""
    if earlier is None:
        return change
    team = {row["slot"]: row for row in earlier["team"]}
    for row in change["team"]:
        prior = team.get(row["slot"])
        if prior is not None and prior["svtId"] == row["svtId"]:
            merged = {**prior, **row}
            if "equips" not in row:
                merged["equipId"] = prior["equipId"]
            team[row["slot"]] = merged
        else:
            team[row["slot"]] = row
    turns = {row["turn"]: row for row in earlier["turns"]} | {row["turn"]: row for row in change["turns"]}
    plan = {"team": [team[slot] for slot in sorted(team)],
            "mysticCodeId": change["mysticCodeId"] if change["mysticCodeId"] is not None else earlier["mysticCodeId"],
            "turns": [turns[turn] for turn in sorted(turns)], "unresolved": list(change["unresolved"])}
    if bond := earlier.get("bond"):
        notices = plan["unresolved"] if bond_notes is None else bond_notes
        patched = {row["slot"]: row for row in bond["patch"]}
        # Another servant, or equipment named over the planner's choice, undoes what bond planning chose there.
        undone = sorted(row["slot"] for row in change["team"] if (edit := patched.get(row["slot"])) and (
            row["svtId"] != edit["svtId"] or ("equips" in row and (edit["added"] or edit["equips"]))))
        if undone:
            notices.append(note(f'第 {"、".join(map(str, undone))} 位改动涉及羁绊优化的补位或换装，'
                                "羁绊估算已移除，需要时重新调用 optimize_bond。", undone))
        else:
            plan["bond"] = bond
            if patched.keys() & {row["slot"] for row in change["team"]}:
                notices.append(note("改了羁绊优化过的成员的其他要求，补位和礼装保留，羁绊估算仍是改动前的值。"))
    return plan


def preview_roster(plan, preview):
    """slot -> {slot, svtId, support}: the workshop's members, then the preview's named members and bond fills."""
    slots = {row["slot"]: row for row in plan["team"] if row}
    if preview is not None:
        slots.update({row["slot"]: row for row in preview["team"]})
        for row in (preview.get("bond") or {"patch": ()})["patch"]:
            if row["added"]:
                slots[row["slot"]] = {"slot": row["slot"], "svtId": row["svtId"],
                                      "support": row["member"].get("supportType") == "friend"}
    return slots


def _model_slot(row):
    return {**row, "slot": row["slot"] + 1}


def team_summary(entry, names):
    team, fit = entry["team"], entry["fit"]
    slots = [
        {"slot": position, "id": member["svtId"], "name": names.get(member["svtId"], ""),
         "support": member["support"], "equipId": member["equipId"]}
        for position, member in enumerate(team["servants"], 1) if member
    ]
    model_fit = {**fit, "missing": [slot + 1 for slot in fit["missing"]],
                 "confirm": [_model_slot(item) for item in fit["confirm"]]}
    return {"id": team["id"], "name": team["name"], "turnCount": team["turnCount"],
            "upvotes": team["upvotes"], "servants": slots, "fit": model_fit}


def _turns(data):
    """Each attack ends a turn. Front positions are those at the time of the action."""
    turns, current = [], []
    actions = data.get("actions") if isinstance(data, dict) else None
    for action in actions if isinstance(actions, list) else ():
        if not isinstance(action, dict):
            continue
        kind, svt = action.get("type"), action.get("svt")
        options = action.get("options") if isinstance(action.get("options"), dict) else {}
        if kind == "skill" and type(action.get("skill")) is int:
            entry = {"skill": action["skill"] + 1, "by": "御主" if svt is None else f"前排{svt + 1}"}
            if type(options.get("playerTarget")) is int:
                entry["target"] = f"前排{options['playerTarget'] + 1}"
            current.append(entry)
        elif kind == "retire" and type(svt) is int:
            current.append({"retire": f"前排{svt + 1}"})
        elif kind == "attack":
            cards = action.get("attacks") if isinstance(action.get("attacks"), list) else []
            nps = [f"前排{card['svt'] + 1}" for card in cards
                   if isinstance(card, dict) and card.get("isTD") is True and type(card.get("svt")) is int]
            turns.append({"turn": len(turns) + 1, "actions": current, "noblePhantasms": nps})
            current = []
    return turns


def unapplied_preview(turns, plan):
    """The last preview of earlier turns, unless the workshop changed since (applied or edited by hand)."""
    for turn in reversed(turns):
        previews = [item["data"] for item in turn["events"] if item["event"] == "plan"]
        if previews:
            # Turns recorded before the workshop summary was kept per turn give no way to tell.
            return previews[-1] if turn.get("plan") == plan else None
    return None
