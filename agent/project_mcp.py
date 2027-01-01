"""Local, newline-delimited MCP stdio server. No HTTP listener or arbitrary task commands."""
from __future__ import annotations

import argparse
from copy import deepcopy
from functools import lru_cache
import json
import mmap
import os
from pathlib import Path
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]

import maafgo_mcp as mxu
from battle_editor.adb_identity import valid_avd_binding
from battle_editor.bbc_import import import_bbc_document
from battle_editor.catalog import build_catalog, build_initial_catalog
from battle_editor.local_runner import CAPTURES, INPUTS, NativeRunner
from battle_editor.native_jobs import KINDS, build_job, fusion_defaults, policy_info
from battle_editor.storage import BattleStorage, EditorError, MAX_JSON_BYTES
from battle_editor.instances import load_instances
from battle_editor.mcp_desktop import Desktop
from battle_editor import run_history, mcp_receipts, mcp_stdio
from battle_editor.mcp_batch import BatchTracker
from battle_editor.mcp_tasks import JobDrafts, export_android
from battle_editor.scheduler import Scheduler, EXTRA, INSTRUCTIONS as MULTI_INSTRUCTIONS
from modules.workshop.validation import validate_battle
from core.run_policy import load_policy
from core.manifest import RUNTIME_FILES
from core.paths import instance_root, program_root
from modules.jobs.tools import GUIDES, TOOLS, WORKSHOP, WRITES, project_tools, validate_arguments


IDENTITY = {"name": "maafgo-enhanced", "version": "2.5.0"}
_SOURCES = (Path(__file__), Path(mxu.__file__), Path(sys.modules[build_job.__module__].__file__),
            Path(sys.modules[Scheduler.__module__].__file__),
            *sorted((ROOT / "agent/mission_solver").glob("*.py")),
            *sorted((ROOT / "agent/battle/vision").glob("*.py")),
            *(ROOT / "agent" / path for path in RUNTIME_FILES if path.endswith(".py")),
            *[ROOT / "agent/battle_editor" / ("project_" + key + ".py")
              for key in ("tasks", "runner", "bbc", "host")],
            *(ROOT / "agent/battle_editor" / name for name in ("mcp_batch.py", "mcp_tasks.py", "farm/mobile.py")))


def _signature():
    return tuple((info.st_mtime_ns, info.st_size) for info in (path.stat() for path in _SOURCES))


_LOADED = _signature()


def registry(groups):
    try:
        changed = _LOADED != _signature()
    except OSError:
        changed = True
    return {"toolCount": sum(map(len, groups.values())), "sourceChanged": changed,
            "nativeKinds": list(KINDS), "restartWhenIdle": changed}


INSTRUCTIONS = ("先调 capabilities。用 write_plan → compile_workshop 校验工坊草案。原生作业用 preview_job → start_job → status。"
                "任务设置用 save_job_draft 暂存。长周回按 target 分批，完整结束后用 batch_remainder 检查余数，下一批重新确认。"
                "原生项目任务用 inspect_mxu_task(instance_id='native') 查项目和内置任务，再用 preview_job(kind='project',options={tasks:[{name,options}]})。"
                "启动与排队请传唯一 request_id。重试复用原 ID 和计划，回执不是实时进度，先查 job_history 和 status。"
                "断线先查 job_history 和实际进度，玩家确认回到同关入口后才用 preview_recovery。桌面任务用 get_context、"
                "inspect_mxu_task → preview_run → start_run → get_run。两条路径的 ID 不通用。"
                "只有明确要求执行时才启动。任务成功不代表实际通关，核对 completed、stopReason 和读数时间。")


@lru_cache(maxsize=1)
def desktop_pairing_marker(root):
    """Offline packaging hint only. The authenticated pipe remains authoritative."""
    exe = root / "MaaFgo.exe"
    try:
        if not exe.is_file() or exe.resolve() != exe:
            return None
        with exe.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as binary:
            return binary.find(b"maafgo-mcp:pipe-v1:catalog-v1") >= 0
    except (OSError, ValueError):
        return None


