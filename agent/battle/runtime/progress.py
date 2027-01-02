"""Local runner telemetry. Keep optional diagnostic images outside the progress channel."""
from dataclasses import asdict
import json
import os
from pathlib import Path
import time
import zipfile

from ..core.enums import Scene

if __package__ and __package__.endswith(".battle.runtime"):
    from ...core.paths import instance_root
else:
    from core.paths import instance_root


FRAME_KEYS = ("battle", "settledTurns", "planIndex", "wave", "roster", "state", "identity",
              "observedAt", "hud", "icons", "samplingErrors", "samplingMs")
BATTLE_SCENES = (Scene.MAIN_BATTLE.value, Scene.COMMAND_SELECTION.value)
_EVIDENCE_DIR = instance_root() / "debug/battle-observations"


def _record_sample(image, sample):
    """Keep twelve local diagnostics per scene. Never request a later screenshot."""
    folder = os.environ.get("MAAFGO_PROGRESS_DIR")
    if (not folder or not (Path(folder) / "run.id").is_file()
            or os.environ.get("MAAFGO_SAVE_BATTLE_SAMPLES") == "0"):
        return
    import cv2
    import numpy as np
    if hasattr(image, "to_numpy"):
        image = image.to_numpy()
    if (not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3)
            or image.dtype != np.uint8 or _EVIDENCE_DIR.resolve() != _EVIDENCE_DIR):
        return
    state = sample["state"]
    scene = state["scene"]
    if scene not in BATTLE_SCENES:
        return
    _EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    stem = "hand" if scene == Scene.COMMAND_SELECTION else "main"
    slots = [_EVIDENCE_DIR / f"{stem}-{n:02}.zip" for n in range(12)]
    target = min(slots, key=lambda p: p.stat().st_mtime_ns if p.is_file() else -1)
    temp = target.with_suffix(f".{os.getpid()}.tmp")
    rows = [{k: card.get(k) for k in ("ui_slot", "owner_slot", "owner_reason", "owner_servant_id",
                                     "owner_template", "color", "can_attack", "crit_percent")}
            for card in state.get("cards", ())]
    report = dict(observedAt=sample["observedAt"], scene=scene, cards=rows,
                  hud=sample.get("hud"), samplingErrors=sample["samplingErrors"])
    def png(tile):
        ok, encoded = cv2.imencode(".png", tile, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        if not ok:
            raise ValueError("battle sample encoding failed")
        return encoded.tobytes()
    stream = temp.open("xb")
    try:
        with stream:
            with zipfile.ZipFile(stream, "w") as archive:
                archive.writestr("frame.png", png(image))
                archive.writestr("sample.json", json.dumps(report, ensure_ascii=False, allow_nan=False))
                for card in rows:
                    slot = card["ui_slot"]
                    if type(slot) is int and 1 <= slot <= 5:
                        x = (slot-1)*256
                        archive.writestr(f"card-{slot}.png", png(image[290:470, x:x+256]))
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def publish(**changes):
    folder = os.environ.get("MAAFGO_PROGRESS_DIR")
    if not folder:
        return
    path = Path(folder) / "progress.json"
    try:
        previous = json.loads(path.read_text("utf-8")) if path.exists() else {}
        temp = path.with_suffix(".tmp")
        now = time.time()
        if "state" in changes:
            if changes["state"] is None:
                changes.update(observedAt=None, identity=None, hud=None, icons=None, roster=None,
                               samplingErrors=[], samplingMs=None, _frames={}, battleResult=None)
            else:
                changes.setdefault("observedAt", now)
                scene = changes["state"]["scene"]
                frames = previous.get("_frames", {})
                slot = scene if scene in BATTLE_SCENES else "other"
                frames[slot] = {key: changes.get(key) for key in FRAME_KEYS}
                frames[slot]["battle"] = changes.get("battle", previous.get("battle"))
                changes["_frames"] = frames
        if "_cardDetails" in changes:
            # Tactical selectors may have read additional codes from this same
            # frame. Keep telemetry-only critical readings and the original time.
            extra = changes.pop("_cardDetails")
            current = previous.get("state") or {}
            if current.get("scene") != Scene.COMMAND_SELECTION:
                return
            for card in current["cards"]:
                item = extra.get(card["ui_slot"])
                if item is not None:
                    card["codes"] = item.codes
                    if item.crit_percent is not None:
                        card["crit_percent"] = item.crit_percent
            previous["_frames"][Scene.COMMAND_SELECTION]["state"] = current
        if "npPercent" in changes:
            changes["evidenceAt"] = now if any(changes.get(k) for k in ("npPercent", "readiness", "statuses")) else None
        data = {**previous, **changes, "sampledAt": now}
        if changes.get("stopReason"):
            from battle_editor.run_history import count_raid_victory
            count_raid_victory(data, data.get("requested"))
        temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), "utf-8")
        temp.replace(path)
        marker = path.parent / "run.id"
        if marker.is_file():
            from battle_editor.run_history import checkpoint
            checkpoint(instance_root(), marker.read_text("ascii"), data)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ImportError):
        # Telemetry must not interrupt an in-flight action.
        return


