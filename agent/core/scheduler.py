"""Per-instance FIFO for validated tasks. Callers serialize operations with the host session lock."""
from collections import deque
from dataclasses import dataclass, field
import time
import uuid

from .storage import ProjectError


class PlanExpired(ValueError):
    """The host must remove the expired plan without reserving a receipt."""


@dataclass
class Ticket:
    instance: str
    kind: str
    plan_id: str | None
    expires: float
    ticket_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    submitted: float = field(default_factory=time.time)
    state: str = "queued"
    run_id: str | None = None
    reason: str | None = None
    request_id: str | None = None
    exclusive: bool = False
    auto_strategy: str | None = None

    def public(self):
        return {"ticketId": self.ticket_id, "instance": self.instance, "kind": self.kind,
                **({"autoStrategy": self.auto_strategy} if self.auto_strategy else {}),
                "submittedAt": self.submitted, "status": self.state, "runId": self.run_id,
                "reason": self.reason, **({"request_id": self.request_id} if self.request_id else {})}


class TaskQueue:
    """Manage capacity, expirations and launch results independently of the request protocol.

    Workers implement call(operation, arguments). The host supplies the stop event and
    records transitions. It owns the session lock, plan validation and durable receipts.
    """
    def __init__(self, workers, limit, *, closing, record):
        self.workers = workers
        self.limit = limit
        self.closing = closing
        self._record = record
        self.active = {}
        self.finished = deque(maxlen=64)
        self.pending = deque()

    def has_exclusive(self):
        return any(t.exclusive for t in (*self.active.values(), *self.pending))

    def has_pending(self, alias):
        return any(t.instance == alias for t in self.pending)

    def submit(self, ticket, *, queued=False, consume=None, legacy=None):
        """Consume a valid plan exactly once under the caller's session lock."""
        alias = ticket.instance
        if self.closing.is_set() or alias not in self.workers:
            raise ValueError("实例请求无效")
        if ticket.state != "queued" or (legacy is None and not ticket.plan_id) or (legacy is not None and queued):
            raise ValueError("计划不属于本实例、已使用或已取消")
        if self.has_pending(alias):
            raise ValueError("该实例已有排队计划，请查询 queue_status")
        if self.has_exclusive():
            raise ValueError("电脑操作已预留，请先核对 queue_status")
        if alias in self.active or (not queued and (self.pending or len(self.active) >= self.limit)):
            raise ValueError("实例或并发名额已占用，请查询 queue_status")
        if ticket.exclusive and (self.active or self.pending):
            raise ValueError("执行电脑操作前必须等待所有实例空闲")
        if legacy is None and ticket.expires <= time.monotonic():
            raise PlanExpired("预览已过期")
        if consume is not None:
            consume(ticket)
        if queued:
            self.pending.append(ticket)
            self._record(ticket)
            return ticket.public()
        return self._launch(ticket, legacy)

    def cancel(self, alias, ticket_id):
        for ticket in self.pending:
            if ticket.instance == alias and ticket.ticket_id == ticket_id:
                self.pending.remove(ticket)
                self._finish(ticket, "cancelled")
                return ticket.public()
        raise ValueError("未找到本实例的待调度票据，已下发的任务须用 stop")

    def cancel_pending(self):
        while self.pending:
            self._finish(self.pending.popleft(), "cancelled")

    def _finish(self, ticket, state, reason=None):
        ticket.state, ticket.reason = state, reason
        ticket.plan_id = None
        self.finished.appendleft(ticket.public())
        self._record(ticket)

    def _launch(self, ticket, legacy=None):
        alias = ticket.instance
        self.active[alias] = ticket
        ticket.state = "dispatching"
        self._record(ticket)
        try:
            worker = self.workers[alias]
            result = (worker.call("start", legacy) if legacy is not None else
                      worker.call("start_job", {"planId": ticket.plan_id}))
            ticket.run_id = result["runId"]
            ticket.state = result["status"]
            return {**result, "instance": alias, "ticketId": ticket.ticket_id,
                    **({"request_id": ticket.request_id} if ticket.request_id else {})}
        except ProjectError as exc:
            if exc.code == "internal_error":
                ticket.state, ticket.reason = "unknown", "启动结果未知，请核查设备"
                raise
            del self.active[alias]
            self._finish(ticket, "rejected", exc.message)
            raise
        except Exception:
            # A child may have posted the task before the IPC failure. Keep its capacity reserved.
            ticket.state, ticket.reason = "unknown", "启动结果未知，请核查设备"
            raise
        finally:
            ticket.plan_id = None
            if alias in self.active:
                self._record(ticket)

    def tick(self):
        if self.closing.is_set():
            return
        for alias, ticket in list(self.active.items()):
            try:
                data = self.workers[alias].call("status", {})
                if not ticket.run_id or data.get("runId") != ticket.run_id:
                    raise ValueError()
                ticket.state, ticket.reason = data["status"], None
                if ticket.state in ("stopped", "failed", "completed") and not data.get("cleanupPending"):
                    del self.active[alias]
                    self._finish(ticket, ticket.state, data.get("reason"))
            except Exception:
                ticket.state, ticket.reason = "unknown", "无法确认运行状态，保留并发名额"
        for ticket in list(self.pending):
            if time.monotonic() >= ticket.expires:
                self.pending.remove(ticket)
                self._finish(ticket, "expired", "预览已过期")
        while self.pending and len(self.active) < self.limit and not self.closing.is_set():
            ticket = self.pending.popleft()
            try:
                self._launch(ticket)
            except Exception:
                # _launch records rejected/unknown. Never retry a consumed token.
                continue