@lru_cache(maxsize=1)
def workshop_tools():
    from battle_editor.ai_team.compiler import HeadlessWorkshopTools as WorkshopTools
    return {row["function"]["name"]: row["function"] for row in WorkshopTools.definitions()
            if row["function"]["name"] in WORKSHOP}


def tool_list(version):
    yield from project_tools(mxu.DRAFT, mcp_receipts.REQUEST)
    for key, spec in workshop_tools().items():
        desc = spec["description"]
        if key == "write_plan":
            desc = "按名字或 ID 增量编排本会话的工坊预览。未修改字段填 null。用 workshop_state 查结果，不保存或自动执行。"
        elif key == "optimize_bond":
            desc = "在 write_plan 的会话预览上补位。未限制字段用 null 或空数组。对已有 Chaldea 数据请用 autofill。"
        yield {"name": key, "description": desc, "inputSchema": spec["parameters"],
               "annotations": {"readOnlyHint": key not in WRITES}}
    for row in mxu._catalog(version):
        if row["name"] == "inspect_mxu_task":
            row = deepcopy(row)
            row["description"] = ("原生执行请指定 instance_id='native'，无需配对，返回本实例项目及内置任务目录、"
                                  "候选和父选项。用 preview_job(kind='project') 预检。" + row["description"])
            row["inputSchema"]["properties"]["instance_id"]["description"] += " 原生目录请填 native。"
        yield row


class Endpoint:
    version = "2025-06-18"
    instructions = INSTRUCTIONS
    tools = staticmethod(tool_list)

    def dispatch(self, message):
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
        if "id" not in message:
            return None
        if type(message["id"]) not in (int, str) or not isinstance(message.get("method"), str):
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
        result = {"jsonrpc": "2.0", "id": message["id"]}
        method = message.get("method")
        params = message.get("params", {})
        if not isinstance(params, dict):
            return {**result, "error": {"code": -32602, "message": "Invalid params"}}
        meta = params.get("_meta", {})
        if not isinstance(meta, dict):
            return {**result, "error": {"code": -32602, "message": "Invalid metadata"}}
        modern = mxu.META + "protocolVersion" in meta or mxu.META + "clientCapabilities" in meta
        if modern and (meta.get(mxu.META + "protocolVersion") != mxu.MODERN
                       or not isinstance(meta.get(mxu.META + "clientCapabilities"), dict)):
            return {**result, "error": {"code": -32022, "message": "Unsupported version or capabilities",
                                        "data": {"supported": [mxu.MODERN, *mxu.LEGACY]}}}
        version = mxu.MODERN if modern else self.version
        if method == "server/discover" and modern:
            result["result"] = {"supportedVersions": [mxu.MODERN, *mxu.LEGACY], "capabilities": mxu.CAPABILITIES,
                                "ttlMs": 0, "cacheScope": "private"}
        elif method == "initialize":
            version = params.get("protocolVersion")
            self.version = version if version in mxu.LEGACY else mxu.LEGACY[0]
            result["result"] = {"protocolVersion": self.version, "instructions": self.instructions,
                                "capabilities": mxu.CAPABILITIES, "serverInfo": IDENTITY}
        elif method == "ping":
            result["result"] = {}
        elif method == "tools/list":
            result["result"] = {"tools": list(self.tools(version))}
            if modern:
                result["result"].update(ttlMs=0, cacheScope="private")
        elif method == "tools/call":
            try:
                if params.keys() - {"name", "arguments", "_meta"}:
                    raise ValueError("工具参数无效")
                value = self.call(params.get("name"), params.get("arguments", {}))
                if not isinstance(value, dict):
                    value = {"value": value}
                text = mxu._json(value)
                error = False
            except EditorError as exc:
                value = mcp_stdio.sanitize({"code": exc.code, "message": exc.message, "details": exc.details})
                text, error = mxu._json(value), True
            except (ValueError, TypeError, LookupError, AttributeError, OSError, RuntimeError, ImportError, OverflowError) as exc:
                value = {"code": "request_failed", "message": mcp_stdio.sanitize(str(exc))[:512]}
                text, error = mxu._json(value), True
            except Exception:
                value = {"code": "internal_error", "message": "服务异常，请核对本机依赖与日志。启动结果不明时先查状态。"}
                text, error = mxu._json(value), True
            result["result"] = {"content": [{"type": "text", "text": text}], "isError": error}
            if version >= "2025-06-18":
                result["result"]["structuredContent"] = value
        else:
            result["error"] = {"code": -32601, "message": "Method not found"}
        if modern and "result" in result:
            result["result"].update(resultType="complete", _meta={mxu.META + "serverInfo": IDENTITY})
        return result


