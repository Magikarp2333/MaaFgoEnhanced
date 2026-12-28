"""Native launch receipts. Persist only a fingerprint and public identifiers, never a plan token."""
from hashlib import sha256
import json
import re

from . import run_history
from .storage import EditorError

REQUEST = {"type": "string", "pattern": "^[a-zA-Z0-9_-]{1,64}$",
           "description": "本次启动的唯一请求 ID。重试复用相同 ID 和 planId，可用 job_history 回查。"}


def validate(key):
    if not isinstance(key, str) or not re.fullmatch(REQUEST["pattern"], key):
        raise ValueError("request_id 必须是 1～64 个英文字母、数字、短横线或下划线")


def _table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS launch_receipts (
        request TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, info TEXT NOT NULL)""")


def lookup(root, key, fingerprint=None):
    validate(key)
    if not run_history._path(root).is_file():
        return None
    with run_history._db(root) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='launch_receipts'").fetchone():
            return None
        row = db.execute("SELECT * FROM launch_receipts WHERE request=?", (key,)).fetchone()
        if not row:
            return None
        if fingerprint is not None and row["fingerprint"] != fingerprint:
            raise EditorError("request_conflict", "该请求 ID 已用于其他计划或操作，请用 job_history 核对。")
        result = json.loads(row["info"])
        if result.get("ticketId"):
            ticket = db.execute("SELECT info FROM tickets WHERE id=?", (result["ticketId"],)).fetchone()
            if ticket:
                result.update(json.loads(ticket["info"]))
        if result.get("runId"):
            run = db.execute("SELECT status,ended FROM runs WHERE id=?", (result["runId"],)).fetchone()
            if run and run["ended"] is not None:
                result["status"] = run["status"]
        if result["status"] not in ("unconfirmed", "cancelled", "expired", "rejected", "failed", "stopped", "completed"):
            result.update(lastKnown=result["status"], status="unconfirmed")
        return {**result, "receipt": True, "request_id": key}


def fingerprint(alias, action, plan_id):
    if not isinstance(plan_id, str) or not plan_id:
        raise ValueError("需要有效的计划编号")
    return sha256(json.dumps([alias, action, plan_id]).encode()).hexdigest()


def reserve(root, key, stamp, **ids):
    # INSERT before IPC. An ambiguous crash/reply must never cause another dispatch.
    with run_history._db(root, create=True) as db:
        db.execute("BEGIN IMMEDIATE")
        _table(db)
        ok = db.execute("INSERT OR IGNORE INTO launch_receipts VALUES(?,?,?)",
                        (key, stamp, json.dumps(dict(status="unconfirmed", **ids)))).rowcount
        if not ok:
            raise EditorError("request_conflict", "该请求已受理，请用 job_history 核对。")
        db.execute("""DELETE FROM launch_receipts WHERE rowid NOT IN
                    (SELECT rowid FROM launch_receipts ORDER BY rowid DESC LIMIT 1024)""")


def save(root, key, **ids):
    with run_history._db(root) as db:
        db.execute("UPDATE launch_receipts SET info=? WHERE request=?", (json.dumps(ids), key))
