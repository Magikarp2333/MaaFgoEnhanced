"""Read-only projection of the active installation's project interface for Flutter.

The native inspector still owns discovery, device selectors, directory scans
and built-ins. Only static fields reachable from this task are bundled here.
The job compiler checks the same interface again at preview and execution.
"""
from types import SimpleNamespace

from battle_editor.ai_team.mxu_tasks import _default
from battle_editor.project_tasks import source
from core.tasks import TASKS
from modules.jobs.project import allowed


def metadata(root, layer, task):
    if not isinstance(task, str) or task not in TASKS:
        raise ValueError("任务不在本机项目目录中")
    catalog, resource = source(SimpleNamespace(root=root, layer=layer))
    definition = catalog.tasks.get(task)
    if not definition or not allowed(definition, resource):
        raise ValueError("任务不适用于本机区服或安装版本")
    pending = list(definition.get("option", []))
    visited, fields = set(), {}
    for key in pending:
        if key in visited:
            continue
        visited.add(key)
        spec = catalog.options[key]
        kind = spec.get("type", "select")
        if key in ("connect_method", "manual_port") or kind not in ("select", "checkbox", "switch", "input"):
            continue
        inputs = spec.get("inputs", [])
        enabled = allowed(spec, resource) and not any(f.get("password") for f in inputs)
        field = {"name": key, "label": spec.get("label", key), "type": kind, "available": enabled}
        items = []
        if enabled:
            default = _default(key, spec)
            if kind == "input":
                default = dict(zip((f["name"] for f in inputs), default))
                if len(inputs) == 1:
                    default = next(iter(default.values()))
                items = [{k: f[k] for k in ("name", "label", "default", "pipeline_type", "verify", "pattern_msg")
                          if k in f} for f in inputs]
            else:
                for case in spec["cases"]:
                    items.append({k: case[k] for k in ("name", "label", "description", "option") if k in case})
                    pending.extend(case.get("option", []))
            field["default"] = default
        fields[key] = {"option": field, "items": items}
    return {"task": task, "roots": definition.get("option", []), "fields": fields}
