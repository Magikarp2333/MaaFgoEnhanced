"""CN scan plans and resumable progress. Only predefined steps can be scheduled."""
from __future__ import annotations

from .stages import FIRST_PASS, plan_steps


TRACK = {"levels": ("lv", "limitCount"), "np_list": ("tdLv",), "atkFou": ("atkFou",),
         "hpFou": ("hpFou",), "skills": ("skillLvs",), "append": ("appendLvs",),
         "equips": ("lv", "limitBreak"), "details": ("tdLv", "atkFou", "hpFou", "lv")}


def missing_ids(base, scan, stage):
    """Only fill missing fields on unambiguous entries in the current roster."""
    kind = "equips" if stage == "equips" else "servants"
    return {str(r["id"]) for r in base[kind] if r.get("copies", 1) == 1
            and any(f not in scan.get(str(r["id"]), {}) for f in TRACK[stage])}


def resume(mode, old):
    """Restore the previous scope. A partial non-import scan becomes a repair pass."""
    if mode == "import_resume":
        if old is None:
            raise ValueError("没有可继续的导入，请先选择数据导入范围")
        if old.get("status") not in ("running", "interrupted"):
            raise ValueError("上一次导入已结束。补充缺项请直接选择相应范围")
        steps = plan_steps(old["mode"])
        if not set(old["done"]).issubset(steps):
            raise ValueError("导入进度与范围不符，请重新导入")
        return old["mode"], old
    elif mode == "resume":
        if old is None:
            raise ValueError("尚无中断的扫描，请先选择一键扫描")
        if old.get("status") not in ("running", "interrupted", "partial"):
            raise ValueError("上次扫描已完成")
        state = dict(old, issues=old["issues"].copy(), done=old["done"].copy())
        mode = old["mode"]
        for retired in ("rank", "interlude"):
            state["issues"].pop(retired, None)
            if retired in state["done"]:
                state["done"].remove(retired)
        if old["status"] == "partial":
            mode = "repair"
            state.update(mode="repair", done=[], issues={})
        return mode, state
    raise ValueError("扫描范围无效")


def scan_queue(mode, importing, order=FIRST_PASS):
    if importing:
        return list(plan_steps(mode))
    queue = list(order)
    if mode == "full":
        queue += ["retry:skills", "retry:append", "retry:equips"]
    return queue + ["details"]


def step_fields(step, mode, importing):
    stage = step.split(":")[-1]
    retry = mode == "repair" or ":" in step or stage == "details"
    only = TRACK[stage] if importing and stage in ("skills", "append") else None
    return stage, retry, only


def gap_stages(queue, importing):
    return tuple(key for key in TRACK if key != "details" and (not importing or key in queue))
