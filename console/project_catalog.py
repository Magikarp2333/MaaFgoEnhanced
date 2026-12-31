"""Read-only projection of the active installation's project interface for Flutter.

The native inspector still owns discovery, device selectors, directory scans
and built-ins. Only static fields reachable from this task are bundled here.
The job compiler checks the same interface again at preview and execution.
"""
from types import SimpleNamespace

from battle_editor.project_tasks import source, task_catalog
from core.tasks import TASKS
from modules.jobs.project import allowed, option_field, option_items


def metadata(root, layer, task):
    if not isinstance(task, str) or task not in TASKS:
        raise ValueError("任务不在本机项目目录中")
    catalog, resource = source(SimpleNamespace(root=root, layer=layer))
    catalog = task_catalog(catalog, task)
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
        enabled = allowed(spec, resource) and not any(f.get("password") for f in spec.get("inputs", []))
        field = option_field(key, spec, available=enabled, include_default=enabled)
        items = option_items(spec) if enabled else []
        if kind != "input":
            for case in items:
                pending.extend(case.get("option", []))
        fields[key] = {"option": field, "items": items}
    return {"task": task, "roots": definition.get("option", []), "fields": fields}