class Backend(Endpoint):
    def __init__(self, root, runner):
        self.root, self.runner = Path(root).resolve(), runner
        self.desktop = Desktop(self.root, runner)
        self.storage = BattleStorage(root)
        self._catalog = None
        self._workshop = None
        self.farm = None
        self._signature = self._inventory_signature()
        self.plans = {}
        self.job_drafts = JobDrafts(self.root)
        self.batches = BatchTracker(runner)

    def _inventory_signature(self):
        from battle_editor.box_accounts import current
        home, _ = current(self.root)
        return (home,) + tuple(path.stat().st_mtime_ns if path.is_file() else None for path in
                               (home / "config/Inventory" / k for k in ("player_servants.json", "player_equips.json", "box_cn.json")))

    @property
    def catalog(self):
        signature = self._inventory_signature()
        if self._catalog is None or signature != self._signature:
            self._catalog = build_initial_catalog(self.root)
            if self._workshop is not None:
                self._workshop.catalog["inventory"] = self._catalog["inventory"]
        self._signature = signature
        return self._catalog

    def import_chaldea(self, source):
        from battle_editor.server import EditorHTTPServer
        return EditorHTTPServer.import_chaldea(self.root, self.storage, lambda d: validate_battle(d, self.catalog), source)

    @property
    def workshop(self):
        from battle_editor.ai_team.compiler import HeadlessWorkshopTools as WorkshopTools
        from battle_editor.ai_team.plan import EMPTY_PLAN
        if self._workshop is None:
            self._catalog = build_catalog(self.root)
            self._signature = self._inventory_signature()
            self._workshop = WorkshopTools(self.root, {"turns": []}, self._catalog, EMPTY_PLAN, 117,
                                           bond_team={},
                                           team_import=self.import_chaldea,
                                           bond_planner=lambda data, options: self.call("autofill", {"data": data, "options": options}))
        elif self._signature != self._inventory_signature():
            self._workshop.catalog["inventory"] = self.catalog["inventory"]
        return self._workshop

    def _inventory(self, args):
        from battle_editor.bond_optimizer import read_inventory
        from battle_editor.box_accounts import current
        home, account = current(self.root)
        inventories = read_inventory(home)
        if not args:
            result = {k: v[0] for k, v in inventories.items()}
            if account:
                result["account"] = account
                from battle_editor.stat_import import account_cost
                if (cost := account_cost(self.root)) is not None:
                    result["costMax"] = cost
            from battle_editor.data_import import summary
            imported = summary(home)["last"]
            if imported:
                result["dataImport"] = imported
            from battle_editor.box_scan import load
            snapshot = load(home)
            if snapshot.get("lastScan"):
                scan = snapshot["lastScan"]
                result["boxCN"] = {"stage": scan["stage"], "at": scan["at"], "written": scan["written"],
                                   "review": len(scan["review"]), "questCount": len(snapshot["quests"]),
                                   "mysticCodes": {k: v["lv"] for k, v in snapshot["mysticCodes"].items()}}
            return result
        kind, page, size = args.get("kind"), args.get("page", 1), args.get("pageSize", 20)
        if kind not in inventories or page < 1 or not 1 <= size <= 50:
            raise ValueError("请指定 servants 或 equips，页码从 1 开始，每页 1～50 项")
        status, owned = inventories[kind]
        labels = {r["id"]: r.get("name", "") for r in self.catalog[kind]}
        query = args.get("query", "").strip().casefold()
        rows = []
        for idx, row in sorted(owned.items()):
            label = row.get("name") or labels.get(idx, "")
            if query and query not in f"{idx} {label}".casefold():
                continue
            keys = ("bond_level", "bond_limit", "level", "cap", "limit_break", "limit_break_known", "count", "rarity",
                    "limitCount", "tdLv", "skillLvs", "appendLvs", "atkFou", "hpFou", "skillIds", "tdId", "cnAssumed")
            rows.append({"id": idx, "name": label, **{k: row[k] for k in keys if k in row}})
        return {"status": status, "page": page, "total": len(rows), "items": rows[(page-1)*size:page*size]}

    def _plan(self, args, *, executing=False):
        if ("name" in args) != ("hash" in args):
            raise ValueError("作业名和版本 hash 必须一起提供")
        project = None
        grand_forecast = None
        if "name" in args:
            project = self.storage.read_battle(args["name"])
            if project["hash"] != args["hash"]:
                raise ValueError("版本已经更改，请重新读取作业")
            if "_maaFarm" in project["data"]:
                from battle_editor.farm.planner import check_saved
                grand_forecast = check_saved(self.root, self.runner.layer, project["data"],
                                             args.get("options", {}).get("count", 1))
            report = validate_battle(project["data"], self.catalog)
            if not report["valid"]:
                raise EditorError("validation_failed", "作业校验未通过", details=report)
        if executing and not self.runner.configured:
            raise ValueError("未指定本机 ADB 和设备，当前仅可管理项目")
        job = build_job(self.runner, args, project)
        if project:
            job.validation = report
            if grand_forecast is not None:
                job.validation["grandBondForecast"] = grand_forecast
        return job

    def _prepare(self, request):
        if "recovery" not in request:
            expanded = self.job_drafts.resolve(request)
            validate_arguments("preview_job", expanded)
            normalized, batch = self.batches.prepare(expanded)
            plan = self._plan(normalized)
            plan.mcp_batch = self.batches.bind(plan, batch)
            return plan, normalized.get("options", {})
        args = request["recovery"]
        original = run_history.recovery_request(self.runner, args)
        plan = self._plan(original)
        plan.recovery_from = args["runId"]
        return plan, original["options"]

    def _job(self, name, args):
        now = time.monotonic()
        self.plans = {key: item for key, item in self.plans.items() if item[0] > now}
        if name == "start_job":
            key = args.get("request_id")
            if key is not None:
                stamp = mcp_receipts.fingerprint(None, name, args["planId"])
                receipt = mcp_receipts.lookup(self.root, key, stamp)
                if receipt:
                    return receipt
            saved = self.plans.pop(args["planId"], None)
            if not saved:
                raise ValueError("计划不存在、已使用或已超时，请重新预览")
            _, request, previous = saved
            plan, _ = self._prepare(request)
            if (plan != previous or json.dumps(plan.snapshot) != json.dumps(previous.snapshot)
                    or getattr(plan, "mcp_batch", None) != getattr(previous, "mcp_batch", None)):
                raise ValueError("预览后额度或配置已变化，请重新预览")
            if key is None:
                return self.batches.launched(plan, self.runner.launch(plan))
            mcp_receipts.reserve(self.root, key, stamp)
            plan.request_id = key
            result = self.batches.launched(plan, self.runner.launch(plan))
            mcp_receipts.save(self.root, key, runId=result.get("runId"), status=result["status"])
            return {**result, "request_id": key}
        if name == "start":
            request = {"kind": "battle", "name": args["name"], "hash": args["hash"],
                       "options": {k: args[k] for k in ("count", "automatic") if k in args}}
            return self.runner.launch(self._plan(request, executing=True))
        request = {"recovery": args} if name == "preview_recovery" else args
        plan, options = self._prepare(request)
        result = plan.preview(self.runner, options)
        if getattr(plan, "mcp_batch", None):
            result["batch"] = self.batches.describe(plan)
        if plan.recovery_from:
            result.update(recoveryFrom=plan.recovery_from, confirmedCompleted=args["confirmedCompleted"],
                          effects="从同关入口重新开始剩余场次，消耗 AP。不会恢复未结算战斗内的操作。")
        if result["canStart"]:
            if len(self.plans) >= 16:
                self.plans.pop(next(iter(self.plans)))
            identifier = uuid.uuid4().hex
            self.plans[identifier] = (now + 300, deepcopy(request), plan)
            result.update(planId=identifier, expiresInSeconds=300)
        return result

    def _capabilities(self):
        r = self.runner
        status = r.status()
        groups = {"local": list(TOOLS), "workshop": sorted(WORKSHOP), "mxu": list(mxu.TOOLS)}
        return {"server": IDENTITY, "projectRoot": str(self.root), "layer": r.layer,
                "native": {"deviceConfigured": r.configured, "device": r.device, "window": r.window,
                           **({"avd": r.avd} if r.avd is not None else {}),
                           "capture": r.capture, "input": r.input_method, "jobs": KINDS,
                           **{k: status[k] for k in ("status", "externalBusy", "lockUnavailable",
                                                     "busyScope", "busyReason", "cleanupPending") if k in status},
                           "fusionDefaults": fusion_defaults(self.root, r.layer), "guides": list(GUIDES)},
                "mxu": {"pairingConfigured": bool(os.getenv("MAAFGO_MCP_TOKEN") and os.getenv("MAAFGO_MCP_PID")),
                        "desktopPairingMarker": desktop_pairing_marker(self.root),
                        "check": "get_context", "offline": "inspect_mxu_task(instance_id='offline')"},
                "tools": groups, "registry": registry(groups),
                "instructions": INSTRUCTIONS}

    def _busy(self):
        status = self.runner.status()
        return (status.get("busyReason") or status.get("cleanupPending") or
                status["status"] in ("starting", "running", "stopping", "external_busy", "lock_unavailable"))

    def _mxu(self, name, args):
        command, required, _ = mxu.TOOLS[name]
        fields, code = mxu._arguments(command, required, args)
        if not code and name == "inspect_mxu_task" and args.get("instance_id") == "native":
            from battle_editor.project_tasks import describe
            return describe(self.runner, args)
        data = None
        if not code and name == "start_run":
            if not os.getenv("MAAFGO_MCP_TOKEN") or not os.getenv("MAAFGO_MCP_PID"):
                code = "unpaired"
            else:
                data, code = self.desktop.start(fields, mcp_stdio.cancellation())
        elif not code:
            data, code = mxu._call(command, fields, mcp_stdio.cancellation())
            if not code and name in ("get_run", "stop_run"):
                self.desktop.observe(data)
        value = mxu._tool_result("2025-06-18", data, code)["result"]["structuredContent"]
        if code:
            raise EditorError(code, value["message"])
        return value

    def call(self, name, args):
        if name in mxu.TOOLS:
            return self._mxu(name, args)
        if name in WORKSHOP:
            from battle_editor.ai_team.chat_tools import parse_result
            parsed = parse_result(mxu._json(args), workshop_tools()[name]["parameters"])
            value, _ = self.workshop.execute(name, parsed)
            if name == "plan_mxu_tasks":
                return {"draft": self.workshop.mxu_draft, "import": self.workshop.mxu_plan}
            if name in ("write_plan", "optimize_bond"):
                value.pop("apply", None)
            return value
        validate_arguments(name, args)
        if name == "capabilities":
            return self._capabilities()
        if name == "job_drafts":
            return self.job_drafts.list()
        if name == "read_job_draft":
            return self.job_drafts.read(args["id"])
        if name == "save_job_draft":
            return self.job_drafts.save(args["id"], args["revision"], args["request"])
        if name == "discard_job_draft":
            return self.job_drafts.discard(args["id"], args["revision"])
        if name == "batch_remainder":
            return self.batches.remainder(args["runId"])
        if name == "export_android_grand":
            return export_android(self.root, self.runner.layer, args["name"], args["hash"])
        if name == "farm_weekly":
            from battle_editor.weekly_progress import account_plan
            try:
                return account_plan(self.root, args, region=self.runner.layer)
            except (ValueError, OSError) as exc:
                raise EditorError("farm_weekly", str(exc), 422) from exc
        if name.startswith("farm_"):
            from battle_editor.farm.session import FarmSearch
            if name == "farm_quest":
                from battle_editor.farm.planner import settings, PublicData
                settings(self.runner.layer, args["questId"], args["phase"], {})
                return PublicData(self.root, offline=args.get("offline", False)).describe(args["questId"], args["phase"])
            if name == "farm_search":
                if self.farm and self.farm.thread.is_alive():
                    raise EditorError("farm_busy", "已有配队搜索，请先查询或取消。")
                from battle_editor.current_quest_screen import recent_limits
                self.farm = FarmSearch(self.root, self.runner.layer, args,
                                       observed_cost=recent_limits(self.runner).get("costMax"))
                self.farm.thread.start()
                return self.farm.status()
            if self.farm is None or args["searchId"] != self.farm.state["searchId"]:
                raise EditorError("farm_missing", "找不到本实例的搜索，请核对 searchId。")
            if name == "farm_prepare":
                return self.farm.prepare(self)
            return self.farm.status(cancel=name == "farm_cancel")
        if name == "enhancement_guide":
            if args["topic"] not in GUIDES:
                raise ValueError("未知主题")
            return {"markdown": (program_root(self.root) / "docs" / (GUIDES[args["topic"]] + ".md")).read_text("utf-8-sig")}
        if name == "workshop_state":
            return {"preview": self.workshop.preview, "mxuDraft": self.workshop.mxu_draft}
        if name == "compile_workshop":
            from battle_editor.ai_team.compiler import compile_workshop
            return compile_workshop(self.root, self.workshop.preview, self.workshop.catalog)
        if name == "reset_workshop":
            self._workshop = None
            return {"reset": True}
        if name == "inventory":
            return self._inventory(args)
        if name == "training":
            from battle_editor.ai_team.training import list_training
            return {"entries": list_training(self.root)}
        if name == "bond_settings":
            from battle_editor.bond_optimizer import BondPlanner
            return BondPlanner(self.root, self.catalog).settings()
        if name == "drafts":
            return self.storage.list_drafts()
        if name == "read_draft":
            return self.storage.read_draft(args["id"])
        if name == "save_draft":
            return self.storage.save_draft(args["id"], args)
        if name == "favorite":
            return self.storage.set_favorite(args["name"], args["favorite"])
        if name == "projects":
            return self.storage.list_battles()
        if name == "catalog":
            query = args["query"].strip().casefold()
            return {key: [row for row in self.catalog[key]
                          if query in str([row.get(k) for k in ("name", "nameJp", "collectionNo", "id", "searchAliases")]).casefold()][:20]
                    for key in ("servants", "equips", "mysticCodes")}
        if name == "validate":
            return validate_battle(args["data"], self.catalog)
        if name == "inspect_tactics":
            from battle_editor.tactics_settings import inspect_tactics
            return inspect_tactics(self.storage, args["name"], args.get("hash"), self.runner.layer)
        if name == "status_templates":
            from battle.perception.battle_icons import template_report
            return template_report()
        if name == "export_bbc":
            if "sourceConfig" in args:
                from battle_editor.bbc_roundtrip import export_bbc_source
                report = validate_battle(args["data"], self.catalog)
                if not report["valid"]:
                    raise EditorError("validation_failed", "作业校验未通过", details=report)
                return export_bbc_source(self.root, args["data"], args["sourceConfig"])
            from chaldea.bbc_formatter import chaldea_to_bbc
            return {"config": chaldea_to_bbc(args["data"])}
        if name == "import_chaldea":
            return self.import_chaldea(args["source"])
        if name == "import_bbc":
            preview = import_bbc_document(self.root, args["config"])
            preview["validation"] = validate_battle(preview["data"], self.catalog)
            return preview
        if name == "autofill":
            from battle_editor.bond_optimizer import BondPlanner
            return BondPlanner(self.root).optimize(args["data"], args.get("options", {}))
        if name == "bond_forecast":
            from battle_editor.bond_forecast import forecast_bond
            from battle_editor.bond_optimizer import BondPlanner
            if ("name" in args) == ("data" in args):
                raise ValueError("请提供作业 name 或编队 data，二选一")
            data = args["data"] if "data" in args else self.storage.read_battle(args["name"])["data"]
            return forecast_bond(BondPlanner(self.root, self.catalog), data, args["options"])
        if name in ("create_project", "update_project"):
            report = validate_battle(args["data"], self.catalog)
            if not report["valid"]:
                raise EditorError("validation_failed", "作业校验未通过", details=report)
            if name == "update_project":
                if self._busy():
                    raise ValueError("任务运行中，禁止覆盖作业")
                return self.storage.save_battle(args["name"], args["data"], args["hash"])
            return self.storage.save_battle(args["name"], args["data"], create=True)
        if name == "read_project":
            project = self.storage.read_battle(args["name"])
            try:
                policy = load_policy({"chaldea_import_source": project["name"]}, self.root)
            except (OSError, ValueError) as exc:
                return {**project, "policyError": str(exc)}
            if policy:
                project["localPolicy"] = policy_info(policy)
            return project
        if name in ("start", "preview_job", "preview_recovery", "start_job"):
            return self._job(name, args)
        if name == "job_history":
            if "request_id" in args:
                if len(args) != 1:
                    raise ValueError("按请求 ID 查询时请单独提供 request_id")
                receipt = mcp_receipts.lookup(self.root, args["request_id"])
                if receipt is None:
                    raise EditorError("request_not_found", "没有该请求的回执，请核对任务历史，勿自动重试。")
                return receipt
            return run_history.history(self.runner, args)
        if name == "status":
            result = self.runner.status()
            if self.farm and self.farm.thread.is_alive():
                result["farmRunning"] = True
            return result
        if name == "battle_state":
            from battle.runtime.progress import battle_state
            status = self.runner.status(include_frames=True)
            if "runId" in args and args["runId"] != status.get("runId"):
                status = run_history.read(self.runner, args["runId"])
                return {**battle_state(status, args), "archived": True, "stale": True}
            return battle_state(status, args)
        if name == "capture_quest":
            if self.runner.layer != "cn":
                raise ValueError("关卡资料匹配仅支持国服，日服可以直接周回当前关卡。")
            from battle_editor.current_quest_screen import capture_quest_screen, remember_limits
            from battle_editor.current_quest import resolve_current_quest
            frame = capture_quest_screen(self.runner)
            # No OCR text leaves the device worker. Network refreshes run separately.
            result = (resolve_current_quest(frame["lines"], project_root=self.root, offline=True)
                      if frame["lines"] else {"status": "unknown", "message": frame["message"]})
            if limits := remember_limits(self.runner, frame, result):
                result["screenLimits"] = limits
            return {**result, "screen": frame["screen"]}
        if name == "capture_battle":
            from battle_editor.battle_probe import capture_battle
            return capture_battle(self.runner, **({"run_id": args["runId"]} if args else {}))
        return self.runner.control(name, args.get("runId"))