def begin_battle():
    publish(state=None, wave=None, npPercent={}, readiness={}, statuses={}, waitingTurns=0,
            settledTurns=0, planIndex=None)


def update_cards(state):
    publish(_cardDetails={card.ui_slot: card for card in state.cards})


def _visible_state(state):
    result = asdict(state)
    # A fixed plan can force 'available' for execution without looking at
    # cooldowns. Only publish values with actual visual evidence.
    for skills in [result["master_skills"], *(s["skills"] for s in result["servants"])]:
        for skill in skills:
            source = skill["confidence"]["source"]
            if source.startswith(("plan:", "policy:", "command:")) or source == "template:no_cd":
                skill.update(available=None, confidence={"source": source, "value": 0.0})
    return result


def sample_frame(ctx, image, state, identity_reader, observed_at, *, hud_cache=None):
    """Read a single frame without touching the controller or the decision state."""
    start = time.monotonic()
    errors = []
    visible = _visible_state(state)
    identity = hud = icons = None
    try:
        identity = identity_reader(state)
    except Exception as exc:
        errors.append("identity:" + type(exc).__name__)
    if state.scene in BATTLE_SCENES and image is not None and not ctx.tasker.stopping:
        try:
            if hasattr(image, "to_numpy"):
                image = image.to_numpy()
            from ..perception.battle_hud import read_hud
            hud = read_hud(ctx, image, state, cache=hud_cache)
        except Exception as exc:
            if hud_cache is not None:
                hud_cache.clear()
            errors.append("hud:" + type(exc).__name__)
        try:
            from ..perception.battle_icons import read_icons
            icons = read_icons(ctx, image, state, enemies=(hud or {}).get("enemies"))
            if state.scene is Scene.MAIN_BATTLE and hud and icons:
                from ..perception.battle_hud import apply_skill_seals
                apply_skill_seals(hud, icons)
        except Exception as exc:
            errors.append("icons:" + type(exc).__name__)
        if state.scene is Scene.COMMAND_SELECTION:
            try:
                from ..perception.perception import _detect_crit_percent
                for card in visible["cards"]:
                    if card["can_attack"] and card["crit_percent"] is None:
                        card["crit_percent"] = _detect_crit_percent(ctx, image, card["ui_slot"])
            except Exception as exc:
                errors.append("critical:" + type(exc).__name__)
    elif state.scene in BATTLE_SCENES:
        errors.append("frame:unavailable")
    return dict(state=visible, identity=identity, hud=hud, icons=icons, observedAt=observed_at,
                samplingErrors=errors, samplingMs=round(1000*(time.monotonic()-start)))


def observe(runtime, state, settled, *, allow_pause=True):
    if not os.environ.get("MAAFGO_PROGRESS_DIR"):
        return False
    observed_at = getattr(runtime, "_observation_time", None) or time.time()
    tactical = getattr(runtime, "_tactical", None)
    image = getattr(runtime, "_observation_image", None)
    frame = sample_frame(runtime.ctx, image, state, runtime.identity_snapshot, observed_at,
                         hud_cache=getattr(runtime, "_hud_ocr", None))
    if state.scene in BATTLE_SCENES:
        try:
            _record_sample(image, frame)
        except Exception as exc:
            frame["samplingErrors"].append("evidence:" + type(exc).__name__)
    publish(settledTurns=settled, planIndex=runtime._turn_index,
            wave=tactical.cursor.wave or None if tactical else None,
            roster=runtime.roster_servant_ids, **frame)
    return allow_pause and wait_if_paused(runtime.ctx.tasker)


def battle_state(status, args):
    """Select one sample. Never join a previous turn's gauges to a newer hand."""
    selector = args.get("scene", "latest")
    limit = args.get("maxAgeSeconds", 10)
    if selector not in ("latest", *BATTLE_SCENES) or not 0 <= limit <= 86400:
        raise ValueError("无效的战斗场景或新鲜度秒数")
    if "runId" in args and args["runId"] != status.get("runId"):
        raise ValueError("任务编号不匹配，请先查询 status")
    progress = status.get("progress", {})
    scene = (progress.get("state") or {}).get("scene")
    current = scene if scene in BATTLE_SCENES else "other"
    slot = current if selector == "latest" else selector
    frame = progress.get("_frames", {}).get(slot, {})
    when = frame.get("observedAt")
    age = max(0, time.time() - when) if when is not None else None
    latest = age is not None and slot == current and when == progress.get("observedAt")
    ended = status["status"] != "running" or progress.get("battleResult") is not None
    stale = ended or not latest or age is None or age > limit
    return {"runId": status.get("runId"), "status": status["status"], "battleResult": progress.get("battleResult"),
            "available": age is not None, "latest": latest, "stale": stale,
            "ageSeconds": round(age, 2) if age is not None else None, "maxAgeSeconds": limit,
            "sample": {key: frame.get(key) for key in FRAME_KEYS} if age is not None else None}


def wait_if_paused(tasker):
    folder = os.environ.get("MAAFGO_PROGRESS_DIR")
    if not folder:
        return False
    paused = Path(folder) / "pause"
    if paused.is_file():
        publish(paused=True)
        while paused.is_file() and not tasker.stopping:
            time.sleep(.2)
        publish(paused=False)
        return True
    return False
