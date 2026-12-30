"""Minimal account-bound projections from a CN login and later confirmed readings."""
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path

from . import box_scan
from .box_accounts import current, inventory_lock
from .capture_inventory import _integer
from .stat_fields import MISSION_TABLES
from .storage import EditorError, within

if __package__.endswith(".battle_editor"):
    from ..mission_solver.data_loader import weekly_entry
    from ..mission_solver.weekly import plan_week
else:
    from mission_solver.data_loader import weekly_entry
    from mission_solver.weekly import plan_week

CN = timezone(timedelta(hours=8))
FILE = "config/Inventory/farm_progress_cn.json"


def _stamp(value):
    try:
        stamp = datetime.fromisoformat(value)
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


def _rows(tables, name, field, week):
    result = {}
    for row in tables.get(name, []):
        key = _integer(row.get(field))
        if key is None or ("missionTargetId" in row and _integer(row["missionTargetId"]) != week):
            continue
        # A duplicated key is ambiguous even if one row happens to be readable.
        result[key] = None if key in result else row
    return result


def project_week(tables, captured_at):
    stamp = _stamp(captured_at)
    if not stamp or not MISSION_TABLES.keys() & tables.keys():
        return None
    _, week = weekly_entry("CN", stamp.astimezone(CN).date())
    if not week:
        return None
    wid = week["id"]
    states = _rows(tables, "userEventMission", "missionId", wid)
    fixes = _rows(tables, "userEventMissionFix", "missionId", wid)
    details = _rows(tables, "userEventMissionConditionDetail", "conditionDetailId", wid)
    remaining = {}
    for goal in week["missions"]:
        mid, total = goal["id"], goal["count"]
        if mid in states and states[mid] is None:
            continue
        state = _integer(states.get(mid, {}).get("missionProgressType"))
        if state in (4, 5):  # Cleared or reward collected.
            remaining[str(mid)] = 0
            continue
        values = set()
        for rows, key, column in ((fixes, mid, "num"), (details, goal.get("detailId"), "progressNum")):
            if key not in rows:
                continue
            value = _integer((rows[key] or {}).get(column))
            if value is None or not 0 <= value <= 2**31-1:
                values.clear()
                break
            # A single kill/drop counter can satisfy multiple thresholds.
            values.add(max(0, total - value))
        if len(values) == 1:
            remaining[str(mid)] = values.pop()
    return {"weekId": wid, "remaining": remaining, "total": len(week["missions"]),
            "capturedAt": captured_at}


def _path(home):
    return within(Path(home) / FILE, Path(home))


def supplement_week(home, tables, captured_at):
    """Fill only absent counters. Preserve the original observation time per field."""
    incoming = project_week(tables, captured_at)
    if not incoming or not incoming["remaining"]:
        return None, 0
    _, week = weekly_entry("CN", _stamp(captured_at).astimezone(CN).date())
    existing, _ = resolve(home, week)
    additions = {k: v for k, v in incoming["remaining"].items() if k not in existing}
    if not additions:
        return None, 0
    old = box_scan.load(home).get("weekly") or {}
    prior, times = {}, {}
    if old.get("weekId") == incoming["weekId"]:
        for k, value in old["remaining"].items():
            if k in existing and value == existing[k]:
                prior[k] = value
                times[k] = old.get("timestamps", {}).get(k, old["capturedAt"])
    return dict(incoming, remaining={**prior, **additions}, timestamps=times), len(additions)


def _load(home):
    path = _path(home)
    if not path.is_file():
        return {"schema": 1, "region": "CN", "caps": {}}
    try:
        if path.stat().st_size > 1024 * 1024:
            raise ValueError
        state = json.loads(path.read_bytes())
        if state["schema"] != 1 or state["region"] != "CN" or not isinstance(state["caps"], dict):
            raise ValueError
        if any(not sid.isascii() or not sid.isdigit() or len(sid) > 10 or not _stamp(at)
               for sid, at in state["caps"].items()):
            raise ValueError
        if any(type(n) is not int or not 1 <= n <= 20 for n in state.get("limits", {}).values()):
            raise ValueError
        if "spentAt" in state and not _stamp(state["spentAt"]):
            raise ValueError
        return state
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise EditorError("farm_progress", "本账号的周回复核记录无法校验，请检查 farm_progress_cn.json。") from exc


def record(root, tag, *, spent=False, caps=(), week_id=None, remaining=None):
    """Do not update the capture or the BOX digest during a live batch."""
    home, info = current(root)
    if not info or tag != info["tag"]:
        raise ValueError("复核期间已切换 BOX 账号")
    path = _path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    with inventory_lock(path.parent):
        state = _load(home)
        now = datetime.now(timezone.utc).isoformat()
        if spent:
            # Invalidate unfinished counters before any uncertain sortie. A new
            # successful read, including after a restart, supersedes this marker.
            state["spentAt"] = now
        if remaining is not None:
            old = state.get("weekly") or {}
            if old.get("weekId") == week_id:
                # Persist only actual OCR observations. A partially scanned
                # page must not relabel untouched JSON counters as screen data.
                done = {k: 0 for k, value in old["remaining"].items() if type(value) is int and value == 0}
                remaining = {**remaining, **done}
            state["weekly"] = dict(weekId=week_id, capturedAt=now, remaining=remaining)
        if caps:
            observed = box_scan.load(home)["servants"]
            for sid in caps:
                key = str(sid)
                state["caps"][key] = now
                limit = observed.get(key, {}).get("bond_limit")
                if limit:
                    state.setdefault("limits", {})[key] = limit
        box_scan.save_report(path, json.dumps(state, allow_nan=False).encode())


