"""Optional observation-only bridge for ordinary desktop battles."""
from dataclasses import replace
import json
from pathlib import Path
from threading import Event, Thread
import time

import cv2
import numpy as np

from ..core.enums import CardColor, Scene
from ..core.models import BattleState, Confidence
from ..perception.frame import normalize_frame
from .models import VisionRequest
from .orchestrator import VisionOrchestrator, apply_visual_patch, encode_png
from .provider import create_provider, local_settings
from .trigger import SceneTriggerContext, VisionRuntimeTracker

if __package__ and __package__.endswith(".battle.vision"):
    from ...core.paths import instance_root
else:
    from core.paths import instance_root


def configured(log, root=None):
    """Only an installation-local file can authorize screenshot transmission."""
    root = Path(root).resolve() if root is not None else instance_root()
    path = root / "config/Vision/fallback.json"
    try:
        if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_size > 8192:
            return None
        raw = json.loads(path.read_text("utf-8-sig"))
        if not isinstance(raw, dict) or raw.get("enabled") is not True:
            return None
        config = local_settings(raw, legacy=True)
        return Fallback(VisionOrchestrator(create_provider(config), config), log)
    except FileNotFoundError:
        return None
    except (OSError, RuntimeError, ValueError, TypeError):
        log("[视觉兜底] 本机配置无效，本场沿用原生识别。")
        return None


def _thumbnail(frame):
    return cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA)


def _same_hand(before, after):
    if after is None or before.shape != after.shape:
        return False
    delta = cv2.absdiff(_thumbnail(before), _thumbnail(after))
    # Compare each card separately so a single changed slot cannot hide in the average.
    return all(part.mean() <= 4 for part in np.array_split(delta[40:82], 5, axis=1))


