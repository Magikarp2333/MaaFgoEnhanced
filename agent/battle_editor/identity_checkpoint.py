"""Reconcile an interrupted battle with a fresh read-only HUD. No action cursor."""
import math
import re
import time

from battle.data.servant_identity import canonical_servant_id
from .run_history import _binding


MAX_CHECKPOINT_AGE = 900
MAX_FRAME_AGE = 30
_MALFORMED = (KeyError, ValueError, TypeError, AttributeError, IndexError, OverflowError)
_ID = re.compile(r"[0-9a-f]{32}")


class _Mismatch(ValueError):
    pass


def _require(condition, reason="invalid_evidence"):
    if not condition:
        raise _Mismatch(reason)


def _timestamp(value):
    _require(type(value) in (float, int) and math.isfinite(value) and value > 0)
    return value


def _integer(value, low=1, high=10**12):
    _require(type(value) is int and low <= value <= high, "hud_incomplete")
    return value


def _slots(rows, limit):
    slots = {_integer(r["slot"], 1, limit): r for r in rows}
    _require(slots and len(slots) == len(rows), "hud_incomplete")
    return slots


def _hud(hud):
    """Keep only values that must match. Never restore gauge or skill data."""
    _require(hud["available"] is True, "hud_unavailable")
    wave, total, turn = (_integer(hud[k]) for k in ("wave", "totalWaves", "turn"))
    _require(wave <= total)
    allies = _slots(hud["servants"], 3)
    _require(len(allies) == 3, "frontline_incomplete")
    enemies = _slots(hud["enemies"], 9)
    return {
        "counters": [wave, total, turn],
        "allies": [[_integer(allies[i]["hp"]), _integer(allies[i]["npPercent"], 0, 300)]
                   for i in (1, 2, 3)],
        "enemies": [[i, row["layout"], _integer(row["hp"]), row.get("secondaryRemaining")]
                    for i, row in sorted(enemies.items())],
    }


def _front(identity):
    _require(identity["conflict"] is None and identity["pendingReplacement"] is None, "identity_unsettled")
    battle = identity["battleId"]
    _require(_ID.fullmatch(battle))
    rows = identity["members"]
    _require(len(rows) == 6)
    members = []
    for slot, row in enumerate(rows[:3], 1):
        _require(row["status"] == "active" and row["currentSlot"] == slot, "frontline_incomplete")
        key, initial, sid, role = (row[k] for k in ("memberId", "initialSlot", "servantId", "isSupport"))
        _require(re.fullmatch("[1-9][0-9]{0,11}", sid) and (role is None or type(role) is bool))
        if initial is None:
            _require(_ID.fullmatch(key))
        else:
            _require(type(initial) is int and 0 <= initial <= 5 and key == f"{battle}:{initial}")
        members.append(dict(memberId=key, initialSlot=initial, servantId=sid, isSupport=role))
    _require(len({m["memberId"] for m in members}) == 3)
    support = [i for i, m in enumerate(members, 1) if m["isSupport"]]
    _require(len(support) <= 1 and identity["supportSlot"] == next(iter(support), None))
    for sid in {m["servantId"] for m in members}:
        copies = [m for m in members if m["servantId"] == sid]
        if len(copies) > 1:
            _require(len(copies) == 2 and {m["isSupport"] for m in copies} == {True, False},
                     "duplicate_unresolved")
        # A same-name reserve could have replaced the active copy while the
        # runner was absent. A missing badge cannot prove this didn't happen.
        if any(r["status"] == "reserve" and r["servantId"] == sid for r in rows[3:]):
            _require(copies[0]["isSupport"] is True, "reserve_ambiguous")
    return members