def live_caps(root):
    """Keep verified MAX across launches until a later login proves new bond capacity."""
    from .stat_import import read_details
    home, info = current(root)
    if not info:
        return set()
    state = _load(home)
    caps = state["caps"]
    if not caps:
        return set()
    captured = _stamp((read_details(home) or {}).get("capturedAt"))
    rows = box_scan.load(home)["servants"]
    blocked = set()
    for key, at in caps.items():
        row = rows.get(key, {})
        level, limit = row.get("bond_level"), row.get("bond_limit")
        reached = state.get("limits", {}).get(key, 0)
        sources = row.get("_observed", {})
        if (captured and _stamp(at) < captured <= datetime.now(timezone.utc)
                and level is not None and limit is not None and reached <= level < limit
                and all((sources.get(k) or [None])[0] == "login" for k in ("bond_level", "bond_limit"))):
            continue
        blocked.add(int(key))
    return blocked


def resolve(home, week, *, manual=None, for_battle=False):
    """Resolve each mission separately. Never manufacture zeros for absent counters."""
    from .stat_import import read_details
    manual = {} if manual is None else manual
    limits = {str(g["id"]): g["count"] for g in week["missions"]}
    if not isinstance(manual, dict) or manual.keys() - limits.keys():
        raise ValueError("进度不属于本周，请重新读取周常")
    state = _load(home) if home else {}
    full = (read_details(home) or {}).get("weekly") if home else None
    fill = box_scan.load(home).get("weekly") if home else None
    now, spent = datetime.now(timezone.utc), _stamp(state.get("spentAt"))
    sources, remaining, times = {}, {}, {}
    stale = False
    for name, part in (("snapshot", full), ("snapshot", fill), ("live", state.get("weekly"))):
        if not part:
            continue
        stamp = _stamp(part.get("capturedAt")) if isinstance(part, dict) else None
        if (not stamp or stamp > now or part.get("weekId") != week["id"]
                or not week["startedAt"] <= stamp.astimezone(CN).date().isoformat() <= week["endedAt"]
                or not isinstance(part.get("remaining"), dict)):
            stale = True
            continue
        for key, value in part["remaining"].items():
            if key not in limits or type(value) is not int or not 0 <= value <= limits[key]:
                continue
            at = _stamp(part.get("timestamps", {}).get(key)) or stamp
            if value and ((spent and at <= spent) or (for_battle and name == "live") or
                          (for_battle and at.astimezone(CN).date() != now.astimezone(CN).date())):
                stale = True
                continue
            if key in times and (remaining[key] == 0 or at < times[key]):
                continue
            remaining[key], sources[key], times[key] = value, name, at
    remaining.update(manual)
    ids = sorted(k for k in sources if k not in manual and sources[k] == "snapshot")
    live = sorted(k for k in sources if k not in manual and sources[k] == "live")
    missing = sorted(limits.keys() - remaining.keys())
    source = ("partial" if remaining and missing else "live" if live else "snapshot" if ids
              else "manual" if manual else "stale" if stale else "none")
    progress = dict(source=source, ids=ids, liveIds=live, manualIds=sorted(manual), missingIds=missing)
    if ids:
        progress["capturedAt"] = max(times[k] for k in ids).isoformat()
    return remaining, progress


def cleared_quests(home):
    from .stat_import import read_details
    clears = (read_details(home) or {}).get("clears") or {}
    return {int(k) for k, v in clears.items() if k.isascii() and k.isdecimal() and len(k) <= 10
            and type(v) is int and v > 0}


def account_plan(root, options, *, region="cn"):
    if region != "cn" or not isinstance(options, dict):
        return plan_week(options, region=region)
    raw = options.get("date")
    day = date.fromisoformat(raw) if isinstance(raw, str) else None
    _, week = weekly_entry("CN", day)
    if not week or ("remaining" in options and not isinstance(options["remaining"], dict)):
        return plan_week(options, region=region)
    home, info = current(root) if root else (None, None)
    remaining, progress = resolve(home if info else None, week, manual=options.get("remaining"))
    cleared = cleared_quests(home) if info else set()
    result = plan_week({**options, "remaining": remaining}, region=region, cleared=cleared)
    if info and home != current(root)[0]:
        raise EditorError("box_changed", "规划期间已切换 BOX 账号，请重新计算。", 409)
    return dict(result, progress=progress)
