"""Inspect an idle device with one native read-only action and no gameplay pipeline."""
from dataclasses import replace
import time

from . import local_runner
from .adb_identity import verify_avd
from .identity_checkpoint import identity_checkpoint, revalidate_identity
from .instance_lock import acquire

if __package__ and __package__.endswith(".battle_editor"):
    from ..core.device import capture
else:
    from core.device import capture


def inspect_frame(ctx, image, observed_at):
    from battle.core.enums import Scene
    from battle.perception import config, perception
    from battle.runtime.identity import BattleIdentities, support_badges
    from battle.runtime.progress import sample_frame
    from battle.runtime.runtime import AutoBattleRuntime

    state = perception.build(ctx, image, enemy_slots=(), read_skill_cooldowns=False)
    identities = BattleIdentities((None,) * 6)
    if state.scene is Scene.MAIN_BATTLE:
        occupied = perception.occupied_frontline_slots(ctx, image)
        matches = AutoBattleRuntime._match_frontline_catalog(image, slots=occupied) if occupied else {}
        servants = tuple(perception.servant_state_from_identity(ctx, image, matches[s.slot],
                         read_skill_cooldowns=False) if s.slot in matches else s
                         for s in state.servants if s.slot in occupied)
        state = replace(state, servants=servants)
    seen = {row.slot: row.servant_id for row in state.servants}
    roster = tuple(seen.get(i) for i in range(1, 7))
    order = range(6)
    members = identities.members(roster, order, set())
    badges = support_badges(image, config.card_region(ctx), state.scene)
    identities.observe(members, {}, badges, state, None)
    sample = sample_frame(ctx, image, state,
                          lambda s: identities.snapshot(members, {}, order, set(), s), observed_at)
    return {"source": "single_frame", "sample": {**sample, "roster": roster}}


def capture_battle(runner, *, checkpoint=None, run_id=None):
    if not runner.configured:
        raise ValueError("请先在服务启动配置中绑定设备")
    with runner.lock:
        if runner.thread and runner.thread.is_alive():
            raise ValueError("原生任务运行中，请用 battle_state 读取已有采样")
        with acquire(runner.root, runner.device, runner.window):
            if run_id is not None and checkpoint is None:
                from .run_history import read
                checkpoint = identity_checkpoint(runner, read(runner, run_id, latest=True))
            verify_avd(runner.adb, runner.device, runner.avd)
            result = _probe(runner)
            if run_id is not None or checkpoint is not None:
                result.update(revalidate_identity(runner, checkpoint, run_id, result["sample"]))
            return result


def _probe(runner):
    from maa.custom_action import CustomAction
    from maa.resource import Resource
    from maa.tasker import Tasker
    from maa.toolkit import Toolkit

    Toolkit.init_option(runner.root)
    Tasker.set_log_dir(str(runner.root / "debug"))
    ctrl = local_runner.controller_for(runner.adb, runner.device, runner.capture, runner.input_method, runner.window)
    resource, tasker = Resource(), Tasker()
    resource.use_cpu()
    for layer in ("base", runner.layer):
        if not resource.post_bundle(local_runner.resources(runner.root) / "resource" / layer).wait().succeeded:
            raise RuntimeError(f"资源包加载失败 {layer}")
    result = {}
    error = []

    class Inspect(CustomAction):
        def run(self, context, argv):
            try:
                frame = capture(ctrl)
                result.update(inspect_frame(context, frame, time.time()))
                return True
            except Exception as exc:
                error.append(type(exc).__name__)
                return False

    node = "MaaFgoReadBattleFrame"
    resource.register_custom_action(node, Inspect())
    if not ctrl.post_connection().wait().succeeded or not tasker.bind(resource, ctrl):
        raise RuntimeError("设备连接或资源绑定失败")
    try:
        override = {node: {"pre_delay": 0, "post_delay": 0, "next": [], "on_error": [],
                           "action": {"type": "Custom", "param": {"custom_action": node}}}}
        if not tasker.post_task(node, override).wait().succeeded or not result:
            raise RuntimeError("战斗采样失败 " + (error[0] if error else "unknown"))
        result["ageSeconds"] = round(max(0, time.time() - result["sample"]["observedAt"]), 2)
        return result
    finally:
        tasker.post_stop().wait()
