"""Player MCP wire checks, with a separate lane for independent, read-only queries."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import threading

import maafgo_mcp as mxu

# Never parallelize plan creation, gameplay, workshop edits or inventory access.
READS = frozenset({"lookup_fgo", "search_maafgo_guide", "inspect_mxu_task", "get_context",
                   "get_run", "job_history", "status", "battle_state"})
_local = threading.local()


def cancellation():
    return getattr(_local, "event", None) or threading.Event()


def sanitize(value):
    if isinstance(value, dict):
        return {sanitize(k): sanitize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [sanitize(v) for v in value]
    if not isinstance(value, str):
        return value
    for k, token in os.environ.items():
        if k.upper().startswith("MAAFGO_MCP_") and k.upper().endswith("_TOKEN") and token:
            value = value.replace(token, "[redacted]")
    return re.sub(r"(?i)(?:[a-z]:[\\/]|\\\\)[^\r\n]*", "[local path]", value)[:1024]


def error(rpc_id, code, message):
    return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": code, "message": message}}


class Session:
    def __init__(self, backend, output, pool):
        self.backend, self.output, self.pool = backend, output, pool
        self.initialized = self.ready = False
        self.lock = threading.RLock()
        self.pending = {}

    def send(self, response):
        if response is not None:
            with self.lock:
                print(json.dumps(response, ensure_ascii=False, allow_nan=False), file=self.output, flush=True)

    def query(self, msg, event):
        _local.event = event
        try:
            result = None if event.is_set() else self.backend.dispatch(msg)
        except Exception:
            result = error(msg["id"], -32603, "Query failed")
        finally:
            del _local.event
        with self.lock:
            self.pending.pop(msg["id"], None)
            if not event.is_set():
                self.send(result)

    def accept(self, msg):
        if (not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "result" in msg
                or "error" in msg or not isinstance(msg.get("method"), str)):
            return self.send(error(None, -32600, "Invalid request"))
        method, params = msg["method"], msg.get("params", {})
        if "id" not in msg:
            if isinstance(params, dict):
                if method == "notifications/initialized" and self.initialized:
                    self.ready = True
                if method == "notifications/cancelled" and mxu._request_id(params.get("requestId")):
                    with self.lock:
                        if event := self.pending.get(params["requestId"]):
                            event.set()
            return
        key = msg["id"]
        if not mxu._request_id(key):
            return self.send(error(None, -32600, "Invalid request ID"))
        if not isinstance(params, dict) or not isinstance(params.get("_meta", {}), dict):
            return self.send(error(key, -32602, "Invalid parameters"))
        meta = params.get("_meta", {})
        modern = any(mxu.META + k in meta for k in ("protocolVersion", "clientCapabilities"))
        with self.lock:
            if key in self.pending:
                return self.send(error(key, -32600, "Request ID already in use"))
            if method == "initialize":
                if self.initialized or modern:
                    return self.send(error(key, -32600, "Unexpected initialization"))
                client = params.get("clientInfo")
                if (not isinstance(client, dict) or not isinstance(params.get("capabilities"), dict)
                        or not isinstance(params.get("protocolVersion"), str) or not params["protocolVersion"]
                        or not all(isinstance(client.get(k), str) for k in ("name", "version"))):
                    return self.send(error(key, -32602, "Invalid initialize parameters"))
                self.initialized = True
            elif not modern and not self.ready and method != "ping":
                return self.send(error(key, -32600, "Initialize the MCP session first"))
            if method == "tools/list" and params.get("cursor") is not None:
                return self.send(error(key, -32602, "Invalid cursor"))
            name = params.get("name")
            if method == "tools/call" and isinstance(name, str) and name in READS:
                if len(self.pending) >= 8:
                    return self.send(error(key, -32603, "Too many pending requests"))
                event = self.pending[key] = threading.Event()
                self.pool.submit(self.query, msg, event)
                return
        self.send(self.backend.dispatch(msg))


def serve(backend, stream, output, limit):
    with ThreadPoolExecutor(max_workers=2) as pool:
        session = Session(backend, output, pool)
        while line := stream.readline(limit + 1):
            try:
                if len(line) > limit or not line.endswith(b"\n"):
                    while line and not line.endswith(b"\n"):
                        line = stream.readline(limit + 1)
                    raise ValueError("invalid frame")
                session.accept(mxu._parse(line))
            except (ValueError, RecursionError):
                session.send(error(None, -32700, "Parse error"))