class Fallback:
    def __init__(self, orchestrator, log):
        self.engine = orchestrator
        self.log = log
        self.tracker = VisionRuntimeTracker()
        self.disabled = False
        self._attempted = set()

    def _ask(self, frame, state, context, fields, turn, stopped, deadline=None):
        if self.disabled or stopped() or not self.engine.has_budget(turn):
            return None
        timeout = self.engine.config.timeout_s
        if deadline is not None and deadline - time.monotonic() < timeout:
            return None
        try:
            request = VisionRequest(encode_png(frame), state=state, turn_index=turn, requested_fields=fields)
        except (ValueError, cv2.error):
            return None
        done = Event()
        replies = []

        def query():
            try:
                replies.append(self.engine.analyze_if_needed(request, context))
            except Exception:
                # Provider exception text may contain request details.
                pass
            finally:
                done.set()

        end = time.monotonic() + timeout
        Thread(target=query, daemon=True, name="maafgo-vision").start()
        while not done.wait(.05):
            if stopped() or time.monotonic() >= end:
                self.disabled = True
                self.log("[视觉兜底] 已停止或响应超时，本场不再请求。")
                return None
        if time.monotonic() > end:
            self.disabled = True
            return None
        if not replies or stopped():
            return None
        reply = replies[0]
        if reply.call.skipped:
            return None
        response = reply.call.response
        if (reply.call.reason == "provider_exception"
                or response and response.error in ("timeout", "connection", "http")):
            self.disabled = True
            self.log("[视觉兜底] 服务不可用或响应超时，本场不再请求。")
            return None
        if reply.conflicts or not response or not response.observation:
            self.log("[视觉兜底] 结果无效或与本地证据冲突，沿用原生识别。")
            return None
        return response.observation

    def unknown_scene(self, image, turn, stopped, deadline):
        if self.disabled or not self.engine.has_budget(turn) or stopped():
            return None
        frame = normalize_frame(image)
        if frame is None:
            return None
        signature = (_thumbnail(frame) // 32).tobytes()
        tracked = self.tracker.observe(Scene.UNKNOWN, signature)
        context = tracked.context
        key = (turn, tracked.screenshot_id)
        if key in self._attempted or not self.engine.trigger.evaluate(context).should_call:
            return None
        state = BattleState(Scene.UNKNOWN, Confidence(0), (), (), ())
        previous = self.engine.total_calls
        obs = self._ask(frame, state, context, ("scene", "dialogs"), turn, stopped, deadline)
        if self.engine.total_calls > previous:
            self._attempted.add(key)
        if not obs or obs.confidence < self.engine.config.min_confidence:
            return None
        if any(d.blocking and d.confidence >= self.engine.config.min_confidence for d in obs.dialogs):
            self.log("[视觉兜底] 检测到疑似阻塞弹窗，请检查游戏画面。")
            return Scene.DIALOG
        return obs.scene if obs.scene in (Scene.MAIN_BATTLE, Scene.COMMAND_SELECTION) else None

    @staticmethod
    def _missing(state, front):
        if (len(state.cards) != 5 or state.scene is not Scene.COMMAND_SELECTION
                or any(k.startswith(("identity:", "card_fusion:", "np[")) for k in state.unknown_fields)):
            return ()
        fields = []
        owners = len(front) == 3 and all(front) and len(set(front)) == 3
        for c in state.cards:
            if not c.can_attack:
                continue
            if c.color is CardColor.UNKNOWN:
                fields.append(f"card[{c.ui_slot}].color")
            if owners and c.owner_slot is None and c.owner_servant_id in front and not c.owner_is_support:
                fields.append(f"card[{c.ui_slot}].owner_slot")
        return tuple(fields)

    def cards(self, state, image, roster, turn, stopped, reread, needs_help=None):
        """Require a persistent local gap before sending, then verify again before applying."""
        if self.disabled or stopped() or not self.engine.has_budget(turn):
            return state
        front = tuple(roster[:3])
        pending = {key for key in self._missing(state, front) if (turn, key) not in self._attempted}
        if not pending or (needs_help and not needs_help(state)):
            return state
        before = normalize_frame(image, copy=True)
        if before is None:
            return state
        state, image = reread()
        fields = tuple(key for key in self._missing(state, front) if key in pending)
        if stopped() or not fields or (needs_help and not needs_help(state)):
            return state
        frame = normalize_frame(image, copy=True)
        if not _same_hand(before, frame):
            return state
        context = SceneTriggerContext(state.scene, unknown_fields=fields)
        previous = self.engine.total_calls
        obs = self._ask(frame, state, context, fields, turn, stopped)
        if stopped() or (not self.disabled and previous == self.engine.total_calls):
            return state
        self._attempted.update((turn, key) for key in fields)
        fresh, current = reread()
        if (not obs or stopped() or fresh.scene is not state.scene or len(fresh.cards) != 5
                or obs.scene not in (None, state.scene) or obs.dialogs
                or obs.confidence < self.engine.config.min_confidence
                or any(k.startswith(("identity:", "card_fusion:", "np[")) for k in fresh.unknown_fields)
                or not _same_hand(frame, normalize_frame(current))):
            return fresh
        allowed = []
        native = {c.ui_slot: c for c in fresh.cards}
        for answer in obs.cards:
            c = native.get(answer.ui_slot)
            if (not c or answer.is_np or not c.can_attack
                    or answer.confidence < self.engine.config.min_confidence):
                continue
            if answer.color not in (None, CardColor.UNKNOWN):
                if c.color not in (CardColor.UNKNOWN, answer.color):
                    return fresh
                key = f"card[{c.ui_slot}].color"
                if key in fields and c.color is CardColor.UNKNOWN:
                    allowed.append(key)
            if answer.owner_slot is not None:
                if c.owner_slot not in (None, answer.owner_slot):
                    return fresh
                key = f"card[{c.ui_slot}].owner_slot"
                if (key in fields and c.owner_slot is None and not c.owner_is_support
                        and c.owner_servant_id == front[answer.owner_slot-1]):
                    allowed.append(key)
        if not allowed:
            return fresh
        patched, conflicts = apply_visual_patch(fresh, replace(obs, servants=(), enemies=()),
                                                requested_fields=tuple(allowed),
                                                min_confidence=self.engine.config.min_confidence)
        if conflicts:
            return fresh
        self.log(f"[视觉兜底] 原生复查后补全 {len(allowed)} 个普通卡字段。")
        return patched
