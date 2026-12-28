"""Hold a durable project + device reservation for requests sent through player MXU."""
import hashlib
import json
import os
import threading
from pathlib import Path

import maafgo_mcp as mxu
from .instance_lock import acquire, desktop_markers, standalone_binding, LeaseError
from .storage import EditorError

TERMINAL = {"failed", "stopped", "succeeded"}
UNCERTAIN = {"reply_timeout", "invalid_reply", "mxu_error", "expired"}


class Desktop:
    def __init__(self, root, runner):
        self.root = Path(root)
        self.runner = runner
        self.lock = threading.RLock()
        self.watcher = None
        self.closed = threading.Event()

    def binding(self):
        # MXU intentionally omits the serial. Only the local registered binding
        # may be used; an MCP argument can never pick a different controller.
        device, window = standalone_binding(self.root, self.runner.device)
        if not device and window is None:
            raise EditorError("desktop_binding", "缺少本机绑定，请核对安装目录与 enhanced-instances.json")
        if self.runner.configured and (device, window) != (self.runner.device, self.runner.window):
            raise EditorError("desktop_binding", "桌面与原生设备绑定不一致")
        return self.root, device, window

    @staticmethod
    def _read(paths):
        if not any(p.exists() or p.is_symlink() for p in paths):
            return None
        if any(p.is_symlink() or not p.is_file() for p in paths):
            raise ValueError("工程或设备已被预留，无法确认桌面任务")
        values = [p.read_bytes() for p in paths]
        if len(values) != 2 or values[0] != values[1]:
            raise ValueError("桌面任务预留记录不一致，请核对设备")
        return json.loads(values[0])

    @staticmethod
    def _write(paths, row, *, create=False):
        data = json.dumps(row, sort_keys=True).encode()
        for p in paths:
            if create:
                with p.open("xb") as f:
                    f.write(data)
            else:
                temp = p.with_suffix(".mxu.tmp")
                with temp.open("xb") as f:
                    f.write(data)
                temp.replace(p)

    def _release(self, binding, paths, row):
        # Serialize cleanup against a second client observing the same run.
        with acquire(*binding, desktop_task=True):
            if self._read(paths) == row:
                for p in paths:
                    p.unlink()

    def observe(self, data):
        if (not isinstance(data, dict) or data.get("status") not in TERMINAL
                or not isinstance(data.get("runId"), str) or not data["runId"]):
            return
        with self.lock:
            binding = self.binding()
            paths = desktop_markers(*binding)
            row = self._read(paths)
            if row and row.get("runId") == data["runId"]:
                self._release(binding, paths, row)

    def _watch(self, run_id):
        while not self.closed.wait(3):
            try:
                data, error = mxu._call("get_run", {"runId": run_id}, self.closed)
                if error in ("unpaired", "wrong_process", "offline", "not_authorized", "run_not_found"):
                    return  # Preserve the reservation if the GUI result is unknown.
                if not error and data.get("runId") == run_id and data.get("status") in TERMINAL:
                    self.observe(data)
                    return
            except LeaseError:
                continue
            except (ValueError, OSError, EditorError):
                return

    def start(self, fields, cancelled):
        with self.lock:
            binding = self.binding()
            paths = desktop_markers(*binding)
            stamp = hashlib.sha256(json.dumps([str(self.root), os.environ.get("MAAFGO_MCP_PID"),
                                                fields["requestId"], fields["planId"]]).encode()).hexdigest()
            row = self._read(paths)
            first = row is None
            if row is None:
                with acquire(*binding):
                    row = {"request": stamp}
                    self._write(paths, row, create=True)
            elif row.get("request") != stamp:
                raise EditorError("desktop_busy", "请先用 get_run 核实上一次桌面任务")
            # No launch parameter may change on retry. MXU deduplicates this
            # pair and can return the original run after a lost response.
            data, code = mxu._call("start", fields, cancelled)
            if code:
                if first and code not in UNCERTAIN:
                    self._release(binding, paths, row)
                return data, code
            run_id = data.get("runId")
            if not isinstance(run_id, str) or not run_id or row.get("runId", run_id) != run_id:
                return None, "invalid_reply"
            if data.get("status") in TERMINAL:
                self._release(binding, paths, row)
                return data, None
            if "runId" not in row:
                with acquire(*binding, desktop_task=True):
                    if self._read(paths) == row:
                        row["runId"] = run_id
                        self._write(paths, row)
            if not self.watcher or not self.watcher.is_alive() or self.watcher.name != run_id:
                self.watcher = threading.Thread(target=self._watch, args=(run_id,), name=run_id, daemon=True)
                self.watcher.start()
            return data, None
