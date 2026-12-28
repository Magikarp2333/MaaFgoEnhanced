"""Reverify an interrupted battle from independent evidence. No live devices."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle.core.enums import Scene
from battle.core.models import BattleState, Confidence
from battle.runtime.identity import BattleIdentities
from battle_editor import battle_probe as probe, run_history as history
from battle_editor.instance_lock import acquire
from project_mcp import Backend, NativeRunner


FRONT = ("100100", "100100", "100300")
MAIN = BattleState(Scene.MAIN_BATTLE, Confidence(1), (), (), ())


def sample(when, *, fresh=False, front=FRONT, support=2):
    order = [3, 1, 2, 0, 4, 5]
    roster = (*front, "100400", None, None)
    initial = (roster[3], roster[1], roster[2], roster[0], None, None)
    if fresh:
        initial = (None,) * 6
        roster = (*front, None, None, None)
    ids = BattleIdentities(initial)
    members = ids.members(roster, order, set())
    ids.observe(members, {}, (support,) if support else (), MAIN, 2)
    identity = ids.snapshot(members, {}, order, set(), MAIN)
    state = dict(scene="main_battle", scene_confidence={"value": .99}, unknown_fields=[],
                 servants=[dict(slot=i, servant_id=sid, confidence=dict(value=.99, source="status_catalog"))
                           for i, sid in enumerate(front, 1)])
    hud = dict(available=True, wave=1, totalWaves=3, turn=2,
               enemies=[dict(slot=3, layout="single", hp=50123)],
               servants=[dict(slot=i, hp=i*1000, npPercent=n) for i, n in enumerate((0, 100, 120), 1)])
    return dict(battle=2, observedAt=when, identity=identity, state=state, hud=hud, roster=roster)


def status(frame):
    progress = dict(battle=2, state={"scene": "main_battle"}, battleResult="stopped",
                    observedAt=frame["observedAt"], _frames={"main_battle": frame})
    return dict(kind="battle", runId="last", status="stopped", layer="cn", progress=progress)


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.runner = NativeRunner(self.root, "mock", "localhost:1111")
        self.addCleanup(self.runner.close)
        self.now = time.time()
        self.old = sample(self.now - 5)
        self.new = sample(self.now - 1, fresh=True)
        self.info = status(self.old)
        self.checkpoint = probe.identity_checkpoint(self.runner, self.info)
        self.assertIsNotNone(self.checkpoint)

    def check(self, **kwargs):
        args = dict(runner=self.runner, run_id="last", checkpoint=self.checkpoint,
                    sample=self.new, now=self.now)
        return probe.revalidate_identity(**{**args, **kwargs})

    def test_recovers_swapped_front_ids_only_from_fresh_frame(self):
        before = deepcopy(self.new)
        self.old.update(planIndex=51, commands=["never replay"])
        checkpoint = json.loads(json.dumps(self.checkpoint))
        result = self.check(checkpoint=checkpoint)
        self.assertTrue(result["recovery"]["restored"], result["recovery"])
        self.assertFalse(result["recovery"]["actionsResumed"])
        frame = result["sample"]
        self.assertEqual(frame["identity"]["battleId"], self.old["identity"]["battleId"])
        members = frame["identity"]["members"]
        for slot in range(3):
            self.assertEqual(members[slot]["memberId"], self.old["identity"]["members"][slot]["memberId"])
        self.assertEqual([row["initialSlot"] for row in members[:3]], [3, 1, 2])
        self.assertIsNone(members[3]["memberId"])
        self.assertNotIn("planIndex", frame)
        self.assertNotIn("commands", frame)
        self.assertEqual(self.new, before)
        self.assertNotIn("localhost", json.dumps(checkpoint))

    def test_missing_or_terminal_history_never_seeds_a_new_battle(self):
        self.assertIsNone(probe.identity_checkpoint(NativeRunner(self.root), self.info))
        for change in (dict(status="completed"), dict(kind="inventory"), dict(layer="jp"), dict(progress={})):
            self.assertIsNone(probe.identity_checkpoint(self.runner, {**self.info, **change}))
        for change in (dict(battleResult="victory"), dict(battleResult="defeat"), dict(observedAt=self.now),
                       dict(battle=3), dict(state={"scene": "unknown"}), dict(_frames={})):
            info = {**self.info, "progress": {**self.info["progress"], **change}}
            self.assertIsNone(probe.identity_checkpoint(self.runner, info))
        for change in (dict(conflict="support_changed"), dict(pendingReplacement=1)):
            frame = {**self.old, "identity": {**self.old["identity"], **change}}
            self.assertIsNone(probe.identity_checkpoint(self.runner, status(frame)))
        self.assertIsNone(probe.identity_checkpoint(self.runner, status(sample(self.now, support=None))))

    def test_stale_cross_device_and_replayed_samples_fail_closed(self):
        other = NativeRunner(self.root, "mock", "other")
        for args in (dict(run_id="wrong"), dict(checkpoint=None), dict(sample=self.old),
                     dict(runner=other), dict(now=self.now+40), dict(now=self.now-50),
                     dict(checkpoint={**self.checkpoint, "observedAt": self.now-901}),
                     dict(sample={**self.new, "observedAt": float("nan")})):
            with self.subTest(args=list(args)):
                result = self.check(**args)
                self.assertFalse(result["recovery"]["restored"])
                self.assertIs(result["sample"], args.get("sample", self.new))

    def test_identity_and_hud_must_all_agree(self):
        for path, value in (
            (("hud", "wave"), 2), (("hud", "turn"), 3),
            (("hud", "enemies", 0, "hp"), 50000), (("hud", "enemies", 0, "slot"), 1),
            (("hud", "servants", 0, "npPercent"), False), (("hud", "servants", 2, "hp"), None),
            (("state", "scene"), "command_selection"),
            (("state", "servants", 0, "confidence", "source"), "formation:position"),
            (("state", "servants", 1, "confidence", "value"), .75),
            (("state", "servants", 0, "servant_id"), "100200"),
            (("identity", "supportBadgeSlots"), []),
        ):
            with self.subTest(path=path):
                frame = deepcopy(self.new)
                node = frame
                for key in path[:-1]:
                    node = node[key]
                node[path[-1]] = value
                self.assertFalse(self.check(sample=frame)["recovery"]["restored"])
        for slot in (None, 1):
            frame = sample(self.now, fresh=True, support=slot)
            self.assertFalse(self.check(sample=frame)["recovery"]["restored"])

    def test_unique_members_without_support_keep_unknown_roles(self):
        front = ("100100", "100200", "100300")
        old = sample(self.now-5, support=None, front=front)
        checkpoint = probe.identity_checkpoint(self.runner, status(old))
        fresh = sample(self.now, fresh=True, support=None, front=front)
        result = self.check(sample=fresh, checkpoint=checkpoint)
        self.assertTrue(result["recovery"]["restored"])
        self.assertIsNone(result["sample"]["identity"]["members"][0]["isSupport"])

    def test_journal_is_read_under_lock_latest_only_after_restart(self):
        plan = SimpleNamespace(fusion={}, recovery_from=None, battle_options={}, policy={})
        start = dict(kind="battle", runId="last", requested=1, project="abc", hash="def", startedAt=self.now-10)
        history.begin(self.runner, plan, start)
        history.checkpoint(self.root, "last", self.info["progress"])
        runner = NativeRunner(self.root, "mock", "127.0.0.1:1111")
        self.addCleanup(runner.close)
        backend = Backend(self.root, runner)
        original = history.read
        def read(*args, **kwargs):
            with self.assertRaises(ValueError):
                with acquire(self.root, runner.device, None):
                    self.fail("missing device lock")
            return original(*args, **kwargs)

        with (patch.object(probe, "_probe", side_effect=lambda _: dict(sample=self.new)) as capture,
              patch.object(history, "read", side_effect=read), patch.object(runner, "launch") as launch):
            frame = backend.call("capture_battle", {"runId": "last"})
            self.assertTrue(frame["recovery"]["restored"])
            self.assertEqual(backend.call("status", {}), {"status": "idle"})
            frame = backend.call("capture_battle", {})
            self.assertNotIn("recovery", frame)
            self.assertIs(frame["sample"], self.new)
            history.begin(self.runner, plan, {**start, "runId": "later"})
            with self.assertRaises(ValueError):
                backend.call("capture_battle", {"runId": "last"})
            self.assertEqual(capture.call_count, 2)
            launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