class MultiBackend(Endpoint):
    instructions = MULTI_INSTRUCTIONS + INSTRUCTIONS

    def __init__(self, scheduler):
        self.scheduler = scheduler
        expected = set(TOOLS) | WORKSHOP | set(mxu.TOOLS)
        for alias, worker in scheduler.workers.items():
            if (getattr(worker, "registered", expected) != expected
                    or getattr(worker, "kinds", set(KINDS)) != set(KINDS)):
                scheduler.close()
                raise ValueError(f"{alias} 工具或任务目录不匹配，请核对两套安装的增强版文件")

    def tools(self, version):
        return self.scheduler.tools(tool_list(version))

    def call(self, name, args):
        result = self.scheduler.call(name, args)
        if name == "capabilities":
            result.update(server=IDENTITY, instructions=self.instructions, maxParallel=self.scheduler.limit,
                          tools={"local": list(TOOLS), "workshop": sorted(WORKSHOP),
                                 "mxu": list(mxu.TOOLS), "scheduler": list(EXTRA)})
            result["registry"] = registry(result["tools"])
        return result


def client_config(format_name, args):
    """Generate a client snippet without persisting paths, credentials or device data."""
    argv = ["-B", "-X", "utf8", str(Path(__file__).resolve())]
    if args.instances:
        argv.extend(["--instances", str(args.instances)])
    else:
        argv.extend(["--layer", args.layer])
    if args.adb:
        argv.extend(["--adb", str(args.adb), "--device", args.device,
                     "--capture", args.capture, "--input", args.input])
        if args.avd is not None:
            argv.extend(["--avd", args.avd])
    if args.mac_window is not None:
        argv.extend(["--mac-window", str(args.mac_window)])
    if format_name == "codex":
        return ("[mcp_servers.maafgo_enhanced]\ncommand = " + mxu._json(sys.executable) +
                "\nargs = " + mxu._json(argv) + "\nstartup_timeout_sec = 30\ntool_timeout_sec = 120")
    return json.dumps({"mcpServers": {"maafgo_enhanced": {"command": sys.executable, "args": argv}}},
                      ensure_ascii=False, indent=2)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--instances", type=Path, help="多实例本地 JSON 配置，不能与单设备参数合用")
    parser.add_argument("--adb", type=Path)
    parser.add_argument("--device")
    parser.add_argument("--avd", help="校验 emulator-数字 对应的 Android 虚拟设备名称")
    parser.add_argument("--layer", choices=("cn", "jp"), default="cn")
    parser.add_argument("--capture", choices=CAPTURES, default="Default")
    parser.add_argument("--input", choices=INPUTS, default="Default")
    parser.add_argument("--mac-window", type=int)
    parser.add_argument("--print-config", choices=("codex", "json"), help="仅生成客户端配置，默认不绑定设备")
    args = parser.parse_args()
    if args.instances:
        if (args.adb or args.device is not None or args.avd is not None or args.mac_window is not None or
                (args.layer, args.capture, args.input) != ("cn", "Default", "Default")):
            parser.error("请在 --instances 配置中分别设置各实例参数")
        try:
            args.instances = args.instances.resolve(strict=True)
            profiles, limit = load_instances(args.instances)
        except (OSError, ValueError, RecursionError) as exc:
            parser.error(str(exc))
    if args.mac_window is not None and (args.adb or args.device or sys.platform != "darwin"
                                        or args.mac_window <= 0 or args.capture != "Default" or args.input != "Default"):
        parser.error("--mac-window 仅用于 macOS 窗口且不能与 ADB 参数合用")
    if bool(args.adb) != bool(args.device):
        parser.error("--adb 与 --device 需一起指定")
    if args.avd is not None and not valid_avd_binding(args.device, args.avd):
        parser.error("--avd 需要有效的 AVD 名称与 --device emulator-数字")
    if args.adb:
        args.adb = args.adb.resolve(strict=True)
    if args.print_config:
        print(client_config(args.print_config, args))
        return
    project = instance_root()
    os.chdir(project)
    # Native libraries and imported modules may log on stdout. Reserve the original pipe for MCP.
    output = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", newline="\n")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    if args.instances:
        runner = Scheduler(profiles, limit, IDENTITY)
        backend = MultiBackend(runner)
    else:
        runner = NativeRunner(project, args.adb, args.device, args.layer, capture=args.capture,
                              input_method=args.input, window=args.mac_window, avd=args.avd)
        backend = Backend(project, runner)
    try:
        mcp_stdio.serve(backend, sys.stdin.buffer, output, 2 * MAX_JSON_BYTES)
    finally:
        if isinstance(backend, Backend):
            backend.desktop.closed.set()
        if isinstance(backend, Backend) and backend.farm:
            backend.farm.status(cancel=True)
            backend.farm.thread.join(timeout=30)
        runner.close()


if __name__ == "__main__":
    main()