def identity_checkpoint(runner, status):
    """Extract only the latest uninterrupted observation from the native journal."""
    try:
        if (not runner.configured or status["kind"] != "battle"
                or status["status"] not in ("running", "stopping", "stopped", "failed", "unconfirmed")
                or status.get("layer", runner.layer) != runner.layer):
            return None
        run = status["runId"]
        _require(isinstance(run, str) and 0 < len(run) <= 128)
        progress = status["progress"]
        scene = progress["state"]["scene"]
        if scene not in ("main_battle", "command_selection") or progress.get("battleResult") not in (None, "stopped"):
            return None
        # Never fall back to a stale main frame after a later swap, conflict,
        # settlement, or reset. A stopped task may still be on the battle HUD.
        frame = progress["_frames"][scene]
        when = _timestamp(frame["observedAt"])
        _require(when == progress["observedAt"] and frame["state"]["scene"] == scene)
        _require(progress.get("battle") == frame.get("battle"))
        _require(frame["state"]["scene_confidence"]["value"] >= .90)
        _require(not any(x.startswith(("identity:", "card_fusion:")) for x in frame["state"]["unknown_fields"]))
        members = _front(frame["identity"])
        _require([canonical_servant_id(sid) for sid in frame["roster"][:3]] == [m["servantId"] for m in members])
        return {"version": 1, "binding": _binding(runner), "runId": run, "observedAt": when,
                "battleId": frame["identity"]["battleId"], "members": members,
                "supportSlot": frame["identity"]["supportSlot"], "hud": _hud(frame["hud"])}
    except _MALFORMED:
        return None


def _verify(runner, checkpoint, run_id, sample, now):
    _require(checkpoint is not None, "checkpoint_unavailable")
    _require(checkpoint["version"] == 1 and runner.configured and checkpoint["binding"] == _binding(runner),
             "binding_mismatch")
    _require(run_id and run_id == checkpoint["runId"], "run_mismatch")
    before, after = _timestamp(checkpoint["observedAt"]), _timestamp(sample["observedAt"])
    _require(0 <= now - before <= MAX_CHECKPOINT_AGE, "checkpoint_expired")
    _require(before < after and 0 <= now - after <= MAX_FRAME_AGE, "fresh_frame_required")
    state = sample["state"]
    _require(state["scene"] == "main_battle" and state["scene_confidence"]["value"] >= .90,
             "main_battle_required")
    identity = sample["identity"]
    _require(identity["battleId"] != checkpoint["battleId"], "fresh_frame_required")
    front = _front(identity)
    portraits = _slots(state["servants"], 3)
    _require(len(portraits) == 3, "frontline_incomplete")
    old = checkpoint["members"]
    _require(len(old) == 3 and _ID.fullmatch(checkpoint["battleId"]))
    _require(len({m["memberId"] for m in old}) == 3)
    for slot, (member, previous) in enumerate(zip(front, old), 1):
        portrait = portraits[slot]
        confidence = portrait["confidence"]
        _require(confidence["source"] == "status_catalog" and .90 <= confidence["value"] <= 1
                 and member["initialSlot"] is None, "independent_portraits_required")
        _require(canonical_servant_id(portrait["servant_id"]) == member["servantId"] == previous["servantId"],
                 "frontline_changed")
        if previous["isSupport"] is not None and member["isSupport"] is not None:
            _require(previous["isSupport"] is member["isSupport"], "support_changed")
    support = checkpoint["supportSlot"]
    if support is not None:
        _require(identity["supportBadgeSlots"] == [support] and identity["supportSlot"] == support,
                 "support_badge_required")
    current = _hud(sample["hud"])
    for field in ("counters", "enemies", "allies"):
        _require(checkpoint["hud"][field] == current[field], f"{field}_changed")


def revalidate_identity(runner, checkpoint, run_id, sample, *, now=None):
    """Offline comparison. A mismatch leaves every fresh identity untouched."""
    recovery = {"restored": False, "actionsResumed": False, "runId": run_id}
    try:
        _verify(runner, checkpoint, run_id, sample, time.time() if now is None else now)
    except _MALFORMED as exc:
        recovery["reason"] = str(exc) if isinstance(exc, _Mismatch) else "invalid_evidence"
        return {"sample": sample, "recovery": recovery}

    # Preserve only validated links to the old front. No reserves, old cooldowns,
    # stored roles, plan index, selection state or pending operations are imported.
    identity = sample["identity"]
    rows = list(identity["members"])
    for i, old in enumerate(checkpoint["members"]):
        rows[i] = dict(rows[i], memberId=old["memberId"], initialSlot=old["initialSlot"],
                       identitySource="checkpoint_verified")
    identity = dict(identity, battleId=checkpoint["battleId"], members=rows)
    recovery.update(restored=True, reason="frontline_verified", verifiedSlots=[1, 2, 3])
    return {"sample": dict(sample, identity=identity), "recovery": recovery}
