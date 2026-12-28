"""Shared CN import scopes, MXU task handoff and per-account progress."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path
import time
from typing import TYPE_CHECKING
from uuid import uuid4

from .storage import EditorError, within

if TYPE_CHECKING:
    from .stat_import import Snapshot

TASK = "数据导入"
OPTION = "国服数据导入范围"

if __package__ and __package__.endswith(".battle_editor"):
    from ..modules.box.stages import FIRST_PASS, REPORT, SCOPES, STEPS, plan_steps, stage_for
else:
    from modules.box.stages import FIRST_PASS, REPORT, SCOPES, STEPS, plan_steps, stage_for


def summary(profile):
    profile = Path(profile).resolve()
    path = within(profile / REPORT, profile)
    report = None
    if path.is_file():
        try:
            if path.stat().st_size > 4 * 1024 * 1024:
                raise ValueError
            run = json.loads(path.read_bytes())
            steps = plan_steps(run["mode"])
            report = {"label": SCOPES[run["mode"][7:]][0], "status": run["status"],
                      "updated": run["updated"], "steps": []}
            for step in steps:
                info = run["reports"].get(step, {})
                report["steps"].append({
                    "key": step, "name": STEPS[step], "done": step in run["done"],
                    "active": step == run.get("stage") and run["status"] == "running",
                    "pages": info.get("pages", 0), "written": info.get("written", 0),
                    "review": len(info.get("review", [])), "issue": run["issues"].get(step),
                })
        except (AttributeError, ValueError, KeyError, TypeError, OSError):
            report = {"status": "invalid", "label": "上次导入报告无法读取", "steps": []}
    return {"task": TASK, "scopes": [{"key": k, "label": v[0]} for k, v in SCOPES.items()],
            "last": report}


def share(root, scope):
    from .ai_team.mxu_tasks import TaskCatalog
    stage_for(scope)
    return TaskCatalog(Path(root)).compile([{
        "task": TASK, "servant": None, "level": None,
        "options": [{"key": OPTION, "value": SCOPES[scope][0]}],
    }], None)


@dataclass
class Preview:
    """Keep only a short-lived, allowlisted diff in this editor process."""
    key: str
    home: Path
    revision: str
    expires: float
    changes: dict
    public: dict
    snapshot: Snapshot | None = None
    weekly: dict | None = None

    def commit(self, root, key, revision):
        from .box_accounts import data_root
        from .box_scan import Observations

        def check():
            if (self.key != key or time.monotonic() > self.expires
                    or data_root(root) != self.home or revision(root) != self.revision):
                raise EditorError("box_preview_changed", "预览已失效或账号、库存有变化。请重新粘贴或选择文件。", 409)
        check()
        if self.snapshot is not None:
            return self.snapshot.commit(self.home, check)
        if not self.changes and not self.weekly:
            raise EditorError("box_nothing_missing", "没有可以安全补充的字段。")
        batch = Observations("login")
        batch.rows.update(self.changes)
        return batch.save(self.home, 0, before_write=check, weekly=self.weekly)


def preview_login(root, raw, catalog, revision, *, snapshot=False):
    """Both modes share the same owner, expiry and revision guards. No game calls."""
    from .box_accounts import current, require_capture_owner
    from .capture_inventory import load_capture, project_capture
    from .farm.box import normalize_box
    from .farm.login import project_login
    from .stat_import import build_snapshot, validate_login

    home, account = current(root)
    if not account:
        raise EditorError("box_unbound", "请先在 Maa 的数据导入中核验好友 ID。", 409)
    stamp = revision(root)
    try:
        doc = load_capture(raw)
        summary = project_capture(doc, catalog, detailed_bond=True, allow_missing_bond=True)
        if summary["region"] != "CN" or require_capture_owner(root, doc) != home:
            raise EditorError("box_owner_mismatch", "登录资料与当前账号不符，未导入。", 409)
        validate_login(doc)
        notices, weekly = [], None
        if snapshot:
            result, public = build_snapshot(home, doc, catalog, summary, notices)
            changes = {}
        else:
            result = None
            incoming = normalize_box(project_login(doc, catalog, notices, summary=summary))
            changes, public = _supplement(home, summary, incoming, catalog)
            from .weekly_progress import supplement_week
            weekly, added = supplement_week(home, doc["cache"]["replaced"], summary["captured_at"])
            if weekly:
                public.update(weekly=weekly, count=public["count"] + added)
                notices.append(f"仅补入 {added} 项缺失的周常进度，保留其余已确认读数。")
    except (TypeError, KeyError, ValueError, AttributeError, OverflowError, IndexError, RecursionError):
        raise EditorError("box_login_invalid", "登录资料不完整或字段格式异常。请选择完整的国服登录 JSON。") from None
    if stamp != revision(root):
        raise EditorError("box_changed", "读取期间账号或库存已变化，请重新预览。", 409)
    key = uuid4().hex
    public.update(previewId=key, account=account["label"], capturedAt=summary["captured_at"], notes=notices)
    return Preview(key, home, stamp, time.monotonic()+300, changes, public, result, weekly)


def _supplement(home, summary, incoming, catalog):
    from .box_scan import load, valid
    from .farm.box import load_box

    effective = load_box(home)
    observed = load(home)
    changes, totals, skipped = {}, Counter(), 0
    for kind in ("servants", "equips"):
        single = {r["id"] for r in summary[kind] if r.get("copies") == 1}
        for sid, candidate in incoming[kind].items():
            existing = effective[kind].get(sid)
            if not existing or sid not in single:
                skipped += 1
                continue
            seen = observed[kind].get(str(sid), {})
            # Avoid attaching a lower-level duplicate to a higher-level original.
            if ("lv" not in existing["uncertain"] and "lv" not in candidate["uncertain"]
                    and candidate["lv"] < existing["lv"]):
                skipped += 1
                continue
            fields = {field: candidate[field] for field in existing["uncertain"]
                      if field not in seen and field not in candidate["uncertain"]
                      and valid(kind, field, candidate.get(field))}
            if kind == "servants" and all(existing.get(k) in (None, candidate.get(k))
                                          for k in ("bond_level", "bond_limit")):
                for field in ("bond_level", "bond_limit", "bondValue"):
                    if (field not in seen and existing.get(field) is None
                            and valid(kind, field, candidate.get(field))):
                        fields[field] = candidate[field]
            if fields:
                changes[kind, str(sid)] = fields
                totals.update(fields.keys())
    registered = {r["id"] for r in catalog["mysticCodes"]}
    for identity, lv in incoming["mysticCodes"].items():
        if identity in registered and identity not in effective["mysticCodes"]:
            changes["mysticCodes", str(identity)] = {"lv": lv}
            totals["mysticCodes"] += 1
    return changes, {"mode": "fill", "fields": dict(totals), "count": len(changes), "skipped": skipped}
