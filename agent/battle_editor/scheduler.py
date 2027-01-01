"""Bounded session FIFO with durable receipts, never durable launch tokens."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import threading
import time

from .storage import EditorError
from .instances import Worker
from . import run_history, mcp_receipts
if __package__ and __package__.endswith(".battle_editor"):
    from ..core.scheduler import PlanExpired, TaskQueue, Ticket
else:
    from core.scheduler import PlanExpired, TaskQueue, Ticket


INSTRUCTIONS = ("先用 instances 核对实例，除全局查询外必须指定 instance。原生任务先 preview_job，"
                "核对设备和消耗后仅在玩家要求执行时使用 start_job 立即执行或 enqueue_job 排队，"
                "通过 queue_status 跟踪，下发后按 instance 和 runId 控制。禁止重复提交。")
EXTRA = {
    "instances": "查询各实例绑定、原生运行状态、排队编号和并发上限。",
    "queue_status": "查看本会话排队、下发、运行和最近结束的原生任务。只按原计划有效期调度。",
    "enqueue_job": "提交指定实例的一次性原生 planId，空闲时自动执行。必须已获用户明确执行授权。",
    "cancel_queued": "按实例和 ticketId 取消未下发的计划。已下发请用 stop 并核对 runId。",
}


class Scheduler:
    def __init__(self, profiles, limit, identity, factory=Worker, *, monitor=True):
        self.limit = limit
        self.lock = threading.RLock()
        self.closing = threading.Event()
        self.workers = {}
        self.queue = TaskQueue(self.workers, limit, closing=self.closing, record=self._record)
        self.active, self.pending, self.finished = self.queue.active, self.queue.pending, self.queue.finished
        self.monitor = None
        self.roots = {alias: spec.root for alias, spec in profiles.items() if hasattr(spec, "root")}
        self.history_warnings = set()
        self.receipts = {}
        try:
            for alias, spec in profiles.items():
                self.workers[alias] = factory(spec, identity)
        except BaseException:
            self.close()
            raise
        self.plans = {alias: {} for alias in profiles}
        if monitor:
            self.monitor = threading.Thread(target=self._watch, daemon=True)
            self.monitor.start()

    def tools(self, base):
        names = list(self.workers)
        for tool in base:
            item = deepcopy(tool)
            key, schema = item["name"], item["inputSchema"]
            schema["properties"]["instance"] = {"type": "string", "enum": names}
            if key != "capabilities":
                schema["required"].append("instance")
            if key in ("pause", "resume", "stop"):
                schema["required"].append("runId")
            yield item
        for key, desc in EXTRA.items():
            props = {}
            if key in ("enqueue_job", "cancel_queued"):
                props["instance"] = {"type": "string", "enum": names}
                props["planId" if key == "enqueue_job" else "ticketId"] = {"type": "string"}
            required = list(props)
            if key == "enqueue_job":
                props["request_id"] = dict(mcp_receipts.REQUEST)
            yield {"name": key, "description": desc, "annotations": {"readOnlyHint": not props},
                   "inputSchema": {"type": "object", "properties": props,
                                   "additionalProperties": False, "required": required}}

    def _watch(self):
        while not self.closing.wait(.5):
            with self.lock:
                if self.pending or self.active:
                    self._tick()

    def _record(self, ticket):
        if ticket.instance in self.roots:
            try:
                run_history.ticket(self.roots[ticket.instance], ticket.public())
            except (ValueError, OSError):
                self.history_warnings.add(ticket.instance)

    def _tick(self):
        with self.lock:
            self.queue.tick()

    def _overview(self):
        rows = []
        for alias, worker in self.workers.items():
            ticket = self.active.get(alias) or next((t for t in self.pending if t.instance == alias), None)
            try:
                status = worker.call("status", {})
            except Exception:
                status = {"status": "unreachable"}
            rows.append({**worker.info, "status": status["status"], "runId": status.get("runId"),
                         **{k: status[k] for k in ("externalBusy", "lockUnavailable", "busyScope",
                                                    "busyReason", "cleanupPending", "farmRunning") if k in status},
                         "ticket": ticket.public() if ticket else None})
        return {"instances": rows, "maxParallel": self.limit}

    def call(self, name, args):
        if self.closing.is_set() or not isinstance(args, dict) or not isinstance(name, str):
            raise ValueError("实例请求无效")
        if name in ("instances", "queue_status") or (name == "capabilities" and not args):
            if args:
                raise ValueError("全局查询不接受参数")
            with self.lock:
                if name == "queue_status":
                    return {"maxParallel": self.limit, "queued": [t.public() for t in self.pending],
                            "active": [t.public() for t in self.active.values()], "recent": list(self.finished),
                            "historyWarnings": sorted(self.history_warnings)}
                return self._overview()
        args = dict(args)
        alias = args.pop("instance", None)
        if not isinstance(alias, str) or alias not in self.workers:
            raise ValueError("必须提供已配置的 instance，请先查询 instances")
        worker = self.workers[alias]
        if name == "start_run":
            with self.lock:
                if self.queue.has_exclusive():
                    raise ValueError("电脑操作已预留，请先核对 queue_status")
                if alias in self.active or self.queue.has_pending(alias):
                    raise ValueError("原生任务占用或已排队，请先核对 queue_status")
                return {**worker.call(name, args), "instance": alias}
        if name in ("pause", "resume", "stop") and not args.get("runId"):
            raise ValueError("多实例控制必须指定 runId")
        if name not in ("start", "start_job", "enqueue_job", "cancel_queued", "preview_job", "preview_recovery",
                        "capture_battle", "capture_quest"):
            result = worker.call(name, args)
            return {**result, "instance": alias}
        with self.lock:
            key = None
            if name in ("start_job", "enqueue_job") and "request_id" in args:
                key = args.pop("request_id")
                mcp_receipts.validate(key)
                if set(args) != {"planId"}:
                    raise ValueError("计划参数无效")
                stamp = mcp_receipts.fingerprint(alias, name, args["planId"])
                known = self.receipts.get(key)
                if known:
                    if known[0] != stamp:
                        raise EditorError("request_conflict", "请求 ID 已用于其他计划、实例或操作")
                    return {**known[1].public(), "receipt": True}
                if alias in self.roots:
                    row = mcp_receipts.lookup(self.roots[alias], key, stamp)
                    if row:
                        return row
            if name == "cancel_queued":
                if set(args) != {"ticketId"}:
                    raise ValueError("未找到本实例的待调度票据，已下发的任务须用 stop")
                return self.queue.cancel(alias, args["ticketId"])
            if self.queue.has_pending(alias):
                raise ValueError("该实例已有排队计划，请查询 queue_status")
            if self.queue.has_exclusive():
                raise ValueError("电脑操作已预留，请先核对 queue_status")
            if name in ("capture_battle", "capture_quest"):
                if alias in self.active or len(self.active) >= self.limit:
                    if name == "capture_quest":
                        raise ValueError("请等待实例空闲后再识别当前关卡")
                    raise ValueError("请用 battle_state 读取原生任务的采样，或等待空闲名额")
                return {**worker.call(name, args), "instance": alias}
            plans = self.plans[alias]
            if name in ("preview_job", "preview_recovery"):
                before = time.monotonic()
                result = worker.call(name, args)
                if result.get("canStart"):
                    if len(plans) >= 16:
                        plans.pop(next(iter(plans)))
                    exclusive = any(r["code"] == "power" for r in result.get("risks", []))
                    direct = bool(result.get("policy", {}).get("stormPodExchange"))
                    strategy = (result.get("validation") or {}).get("autoStrategy")
                    plans[result["planId"]] = (result["kind"], before + result["expiresInSeconds"],
                                                exclusive, direct, strategy)
                return {**result, "instance": alias}
            if name == "start":
                return self.queue.submit(Ticket(alias, "battle", None, 0), legacy=args)
            token = args.get("planId")
            if set(args) != {"planId"} or not isinstance(token, str) or token not in plans:
                raise ValueError("计划不属于本实例、已使用或已取消")
            kind, expires, exclusive, direct, strategy = plans[token]
            if direct and name == "enqueue_job":
                raise ValueError("自动清罐仅限本次立即启动，不能排队")

            def consume(ticket):
                if key:
                    if alias in self.roots:
                        mcp_receipts.reserve(self.roots[alias], key, stamp, ticketId=ticket.ticket_id, instance=alias)
                    if len(self.receipts) >= 1024:
                        self.receipts.pop(next(iter(self.receipts)))
                    self.receipts[key] = stamp, ticket
                del plans[token]

            ticket = Ticket(alias, kind, token, expires, request_id=key, exclusive=exclusive, auto_strategy=strategy)
            try:
                return self.queue.submit(ticket, queued=name == "enqueue_job", consume=consume)
            except PlanExpired:
                plans.pop(token, None)
                raise

    def close(self):
        self.closing.set()
        if self.monitor:
            self.monitor.join()
        with self.lock:
            self.queue.cancel_pending()
        with ThreadPoolExecutor() as pool:
            list(pool.map(lambda w: w.close(), self.workers.values()))
