"""Compile the installed MaaFgo project interface into native, lease-bound tasks.

Only imported project entries/options and local, versioned files are accepted.
The MCP wire format has no field for pipeline nodes, overrides or controller paths.
"""
from copy import copy
from functools import lru_cache
import json

from .ai_team.mxu_tasks import TaskCatalog
from .local_runner import resources
from .storage import battle_name, digest, program_root, within

if __package__ and __package__.endswith(".battle_editor"):
    from ..core.run_policy import parse_policy, read_settings
    from ..core.tasks import TASKS
    from ..modules.rewards.refill import LIMIT_GROUP, add_refill_limits, priority_order
    from ..modules.jobs.project import (
        ProjectStep, apply_options, check_options, summarize, require, allowed, option_field, option_items, _substitute
    )
else:
    from core.run_policy import parse_policy, read_settings
    from core.tasks import TASKS
    from modules.rewards.refill import LIMIT_GROUP, add_refill_limits, priority_order
    from modules.jobs.project import (
        ProjectStep, apply_options, check_options, summarize, require, allowed, option_field, option_items, _substitute
    )


class Step(ProjectStep):
    @staticmethod
    def _file(root, name):
        # Only the resource tree may live outside the private project. Never
        # include the installation's config or another profile in this scope.
        if name.startswith("resource/") and program_root(root) != root:
            base = resources(root)
            path, boundary = base / name, base / "resource"
        else:
            path, boundary = root / name, root
        if within(path, boundary) != path or not path.is_file():
            raise ValueError("必须选用本实例或共享资源目录内的常规文件")
        return path

    def bind(self, root, path):
        base = root if path.is_relative_to(root) else resources(root)
        name = path.relative_to(base).as_posix()
        if self._file(root, name) != path:
            raise ValueError("必须选用本实例目录内的常规文件")
        value = digest(path.read_bytes())
        self.files[name] = value
        return value

    def recheck(self, root):
        for name, expected in self.files.items():
            path = self._file(root, name)
            if digest(path.read_bytes()) != expected:
                raise ValueError("预览后本地文件已变化，请重新预览")


@lru_cache(maxsize=2)
def _catalog(root, signature):
    return TaskCatalog(root)


def source(runner):
    root = runner.root
    base = resources(root)
    path = base / "interface.json"
    pi = json.loads(path.read_text("utf-8-sig"))
    files = [path] + [within(base / f, base) for f in pi["import"]]
    cat = _catalog(root, tuple((str(f), f.stat().st_mtime_ns, f.stat().st_size) for f in files))
    require(pi.get("name") == "MaaFgo" and runner.layer in ("cn", "jp"), "工程或区服无法核对")
    resource, = [r for r in pi["resource"] if "资源包类型-" + runner.layer in r.get("option", [])]
    return cat, resource


def scan_files(root, spec):
    base = resources(root) if spec["scan_dir"].startswith("resource/") else root
    folder = within(base / spec["scan_dir"], base)
    return {p.name: p for p in sorted(folder.glob(spec["scan_filter"]))
            if p.is_file() and p.resolve() == p}


_LIMITED_TASKS = ("日常战斗", "迦勒底之门", "芥雏子学姐连续代打")


def task_catalog(cat, name):
    """Use one projection for MCP discovery, the GUI and native compilation."""
    if name not in _LIMITED_TASKS:
        return cat
    view = copy(cat)
    view.options = cat.options.copy()
    add_refill_limits(view.options, android=False)
    return view


def _bind_refills(step):
    # A project step's explicit permission may not replace a saved team's
    # hash-bound policy. Those refills must be requested via kind=battle.
    opts = step.options
    require(step.name in _LIMITED_TASKS and not step.bbc and step.policy is None
            and opts.get("原生自动战斗使用Chaldea队伍", "No") == "No",
            "按使用上限补体仅支持普通原生周回，编队文件请通过已存方案设置本机额度")
    settings = {**opts[LIMIT_GROUP], **{f"slot{i}": opts[f"苹果优先级{i}"] for i in range(1, 5)}}
    effective = {a: settings["limit_" + a] for a in priority_order(settings) if settings["limit_" + a]}
    step.policy = {"projectRefills": settings}
    # A zero cap or a fruit absent from the selected order never permits a refill.
    step.risks = [r for r in step.risks if r["code"] != "apples"]
    if effective:
        step.risks.append({"code": "apples", "label": "按本项优先级和上限逐个补体", "refills": effective})


def _team(step, runner, value):
    if not value.strip():
        step.blockers.append("请提供本机 config/Battle 中的队伍文件名")
        return ""
    name = battle_name(value)
    root = runner.root
    path = root / "config/Battle" / name
    version = step.bind(root, path)
    doc = json.loads(path.read_text("utf-8-sig"))
    require(isinstance(doc, dict) and "_maaFarm" not in doc,
            "自动配队验证作业请使用原生 battle，保留严格敌方与队伍校验")
    settings = root / "config/Tactics/projects" / name
    raw = read_settings(within(settings, root))
    if raw is not None:
        parse_policy(raw, path)
        step.bind(root, settings)
    # Never silently grant a project task the separate battle job's local spending quota.
    step.policy = {"name": name, "hash": version, "policy": raw,
                   "limits": {"refills": {}, "flameLimits": {}, "seals": 0, "disableRecovery": True}}
    return name


