"""Android-only, read-only CN quest lookup. Never start a battle or select a row."""
from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction

import mfaalog
from core.device import CaptureFailed, capture
from core.paths import instance_root
from core.storage import ProjectError
from modules.farm.quest_catalog import refresh_quest_index, resolve_current_quest
from modules.farm.quest_screen import inspect_quest_frame
from resource_package import resolve_resource_package


_CONTINUE = {"support": "助战", "formation": "编队", "battle": "战斗"}
_KINDS = {"free": "自由本", "event": "活动本", "daily": "日常本", "grand": "冠位战"}


def _lookup(context, image, root, *, update_requested):
    frame = inspect_quest_frame(image, project_root=root)
    screen = frame["screen"]
    if screen == "unknown":
        # Only read the same pixels. run_recognition never executes the nodes' actions.
        for node, page in (("战斗_主界面", "battle"), ("连续出击-助战界面", "support"), ("进本-队伍确认", "formation")):
            result = context.run_recognition(node, image)
            if result and result.hit:
                screen = page
                break
    if screen in _CONTINUE:
        limits = frame.get("screenLimits", {})
        hint = (f"队伍 COST {limits['costUsed']}/{limits['costMax']}，上限 {limits['costMax']}。"
                if screen == "formation" and "costUsed" in limits and "costMax" in limits else "")
        return False, (f"{hint}当前是{_CONTINUE[screen]}画面，可直接运行「普通周回 · 当前关卡（含活动本）」。"
                       "如需核对关卡名，请返回单张关卡卡片或「任务开始」确认框。")
    if screen not in ("detail", "confirm") or not frame["lines"]:
        return False, frame["message"]

    quest = resolve_current_quest(frame["lines"], project_root=root, offline=True)
    if quest["status"] != "matched":
        hint = "" if update_requested else " 新活动可开启「联网更新活动关卡」后重试。"
        return False, quest["message"] + hint
    limits = frame.get("screenLimits", {})
    summary = [f"已识别{_KINDS[quest['kind']]}「{quest['name']}」", f"{quest['ap']} AP",
               f"关卡 ID {quest['questId']}", f"第 {quest['phase']} 小节"]
    if quest.get("warId") == 401:
        summary.append(quest["detail"])
    if "apCurrent" in limits and "apMax" in limits:
        summary.append(f"当前 AP {limits['apCurrent']}/{limits['apMax']}")
        if quest["ap"] > 0:
            summary.append(f"当前 AP 可刷 {limits['apCurrent'] // quest['ap']} 场")
    if limits.get("podsCost") == 1 and "podsCurrent" in limits:
        summary.append(f"风暴罐每场 1 个，持有 {limits['podsCurrent']} 个")
    return True, " · ".join(summary)


@AgentServer.custom_action("inspect_current_quest")
class InspectCurrentQuest(CustomAction):
    def run(self, context, argv):
        if context.tasker.stopping:
            return self.RunResult(success=False)
        try:
            if resolve_resource_package(context, caller="识别当前关卡") != "cn":
                mfaalog.progress("识别当前关卡暂仅支持国服。")
                return self.RunResult(success=False)
            root = instance_root()
            node = context.get_node_data("识别当前关卡") or {}
            update_requested = (node.get("attach") or {}).get("refresh_quest_index") is True
            if update_requested:
                mfaalog.progress("正在检查国服公开关卡目录，完成后读取当前画面。")
                try:
                    refresh_quest_index(project_root=root, force=True)
                except ProjectError as exc:
                    mfaalog.progress(exc.message + " 本次继续查询本机目录。")
                if context.tasker.stopping:
                    return self.RunResult(success=False)
            image = capture(context.tasker.controller)
            if context.tasker.stopping:
                return self.RunResult(success=False)
            matched, message = _lookup(context, image, root, update_requested=update_requested)
        except (CaptureFailed, TimeoutError):
            matched, message = False, "无法获取当前游戏画面，请检查连接后重试。"
        except ProjectError as exc:
            matched, message = False, exc.message
        except Exception:
            matched, message = False, "关卡识别失败，请检查本机资源并在单张关卡卡片上重试。"
        if context.tasker.stopping:
            return self.RunResult(success=False)
        mfaalog.progress(message)
        return self.RunResult(success=matched)
