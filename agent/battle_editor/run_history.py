"""Bounded per-installation journal. Never store a launch token, argv or screenshot."""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import re
import sqlite3

from .instance_lock import acquire, device_key
from .storage import digest, project_identity

KEEP = 128
_FIELDS = ("stepIndex", "stepName", "stepsCompleted", "stepPaused",
           "boxOCRWritten", "boxGaps",
           "stormPodsBought", "manaPrismsSpent", "stormPodsRemaining", "stormShopRemaining", "stormPending",
           "questId", "apReserved", "stormPodsReserved", "weekId", "remaining", "snapshotIds", "ocrIds", "rotatedOut",
           "bondSlots", "bondColumns",
           "battle", "completed", "settledTurns", "planIndex", "wave", "sampledAt",
           "raidQP", "raidQPGain", "raidQPEvidence",
           "stopReason", "refillStopNode", "drops", "spent", "meanSeconds", "stage", "resets", "observedAt", "_frames")


def _path(root):
    path = Path(root).resolve() / "config/MCP/history.sqlite3"
    if path.resolve() != path or any(Path(str(path) + suffix).is_symlink()
                                     for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("历史记录需要工程内独立目录")
    return path


@contextmanager
def _db(root, *, create=False, timeout=2):
    path = _path(root)
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    elif not path.is_file():
        raise ValueError("本工程暂无历史记录")
    try:
        with closing(sqlite3.connect(path, timeout=timeout)) as db, db:
            db.row_factory = sqlite3.Row
            if create:
                db.execute("""CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, binding TEXT NOT NULL, previous TEXT UNIQUE,
                    info TEXT NOT NULL, progress TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'unconfirmed', ended REAL)""")
                db.execute("""CREATE TABLE IF NOT EXISTS tickets (
                    id TEXT PRIMARY KEY, info TEXT NOT NULL, run TEXT)""")
            yield db
    except sqlite3.Error as exc:
        raise ValueError("任务历史不可用，请检查本地配置目录与磁盘") from exc


def _encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _binding(runner):
    key = device_key(runner.device, runner.window) if runner.configured else "unbound"
    return digest(_encode([project_identity(runner.root), runner.layer, key]).encode())


def _latest(db, run_id):
    row = db.execute("SELECT id FROM runs ORDER BY rowid DESC LIMIT 1").fetchone()
    if not row or row["id"] != run_id:
        raise ValueError("只能恢复本工程最新一次原生任务，请先核对历史")


def begin(runner, plan, info):
    # Called under both OS leases. The unique predecessor prevents consuming two
    # independent previews (even from two servers) for the same interrupted run.
    public = {k: info[k] for k in ("runId", "kind", "project", "hash", "requested", "startedAt")}
    public.update(layer=runner.layer, fusion=plan.fusion, recoveryFrom=plan.recovery_from,
                  options=plan.battle_options, dropGoals=plan.policy.get("drops", {}))
    if plan.policy.get("stormPodExchange"):
        public["stormPodExchange"] = plan.policy["stormPodExchange"]
    previous = plan.recovery_from
    if batch := getattr(plan, "mcp_batch", None):
        # The private cursor has only decimal counts, a predecessor and scope digests.
        public["_batch"] = batch
        previous = batch.get("afterRunId")
    with _db(runner.root, create=True) as db:
        db.execute("BEGIN IMMEDIATE")
        if previous:
            _latest(db, previous)
        db.execute("INSERT INTO runs(id,binding,previous,info) VALUES(?,?,?,?)",
                   (info["runId"], _binding(runner), previous, _encode(public)))
        if getattr(plan, "request_id", None):
            db.execute("UPDATE launch_receipts SET info=? WHERE request=?",
                       (_encode({"runId": info["runId"], "status": "unconfirmed"}), plan.request_id))
        db.execute("DELETE FROM runs WHERE rowid NOT IN (SELECT rowid FROM runs ORDER BY rowid DESC LIMIT ?)",
                   (KEEP,))


def _progress(progress):
    data = {k: progress[k] for k in _FIELDS if k in progress}
    data["state"] = {"scene": (progress.get("state") or {}).get("scene")}
    result = progress.get("battleResult")
    # Exception messages can contain arbitrary paths and user data.
    if result is not None:
        data["battleResult"] = result if re.fullmatch(r"[a-z0-9_:]{1,96}", str(result)) else "error"
    return _encode(data)


def checkpoint(root, run_id, progress):
    """Called by the actual agent, so closing the stdio parent cannot erase the last sample."""
    with _db(root, timeout=.08) as db:
        db.execute("BEGIN IMMEDIATE")
        _write_progress(db, run_id, progress)


def _write_progress(db, run_id, progress):
    """An older parent-process sample cannot erase an agent's settled win on disconnect."""
    row = db.execute("SELECT progress FROM runs WHERE id=? AND ended IS NULL", (run_id,)).fetchone()
    if row is None:
        return
    saved = json.loads(row[0])
    if "stepIndex" in progress:
        if (saved.get("stepIndex") or 0) > progress["stepIndex"]:
            return
    elif (saved.get("completed") or 0) > (progress.get("completed") or 0):
        return
    if ("stepIndex" not in progress and saved.get("stopReason") and not progress.get("stopReason")
            and saved.get("completed") == progress.get("completed")):
        return
    db.execute("UPDATE runs SET progress=? WHERE id=? AND ended IS NULL", (_progress(progress), run_id))


def finish(root, info):
    with _db(root) as db:
        db.execute("BEGIN IMMEDIATE")
        if "progress" in info:
            _write_progress(db, info["runId"], info["progress"])
        db.execute("UPDATE runs SET status=?, ended=? WHERE id=?",
                   (info["status"], info["endedAt"], info["runId"]))


def ticket(root, item):
    # Raw IPC failures and exception messages are deliberately session-only.
    public = {k: item[k] for k in ("instance", "ticketId", "kind", "submittedAt", "status", "runId")}
    if item.get("request_id"):
        public["request_id"] = item["request_id"]
    with _db(root, create=True) as db:
        db.execute("""INSERT INTO tickets(id,info,run) VALUES(?,?,?)
                      ON CONFLICT(id) DO UPDATE SET info=excluded.info, run=excluded.run""",
                   (item["ticketId"], _encode(public), item["runId"]))
        db.execute("DELETE FROM tickets WHERE rowid NOT IN (SELECT rowid FROM tickets ORDER BY rowid DESC LIMIT ?)",
                   (KEEP,))


def _last_attack_victory(progress, frames):
    """Older turn-limit runs returned victory directly after the last hand."""
    hand = frames.get("command_selection") or {}
    turns = progress.get("settledTurns")
    return (frames.get("other") is None
            and hand.get("battle") == progress.get("battle")
            and (hand.get("state") or {}).get("scene") == "command_selection"
            and hand.get("observedAt") is not None and hand["observedAt"] == progress.get("observedAt")
            and type(turns) is int and turns > 0 and type(hand.get("settledTurns")) is int
            and hand["settledTurns"] + 1 == turns
            and re.fullmatch(r"raid_qp_\d{8}T\d{6}_\d{6}Z_task[1-9]\d*",
                             str(progress.get("raidQPEvidence"))) is not None)


def count_raid_victory(progress, requested):
    """结算保护可在外层递增前停止。只认同一场已确认胜利，保留原中断状态。"""
    if progress.get("stopReason") not in ("raid_qp_unconfirmed", "raid_qp_limit", "raid_qp_click_unconfirmed"):
        return
    if progress.get("battleResult") != "victory":
        return
    battle, done = progress.get("battle"), progress.get("completed")
    if not (type(battle) is int and type(done) is int and type(requested) is int
            and 1 <= battle <= requested and done == battle - 1):
        return
    scene = (progress.get("state") or {}).get("scene")
    frames = progress.get("_frames") or {}
    frame = frames.get("other")
    if scene == "victory":
        if frame is not None and (frame.get("battle") != battle or (frame.get("state") or {}).get("scene") != "victory"):
            return
    elif scene != "command_selection" or not _last_attack_victory(progress, frames):
        return
    progress["completed"] = battle


def _decode(row, *, include_batch=False):
    info = json.loads(row["info"])
    if not include_batch and info.pop("_batch", None):
        info["hasBatch"] = True
    progress = json.loads(row["progress"])
    if info.get("kind") == "battle":
        count_raid_victory(progress, info.get("requested"))
    return {**info, "status": row["status"], "endedAt": row["ended"], "progress": progress}


def read(runner, run_id, *, latest=False, include_batch=False):
    with _db(runner.root) as db:
        row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise ValueError("本工程没有该任务")
        if latest:
            _latest(db, run_id)
            if not runner.configured or row["binding"] != _binding(runner):
                raise ValueError("工程、区服或设备不匹配")
        return _decode(row, include_batch=include_batch)


def history(runner, args):
    limit = args.get("limit", 20)
    if not 1 <= limit <= 100:
        raise ValueError("历史查询条数须为 1～100")
    if "runId" in args:
        data = read(runner, args["runId"])
        data["progress"].pop("_frames", None)
        return data
    runs, tickets = [], []
    if _path(runner.root).is_file():
        with _db(runner.root) as db:
            for row in db.execute("SELECT * FROM runs ORDER BY rowid DESC LIMIT ?", (limit,)):
                data = _decode(row)
                progress = data.pop("progress")
                fields = ("stepIndex", "stepName", "stepsCompleted", "stormPodsBought", "manaPrismsSpent",
                          "stormPodsRemaining", "stormShopRemaining", "stormPending")
                runs.append({**data, **{k: progress.get(k) for k in ("completed", "stopReason", "sampledAt")},
                             **{k: progress[k] for k in fields if k in progress}})
            for row in db.execute("""SELECT t.info, r.status, r.ended FROM tickets t
                                    LEFT JOIN runs r ON t.run=r.id ORDER BY t.rowid DESC LIMIT ?""", (limit,)):
                item = json.loads(row["info"])
                if row["ended"] is not None:
                    item["status"] = row["status"]
                elif item["status"] not in ("cancelled", "expired", "rejected", "stopped", "failed", "completed"):
                    item.update(lastKnown=item["status"], status="unconfirmed")
                tickets.append(item)
    return {"runs": runs, "tickets": tickets, "retention": KEEP}


def recovery_request(runner, args):
    """Restart at a player-confirmed quest entry only. Never resume an in-flight click."""
    if not runner.configured:
        raise ValueError("恢复需要原工程、区服和设备")
    with acquire(runner.root, runner.device, runner.window):
        old = read(runner, args["runId"], latest=True)
    progress = old["progress"]
    if old.get("stormPodExchange"):
        raise ValueError("自动清罐不能续跑，请核对商店和库存后重新授权本次兑换上限")
    if (old["kind"] != "battle" or old["status"] not in ("stopped", "failed", "unconfirmed")
            or progress.get("stopReason") == "drop_goal"
            or str(progress.get("stopReason", "")).startswith("raid_qp_")):
        raise ValueError("只能为中断的同关周回预览剩余场次")
    done = args["confirmedCompleted"]
    if not (progress.get("completed", 0) <= done < old["requested"]):
        raise ValueError("确认场次低于已完成记录或已无剩余场次")
    goals, counts = old["dropGoals"], args.get("confirmedDrops", {})
    if set(goals) != set(counts) or any(type(n) is not int or not
            progress.get("drops", {}).get(k, 0) <= n < goals[k] for k, n in counts.items()):
        raise ValueError("需要逐项核实累计掉落，不能低于记录或继续已达标的任务")
    limits = {"refills": {}, "flameLimits": {}, "seals": 0, "disableRecovery": True,
              "drops": {k: n - counts[k] for k, n in goals.items()}}
    return {"kind": "battle", "name": old["project"], "hash": old["hash"], "fusion": old["fusion"],
            "options": {**old["options"], "count": old["requested"] - done, "limits": limits}}
