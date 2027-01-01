"""Private, instance-bound stdio adapter for the native editor. No network listener."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from queue import Empty, Queue
import sys
import threading
from urllib.parse import urlencode

BASE = Path(__file__).resolve().parents[1] / "agent"
sys.path[:0] = [str(BASE), str(BASE / "custom"), str(Path(__file__).resolve().parent)]

if __name__ == "__main__":
    from core.paths import enter_workshop
    project = Path(sys.argv[1]).resolve(strict=True)
    enter_workshop(project)

from battle_editor.server import EditorServices, MAX_PACK_BYTES, MAX_CAPTURE_BYTES, MAX_IMAGE_BYTES
from battle_editor.storage import EditorError, MAX_JSON_BYTES, decode_json
from battle_editor.tactics_settings import audit_templates, inspect_tactics, preview_policy, confirm_policy
from battle_editor.vision_settings import settings
from battle_editor.box_management import BoxManagement
from battle_editor.share_image import encode_share
from battle_editor.ai_team.http import _status
from battle_editor.ai_team.quests import quest_by_key, search_quests
from battle_editor.ai_team.ranking import search_ranked
from battle_editor.ai_team.training import list_training, update_training
from battle_editor.ai_team.chat import chat_events
from battle_editor.ai_team.compiler import compile_workshop
from core.leases import occupancy
from workshop_files import preferences, paste_image, copy_image


def binary(args, limit):
    text = args["bytes"]
    if not isinstance(text, str) or len(text) > 4 * ((limit + 2) // 3):
        raise ValueError("文件过大")
    raw = base64.b64decode(text, validate=True)
    if not 0 < len(raw) <= limit:
        raise ValueError("文件为空或超过大小上限")
    return raw


class NativeWorkshop(EditorServices):
    def __init__(self, root, layer):
        super().__init__(root)
        if layer not in ("cn", "jp"):
            raise ValueError("无效区服")
        self.layer = layer
        self._box_panel = BoxManagement(self)
        self._growth = None
        self.chat = None
        self.public_lookup = None
        self.team_connection = None
        self.events = Queue()
        self.cancel = threading.Event()
        self.components = None

    def _check_plan(self, plan):
        try:
            result = compile_workshop(self.root, plan, self.catalog())
            return {"failed": [], "errors": [], "warnings": result["warnings"]}
        except (ValueError, EditorError, TypeError, KeyError) as exc:
            return {"failed": [str(exc)], "errors": [], "warnings": []}

    def _chat(self, params):
        try:
            source = chat_events(self.root, params.get("conversationId"), params["message"],
                                 connected=lambda: not self.cancel.is_set(), catalog=self.catalog,
                                 cost_limit=params["costLimit"], plan=params["plan"], bond_team=params.get("bondTeam"),
                                 bond_planner=self.optimize_bond, team_import=self.import_source,
                                 thinking=params.get("thinking"), check_preview=self._check_plan,
                                 session_settings=self.team_connection,
                                 stream=params.get("stream", True), resume_preview=params.get("resumePreview", True))
            for event, data in source:
                self.events.put({"event": event, "data": data})
        except Exception:
            self.events.put({"event": "error", "data": {"message": "对话中断，请检查本地模型配置。"}})
        finally:
            self.events.put({"event": "finished"})

    def close_services(self):
        self.cancel.set()
        if self.components:
            self.components.close()
        if self.chat:
            self.chat.join(timeout=2)
        super().close_services()

    def handle(self, op, args):
        if op == "farmStages":
            if self.layer != "cn":
                raise ValueError("全自动周回目前仅支持国服")
            from battle_editor.farm.routes import auto_catalog
            return auto_catalog(self.root)
        if op == "updateBusy":
            search = self._box_panel.search
            component = getattr(getattr(self, "components", None), "thread", None)
            threads = (self.chat, search.thread if search else None, component)
            return {"busy": any(thread and thread.is_alive() for thread in threads)}
        if op == "components":
            if self.components is None:
                # Resolve the bundled installer from the program, never an instance.
                if str(BASE.parent) not in sys.path:
                    sys.path.insert(0, str(BASE.parent))
                from console.components import Components
                self.components = Components(self.root)
            return self.components.handle(args)
        if op == "supportTags":
            from battle_editor.storage import within
            directory = within(self.root / "config/Tactics/support", self.root)
            return {"names": sorted(p.name for p in directory.glob("*.png")
                                    if p.is_file() and p.resolve() == p and p.name != "friend.png")}
        if op == "projectMetadata":
            from project_catalog import metadata
            return metadata(self.root, self.layer, args["task"])
        if op == "importSource":
            return self.import_source(args["source"])
        if op == "exportAndroidGrand":
            from battle_editor.farm.mobile import export_grand
            if self.layer != "cn":
                raise ValueError("只支持已验证的国服冠位固定队")
            raw = export_grand(self.root, args["name"], args["hash"])
            return {"payload": base64.b64encode(raw).decode("ascii")}
        if op == "share":
            return encode_share(args["data"])
        if op == "prefs":
            return preferences(self.storage)
        if op == "savePrefs":
            return preferences(self.storage, args)
        if op == "pasteImage":
            return paste_image(MAX_IMAGE_BYTES)
        if op == "copyImage":
            return copy_image(binary(args, MAX_IMAGE_BYTES))
        if op == "recognize":
            # A recognized Chaldea ID is offered to the user before any lookup.
            return self._screenshot_worker.recognize(binary(args, MAX_IMAGE_BYTES))
        if op == "card":
            pic = self.card_preview(urlencode(args["query"]), card_type=args["type"])
            return {"bytes": base64.b64encode(pic.png).decode(), "source": pic.portrait_source}
        if op == "catalogDetails":
            cat = self.catalog()
            return {k: cat[k] for k in ("equipFilters", "supportExtension")} | {
                "equips": [{k: e.get(k) for k in ("id", "filters", "supportRecognition", "recognizable",
                                                   "supportExtension")} for e in cat["equips"]]}
        if op == "installSupport":
            result = self.install_support_ce(binary(args, MAX_PACK_BYTES))
            self._initial_catalog = None
            return result
        if op == "inventory":
            return self.import_capture_inventory(binary(args, MAX_CAPTURE_BYTES))
        if op == "growth":
            if self.layer != "cn":
                raise ValueError("养成规划目前仅支持国服实例。")
            if self._growth is None:
                from battle_editor.growth import Growth
                self._growth = Growth(self.root)
            if args.get("action") == "preview":
                args = {**args, "bytes": binary(args, MAX_CAPTURE_BYTES)}
            if args.get("action") == "import" and args.get("applyBox") is True:
                search = self._box_panel.search
                if (search and search.thread.is_alive()) or occupancy(self.root, None, None):
                    raise ValueError("任务运行中或状态未知，请稍后更新战斗 BOX。")
            return self._growth.handle(args)
        if op == "box":
            route = args["route"]
            body = (binary(args, MAX_CAPTURE_BYTES) if route in ("snapshot-preview", "import-preview")
                    else args.get("body", {}))
            return self._box_panel.dispatch("GET" if route in ("", "account", "current", "snapshot") else "POST",
                                            route, body)
        if op == "inspect":
            return inspect_tactics(self.storage, args["name"], args["expectedHash"], self.layer)
        if op == "audit":
            report = self.validate(args["data"])
            return {"validation": report, **audit_templates(self.root, args["data"], layer=self.layer, validation=report)}
        if op == "previewPolicy":
            return preview_policy(self, {**args, "layer": self.layer})
        if op == "confirmPolicy":
            return confirm_policy(self, args)
        if op in ("vision", "testVision", "saveVision"):
            return settings(self, "GET" if op == "vision" else "POST",
                            "/api/vision/test" if op == "testVision" else "/api/vision", args)
        if op in ("refreshQuestIndex", "currentQuestTeams"):
            if self.layer != "cn":
                raise ValueError("当前关卡匹配仅支持国服。")
            from battle_editor.current_quest import quest_by_id, refresh_quest_index
            if op == "refreshQuestIndex":
                if args:
                    raise ValueError("更新关卡目录无需参数。")
                refresh_quest_index(project_root=self.root, force=True)
                return {"updated": True}
            from battle_editor.common_teams import search_common_teams
            if (set(args) != {"questId", "phase", "sort", "offset"}
                    or any(type(args[k]) is not int or args[k] <= 0 for k in ("questId", "phase"))):
                raise ValueError("关卡或小节参数无效。")
            quest = quest_by_id(args["questId"], args["phase"], project_root=self.root)
            if not quest:
                raise ValueError("当前关卡已关闭或不在本地目录中，请更新关卡资料后重新识别。")
            return search_common_teams(
                f"current-cn-{quest['questId']}-{quest['phase']}", region="CN", sort=args["sort"],
                offset=args["offset"], resolved_quest={"questIds": [quest["questId"]], "phase": quest["phase"]})
        if op == "teams":
            return self.common_teams(urlencode(args))
        if op == "grand":
            return self.common_team_catalog()
        if op == "events":
            return self.common_team_event_catalog(urlencode(args))
        if op == "eventQuests":
            return self.common_team_event_quests(urlencode(args))
        if op == "teamConnection":
            from battle_editor.ai_team.settings import TeamSettings, thinking_level, load_settings
            if args.get("clear") is True:
                self.team_connection = None
            elif args:
                key = args["key"].strip()
                model = args["model"].strip()
                if not key or not model or len(model) > 256 or len(key) > 8192:
                    raise ValueError("请填写模型名和本次会话的密钥")
                connection = TeamSettings(self.root, model=model, base_url=args["endpoint"].strip(),
                                          thinking=thinking_level(args["thinking"]), session_key=key)
                connection.provider()  # Validate without making an HTTP request.
                self.team_connection = connection
            c = self.team_connection
            return {**(c or load_settings(self.root)).status(), "session": c is not None,
                    "endpoint": c.base_url if c else ""}
        if op == "aiStatus":
            status = _status(self)
            if self.team_connection:
                status["model"] = self.team_connection.status()
            return status
        if op == "aiTraining":
            return {"entries": list_training(self.root)}
        if op == "setTraining":
            return update_training(self.root, args["id"], args["fields"])
        if op == "publicLookup":
            from battle_editor.ai_team.compiler import HeadlessWorkshopTools
            from battle_editor.ai_team.chat_tools import parse_result
            from battle_editor.ai_team.plan import EMPTY_PLAN

            name = args["tool"]
            if name not in ("get_quest", "estimate_damage", "search") or (
                    name == "search" and args["args"].get("kind") != "quest"):
                raise ValueError("请使用公开关卡或伤害查询")
            schema = next(row["function"]["parameters"] for row in HeadlessWorkshopTools.definitions()
                          if row["function"]["name"] == name)
            params = parse_result(json.dumps(args["args"], ensure_ascii=False), schema)
            if self.public_lookup is None:
                self.public_lookup = HeadlessWorkshopTools(self.root, {"turns": []}, self.catalog(),
                                                          EMPTY_PLAN, 117, bond_team={})
            result, _ = self.public_lookup.execute(name, params)
            return result if isinstance(result, dict) else {"value": result}
        if op == "aiQuests":
            return {"quests": search_quests(args["query"], project_root=self.root)}
        if op == "aiTeams":
            quest = quest_by_key(args["questKey"], project_root=self.root)
            if not quest:
                raise ValueError("请选择有效关卡")
            return search_ranked(quest, self.catalog(), list_training(self.root), args["constraints"],
                                 offset=args.get("offset", 0))
        if op == "aiCompile":
            return compile_workshop(self.root, args["plan"], self.catalog())
        if op == "chat":
            if self.chat and self.chat.is_alive():
                raise ValueError("当前对话尚未结束")
            self.events = Queue()
            self.cancel.clear()
            self.chat = threading.Thread(target=self._chat, args=(args,), daemon=True)
            self.chat.start()
            return {"started": True}
        if op == "chatCancel":
            self.cancel.set()
            return {"stopped": True}
        if op == "chatPoll":
            events = []
            while len(events) < 256:
                try:
                    events.append(self.events.get_nowait())
                except Empty:
                    break
            return {"events": events}
        if op == "drafts":
            return self.storage.list_drafts()
        if op in ("deleteProject", "deleteDraft"):
            if args.get("confirm") is not True:
                raise ValueError("删除前请确认文件名和版本")
            if op == "deleteDraft":
                return self.storage.delete_draft(args["id"], args["hash"])
            if occupancy(self.root, None, None):
                raise ValueError("项目正在使用或状态未知，无法删除")
            return self.storage.delete_battle(args["name"], args["hash"])
        if op == "importJson":
            return {"data": decode_json(binary(args, MAX_JSON_BYTES))}
        raise ValueError("没有此工坊操作")


def serve(project_root):
    with open(os.devnull, "w") as sink:
        os.dup2(sink.fileno(), sys.stderr.fileno())
    output = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", newline="\n")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    host = NativeWorkshop(project_root, sys.argv[2])
    try:
        for line in sys.stdin.buffer:
            ident = None
            try:
                item = json.loads(line)
                ident = item["id"]
                result = host.handle(item["method"], item["params"])
                response = {"result": result}
                raw = json.dumps({"id": ident, **response}, ensure_ascii=False, allow_nan=False)
            except Exception as exc:
                message = exc.message if isinstance(exc, EditorError) else (
                    str(exc)[:400] if isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError)
                    else "请求失败，请核对输入和当前实例的资源。")
                raw = json.dumps({"id": ident, "error": {"message": message}})
            print(raw, file=output, flush=True)
    finally:
        host.close_services()


if __name__ == "__main__":
    serve(project)
