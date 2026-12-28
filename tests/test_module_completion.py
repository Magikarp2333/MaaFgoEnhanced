"""Bond settings, completion and memory checks without Maa or a player profile."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

from agent.modules.bond import completion, memory, options


class CompletionTests(unittest.TestCase):
    def test_rules_import_without_custom_actions_or_site_packages(self):
        code = """
import sys
sys.path.insert(0, sys.argv[1])
from modules.bond import completion, memory, options
assert options.flame_slots({}) == ()
assert not any(set(k.split(".")) & {"custom", "battle_editor", "maa", "numpy", "cv2"} for k in sys.modules)
"""
        agent = Path(__file__).resolve().parents[1] / "agent"
        result = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code, str(agent)],
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_mxu_names_and_ids_are_exact_ordered_and_unambiguous(self):
        index = options.candidate_index([{"id": 100, "aliases": [101], "name": "同名", "collection_no": 9},
                                         {"id": 200, "name": "同名", "name_jp": "ＢＢ"}])
        settings = {"bond_rotation_extra": "ＢＢ、 No.009 101 #100"}
        self.assertEqual(options.manual_candidates(settings, lambda: index), [200, 100])
        with self.assertRaisesRegex(ValueError, "多位"):
            options.manual_candidates({"bond_rotation_extra": "同名"}, lambda: index)

    def test_mxu_disabled_and_inherited_plans_skip_lookup_and_do_not_enable_flames(self):
        read = Mock(side_effect=AssertionError("unexpected lookup"))
        saved = {"maaBondRotation": {"enabled": False}}
        self.assertIs(options.resolve_rotation_plan({}, saved, read_manual=read), saved)
        self.assertIsNone(options.resolve_rotation_plan({"bond_rotation_mode": "off"}, None, read_manual=read))
        self.assertEqual(options.flame_slots({"bond_flame_slot_2": True}), ())
        with self.assertRaises(ValueError):
            options.flame_slots({"bond_flame_enabled": True, "bond_flame_slot_2": 1})

    def test_stable_legacy_key_expiry_and_eviction(self):
        expected = [{"kind": "LOCAL", "svt_id": 123}] + [{} for _ in range(5)]
        self.assertEqual(memory.build_task_key(expected, {"bond_base": 1200}),
                         "e359582d295786e557f47f3507d3fb7e53ccc2e938f872fbdcf7912b51ab036b")
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        document = {"schema_version": memory.SCHEMA_VERSION, "entries": {}}
        signature = memory.formation_signature(range(6), ["none"] * 6)
        memory.update_entries(document, "first", signature, now)
        entry = memory.validate_document(document)["entries"]["first"]
        self.assertIs(memory.active_signature(entry, now + timedelta(days=1)), signature)
        self.assertIsNone(memory.active_signature(entry, now - timedelta(seconds=1)))
        self.assertIsNone(memory.active_signature(entry, now + timedelta(days=1, seconds=1)))
        memory.update_entries(document, "second", signature, now + timedelta(seconds=5), limit=1)
        self.assertEqual(list(document["entries"]), ["second"])

    def test_only_eligible_candidates_need_a_template(self):
        candidates = {i: {"id": i, "class": "beast" if i < 6 else "ruler", "cost": 10,
                          "bond": {"tags": ["tag"]}, "rarity": 5} for i in range(1, 7)}
        templates = Mock(return_value=True)
        selected = completion.servant_candidates(
            candidates, 5, expected=[{"kind": "LOCAL", "svt_id": 1}],
            unspecified={1: {"id": 2}}, added={2: {"id": 3}}, unavailable={"4"},
            matches_class=lambda item: completion.matches_quest_class(item, "grand", "ex2"),
            templates=templates,
        )
        self.assertEqual(selected, [candidates[5]])
        templates.assert_called_once_with(5, for_list=True)
        self.assertEqual(completion.fillable_current_slots(completion.empty_expected(), 4), [0])

    def test_promoted_and_extra_turn_bindings_block_replacement(self):
        actor = NS(initial_slot=1, servant_id="44")
        extra = NS(skill_sequence=(), card_sequence=(NS(actor=actor),))
        turn = NS(extra_turns=(extra,), skill_sequence=(), card_sequence=())
        with self.assertRaisesRegex(ValueError, "第4号位需要换人"):
            completion.check_bound_actions(NS(turns=(turn,)), ("11", None, None, "44"), ((0, 3), ()), {4}, str)

    def test_partial_review_and_one_slot_copy_do_not_change_other_members(self):
        settings = {"replaceMax": True, "replaceNine": False}
        with self.assertRaises(ValueError):
            completion.pending_replacements(settings, {4: (10, True)}, {4: 4, 5: 5}, partial=False)
        self.assertEqual(completion.pending_replacements(settings, {4: (10, True)}, {4: 4, 5: 5}, partial=True), {4})
        plan = {"team": {"backupSvts": [4, 5, 6]}}
        proposal = {"team": {"backupSvts": [41, 51, 61]}}
        self.assertEqual(completion.replace_one(plan, proposal, 5)["team"]["backupSvts"], [4, 51, 6])
        self.assertEqual(plan["team"]["backupSvts"], [4, 5, 6])
