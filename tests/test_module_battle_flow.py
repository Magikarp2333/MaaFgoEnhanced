"""Native strategy selection and repeat rules with no Maa decorators or device."""
from copy import deepcopy
from types import SimpleNamespace
import unittest

from agent.battle.core.plan_parser import _load_action_param
from agent.modules.battle import RuleDecider, repeat, settings, trial
from agent.modules.events import inventory


class BattleFlowTests(unittest.TestCase):
    def test_single_and_repeat_accept_only_object_parameters(self):
        params = {"battle_count": 2}
        for parse in (_load_action_param, repeat.load_param):
            self.assertIs(parse(params), params)
            self.assertEqual(parse('{"battle_count": 2}'), params)
            for raw in (None, 0, [], b"{}", "", " ", "{", "null", "true", "2", "[{}]"):
                with self.subTest(raw=raw):
                    self.assertEqual(parse(raw), {})

    def test_support_refresh_preserves_priority_and_original_edges(self):
        route = ["[JumpBack]全局-战前吃体力", inventory.CLOSE, {"name": "连续出击-助战界面"}]
        patch = {}
        repeat.schedule_support_refresh(lambda _: {"next": route}, patch, "entry")
        self.assertEqual(patch["entry"]["next"],
                         [*route[:2], "[JumpBack]连续出击-先刷新助战", route[-1]])
        self.assertEqual(len(route), 3)
        with self.assertRaisesRegex(ValueError, "助战选择入口"):
            repeat.schedule_support_refresh(lambda _: {"next": route[:2]}, {}, "entry")

    def test_serial_presets_require_complete_sequence_before_launch(self):
        paths = {"first": "one.json"}
        with self.assertRaisesRegex(ValueError, "second"):
            repeat.trial_presets(["first", "second"], 2, paths.get)
        self.assertEqual(repeat.trial_presets(["first"], 1, paths.get), ["one.json"])
        self.assertEqual(repeat.parse_reset_hit_nodes({"reset_hit_nodes": []}), [])
        self.assertEqual(repeat.parse_battle_count({"battle_count": True}), 1)
        self.assertEqual(repeat.parse_battle_count({"battle_count": 10000}), 999)

    def test_inventory_recovery_never_enables_other_rewards(self):
        self.assertEqual(inventory.recovery_steps("enhance_then_sell"), ("enhance", "sell"))
        with self.assertRaises(ValueError):
            inventory.recovery_steps("off")
        with self.assertRaisesRegex(ValueError, "未选择"):
            inventory.cleanup_options("sell", lambda _: {"attach": {}})
        _, _, patch, _ = inventory.cleanup_options("sell", lambda _: {"attach": {"sell3": True}})
        self.assertEqual([k for k, v in patch.items() if v], ["single_batch"])

    def test_disabled_settings_and_duplicate_slot_evidence(self):
        self.assertEqual(repeat.support_refresh_interval({"support_refresh_interval": "!"}), 0)
        source = {"team": {"onFieldSvts": [{"svtId": 40}], "backupSvts": [None, {"svtId": 30}]}}
        normalize = lambda value: str(value) if value else None
        roster = settings.roster_from_share(source, canonical=normalize)
        self.assertEqual(roster, ("40", None, None, None, "30", None))
        slots = [SimpleNamespace(servant_id="20", status="identified", is_support=False)]
        slots.extend(SimpleNamespace(status="unknown", is_support=i == 5) for i in range(2, 7))
        seen = SimpleNamespace(source=settings.CONTINUOUS_FORMATION_SOURCE, slots=slots)
        warnings = []
        merged = settings.merge_rosters(seen, roster, canonical=normalize, warn=warnings.append)
        self.assertEqual(merged, (None,) * 6)
        self.assertEqual(len(warnings), 1)

    def test_legacy_settings_can_only_merge_strategy_fields(self):
        params = {"chaldea_import_source": "untouched", "skill_policy": {"extra": 1}}
        before = deepcopy(params)
        nodes = {"entry": {"attach": {"native_battle_config_node": "rules"}},
                 "rules": {"attach": {"native_battle_config": {
                     "chaldea_import_source": "foreign", "skill_policy": {"auto_servant_skills": False}}}}}
        configured = settings.battle_params(nodes.get, "entry", params)
        self.assertEqual(configured["chaldea_import_source"], "untouched")
        self.assertEqual(configured["skill_policy"], {"extra": 1, "auto_servant_skills": False})
        self.assertEqual(params, before)

    def test_trial_needs_explicit_activation_and_confirmed_transitions(self):
        source = {"maaTrialStrategy": {"enabled": True}}
        self.assertIsNone(trial.trial_config_from_source({}, source))
        node = {"attach": {"native_battle_trial_profile": trial.TRIAL_PROFILE}}
        config = trial.trial_config_from_source(node, source)
        strategy = trial.HellishTrialDecider(RuleDecider(), config, servant_lookup=dict)
        strategy.observe_phase(1)
        with self.assertRaises(trial.TrialStrategyError) as raised:
            strategy.observe_phase(2)
        self.assertEqual(raised.exception.code, "trial_phase_discontinuity")
        self.assertEqual(strategy.progress.phase, 1)