def compile_task(runner, cat, resource, name, options):
    step = Step(name, "")
    if name not in TASKS:
        from .project_host import BUILTINS, compile_host
        require(name in BUILTINS, "未知项目任务，请先查 native 目录")
        step.host, step.risks, step.blockers = compile_host(runner, name, options)
        step.options = options.copy()
        return step
    require(runner.window is None, "项目任务要求安卓设备")
    task = cat.tasks.get(name)
    require(task and allowed(task, resource), f"{name} 不适用于本机区服或安装版本")
    step.entry = task["entry"]
    supplied = options.copy()
    if name == "启动bbc":
        require(supplied.get("connect_method", "manual") == "manual" and
                supplied.get("manual_port", runner.device) == runner.device,
                "BBC 仅使用本实例的设备")
        supplied.update(connect_method="manual", manual_port=runner.device or "")
    apply_options(step, task, task_catalog(cat, name), resource, supplied,
                  bind_team=lambda value: _team(step, runner, value),
                  scan=lambda spec: scan_files(runner.root, spec),
                  bind_file=lambda path: step.bind(runner.root, path))
    if name == "BBC 配置转 Chaldea 本地队伍" and "BBC转换来源配置" not in step.options:
        directory = within(runner.root / "BBchannel/settings", runner.root)
        for file in sorted(directory.glob("*.json")):
            step.bind(runner.root, file)
        if not step.files:
            step.blockers.append("本机没有可转换的 BBC 配置")
    step.bbc = name in ("启动bbc", "关闭bbc") or any(
        key in ("battle_mode", "主线-战斗方式", "Free-战斗方式") and choice == "bbc"
        for key, choice in step.options.items())
    if step.bbc:
        from .project_bbc import bbc_blockers
        step.blockers.extend(bbc_blockers(runner.root, runner.device))
        step.overrides.append({node: {"attach": {"connect": "connect_adb", "manual_port": runner.device or ""}}
                               for node in ("启动bbc", "执行BBC任务")})
    check_options(step, supplied)
    if step.options.get("吃苹果") == "limited":
        _bind_refills(step)
    return step


def compile_project(runner, options):
    require(isinstance(options, dict) and options.keys() <= {"tasks", "confirmRisks"}, "项目选项无效")
    tasks = options.get("tasks")
    require(isinstance(tasks, list) and 1 <= len(tasks) <= 100, "按顺序提供 1～100 项任务")
    cat, resource = source(runner)
    steps = []
    for item in tasks:
        require(isinstance(item, dict) and item.keys() <= {"name", "options"}
                and isinstance(item.get("name"), str) and isinstance(item.get("options", {}), dict),
                "每项只接受任务名 name 和选项 options")
        step = compile_task(runner, cat, resource, item["name"], item.get("options", {}))
        if step.name == "__MXU_POWER__" or (step.name == "__MXU_KILLPROC__" and step.host.get("self")):
            require(len(steps) == len(tasks)-1, "电源或结束自身只能是最后一项")
        steps.append(step)
    return steps


def describe(runner, args):
    """Read the per-worker catalogue, including direct parents for conditional fields."""
    from .project_host import BUILTINS, inspect_host
    cat, res = source(runner)
    task, option = args.get("task"), args.get("option")
    query = args.get("query", "").casefold()
    page, size = args.get("page", 1), args.get("page_size", 20)
    meta = {"mode": "native", "layer": runner.layer, "resource": res["name"], "page": page,
            "pageSize": size, "usage": "preview_job(kind='project',options={tasks:[{name,options}]})"}
    if task is None:
        rows = [{"name": k, "label": d.get("label", k), "description": d.get("description", ""),
                 "options": d.get("option", []), "available": runner.window is None and allowed(d, res)}
                for k, d in cat.tasks.items() if k in TASKS]
        rows += [{"name": k, "label": v, "builtin": True} for k,v in BUILTINS.items()]
    elif task in BUILTINS:
        rows = inspect_host(runner.root, task)
        if option:
            rows = [r for r in rows if r["name"] == option]
            require(rows, "内置选项不存在")
    else:
        require(task in TASKS and task in cat.tasks, "不存在此项目任务")
        cat = task_catalog(cat, task)
        definition = cat.tasks[task]
        meta.update(available=runner.window is None and allowed(definition, res),
                    description=definition.get("description", ""))
        parents = {k: [] for k in definition.get("option", [])}
        pending = list(parents)
        for k in pending:
            for case in cat.options[k].get("cases", []):
                for child in case.get("option", []):
                    if child not in parents:
                        pending.append(child)
                        parents[child] = []
                    parents[child].append([k, case["name"]])

        def detail(k):
            spec = cat.options[k]
            field = option_field(k, spec, available=allowed(spec, res))
            if k in ("connect_method", "manual_port"):
                field["default"] = "manual" if k == "connect_method" else runner.device
            return {**field, "parents": parents[k][:20], "parentCount": len(parents[k]),
                    "choices": len(spec.get("cases", []))}
        if option is None:
            rows = [detail(k) for k in pending]
        else:
            require(option in parents, "该选项不属于此任务")
            meta["option"] = detail(option)
            spec = cat.options[option]
            if spec.get("type") == "scan_select":
                rows = [{"name": filename} for filename in scan_files(runner.root, spec)]
            else:
                rows = option_items(spec)
                if option == "connect_method":
                    rows = [row for row in rows if row["name"] == "manual"]
    rows = [row for row in rows if not query or query in json.dumps(row,ensure_ascii=False).casefold()]
    return {**meta, "total": len(rows), "items": rows[(page-1)*size:page*size]}


def build_project(plan, runner, options):
    plan.steps = compile_project(runner, options)
    plan.count = len(plan.steps)
    plan.entry = plan.steps[0].entry
    return summarize(plan, options)
