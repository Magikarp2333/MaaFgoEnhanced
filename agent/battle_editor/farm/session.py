"""Session-local, cancellable farm planning. Only a completed result can be saved."""
from __future__ import annotations

from copy import deepcopy
from threading import Event, Lock, Thread
from uuid import uuid4

from ..storage import EditorError
from ..box_accounts import data_root
from .planner import check_saved, plan, settings


class FarmSearch:
    def __init__(self, root, layer, args, *, observed_cost=None):
        self.root = root
        self.profile = data_root(root)
        self.layer = layer
        self.observed_cost = observed_cost
        self.options = settings(layer, args["questId"], args["phase"], args.get("options", {}))
        self.args = deepcopy(args)
        self.lock = Lock()
        self.stop = Event()
        self.state = {"searchId": uuid4().hex, "status": "running", "trials": 0, "passed": 0}
        self.thread = Thread(target=self.run, daemon=True)
        self.stored = None

    def update(self, **changes):
        with self.lock:
            if self.stop.is_set():
                raise EditorError("farm_cancelled", "本次配队搜索已取消")
            self.state.update(changes)

    def run(self):
        try:
            result = plan(self.root, self.layer, self.args["questId"], self.args["phase"],
                          self.args.get("options", {}), notify=self.update, observed_cost=self.observed_cost)
            self.update(status="ready", result=result, trials=result["stats"]["trials"],
                        passed=result["stats"]["passed"])
        except Exception as exc:
            with self.lock:
                if self.stop.is_set():
                    self.state.update(status="cancelled")
                else:
                    self.state.update(status="failed", code=getattr(exc, "code", "farm_failed"),
                                      message=str(exc)[:400], details=getattr(exc, "details", None))

    def status(self, cancel=False):
        with self.lock:
            if data_root(self.root) != self.profile:
                self.stop.set()
                return {"status": "cancelled", "message": "好友 ID 已切换，请重新搜索。"}
            if cancel and self.state["status"] == "running":
                self.stop.set()
                self.state.update(status="cancelling")
            return deepcopy(self.state)

    def prepare(self, backend):
        snapshot = self.status()
        if snapshot["status"] != "ready":
            raise EditorError("farm_pending", "搜索没有可保存的已验证结果")
        if snapshot["result"].get("previewOnly"):
            raise EditorError("farm_preview", snapshot["result"].get("executionBlocker") or "冠位配队仅供试算。")
        data = snapshot["result"]["data"]
        count = self.options["count"]
        check_saved(self.root, self.layer, data, count)
        if self.stored is None:
            name = f"Farm-CN-{self.args['questId']}-{snapshot['searchId'][:12]}.json"
            saved = backend.call("create_project", {"name": name, "data": data})
            self.stored = {"name": saved["name"], "hash": saved["hash"]}
        options = {"count": count, "automatic": True}
        entry = "在目标关卡的助战选择页启动，执行前核对关卡与账号。"
        if stage := data["_maaFarm"].get("grandStage"):
            options["stopOnBondMax"] = True
            entry += f"本批最多消耗 {stage['ap'] * count} AP。满绊即停。"
            if stage["stormPods"]:
                entry += f"需明确设置 maxStormPods 至少为 {stage['stormPods'] * count}，默认 0。"
        return {"request": {"kind": "battle", **self.stored, "options": options}, "entry": entry}
