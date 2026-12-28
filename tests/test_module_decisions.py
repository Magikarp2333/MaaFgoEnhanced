"""Exercise domain decisions without starting Maa, loading an account or fetching game data."""
import ast
from copy import deepcopy
from graphlib import TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest

from agent.battle.core.enums import CardColor, PrimitiveKind, Scene
from agent.battle.core.models import BattlePlan, BattleState, CommandCard, Confidence, NpCard, TurnPlan
from agent.core.manifest import FEATURE_FILES, RUNTIME_FILES
from agent.modules import battle, events, farm, story
from agent.modules.battle import np as np_rules
from agent.modules.story import items, navigation


ROOT = Path(__file__).resolve().parents[1]


class ModuleBoundaries(unittest.TestCase):
    def test_declared_files_cover_rules_and_services_exactly_once(self):
        base = ROOT / "agent"
        actual = {p.relative_to(base).as_posix()
                  for directory in ("core", "modules")
                  for p in (base / directory).rglob("*")
                  if p.is_file() and p.suffix in {".py", ".json"}}
        self.assertCountEqual(RUNTIME_FILES, actual)

    def test_feature_dependencies_are_acyclic_including_deferred_imports(self):
        graph = {feature: set() for feature in FEATURE_FILES}
        for name in RUNTIME_FILES:
            if not name.endswith(".py"):
                continue
            path = Path(name)
            package = ".".join(("agent", *path.parent.parts))
            tree = ast.parse((ROOT / "agent" / path).read_text("utf-8-sig"), filename=name)
            imports = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imports.update(item.name for item in node.names)
                elif isinstance(node, ast.ImportFrom):
                    source = resolve_name("." * node.level + (node.module or ""), package)
                    imports.update(f"{source}.{item.name}" for item in node.names)
            for dependency in imports:
                target = dependency.removeprefix("agent.")
                self.assertFalse(target.startswith(("battle_editor.", "custom.", "maa.", "battle.runtime.",
                                                    "battle.perception.")), (name, target))
                if path.parts[0] == "core":
                    self.assertFalse(target.startswith(("modules.", "battle.")), (name, target))
                elif target.startswith("modules.") and len(path.parts) > 2:
                    other = target.split(".")[1]
                    self.assertIn(other, graph, (name, target))
                    if path.parts[1] != other:
                        graph[path.parts[1]].add(other)
        self.assertCountEqual(TopologicalSorter(graph).static_order(), FEATURE_FILES.keys())

    def test_all_modules_import_in_both_layouts_with_only_the_standard_library(self):
        probe = """
import importlib, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root))
original = sys.path.copy()
for source in sorted((root / sys.argv[2]).rglob("*.py")):
    name = ".".join(source.relative_to(root).with_suffix("").parts).removesuffix(".__init__")
    importlib.import_module(name)
assert original == sys.path
for name in sys.modules:
    assert not set(name.split(".")) & {
        "maa", "mfaalog", "custom", "runtime", "battle_editor", "cv2", "numpy", "onnxruntime"
    }, name
"""
        for root, directory in ((ROOT, "agent/modules"), (ROOT / "agent", "modules")):
            with self.subTest(directory=directory):
                subprocess.run([sys.executable, "-I", "-S", "-B", "-c", probe, str(root), directory],
                               check=True, timeout=20)


class BattleDecisions(unittest.TestCase):
    def test_fixed_np_order_and_no_duplicate_card(self):
        cards = tuple(CommandCard(slot, CardColor.ARTS, 1, Confidence(1)) for slot in range(1, 6))
        state = BattleState(Scene.COMMAND_SELECTION, Confidence(1), cards,
                            (NpCard(1, Confidence(1)), NpCard(2, Confidence(1))), ())
        strategy = battle.RuleDecider(plan=BattlePlan((TurnPlan(np_order=(2, 1)),)))
        picks = strategy.decide(state).picks
        self.assertEqual([p.slot for p in picks[:2]], [2, 1])
        self.assertEqual([p.kind for p in picks],
                         [PrimitiveKind.SELECT_NP, PrimitiveKind.SELECT_NP, PrimitiveKind.SELECT_CARD])

    def test_custom_strategy_can_opt_in_without_inheriting_native_decider(self):
        class Custom:
            decision_features = battle.DecisionFeatures(turn_plan=True, automatic_observation=True)

        class Derived(Custom):
            pass

        self.assertTrue(battle.features_for(Custom()).automatic_observation)
        self.assertTrue(battle.features_for(Derived()).turn_plan)
        self.assertFalse(battle.features_for(Derived()).automatic_observation)
        self.assertEqual(battle.features_for(object()), battle.DecisionFeatures())

    def test_np_owner_conflict_requires_reliable_evidence(self):
        roster = ("1", None, None)
        for confidence, conflict in ((0.65, False), (0.95, True)):
            card = NpCard(1, Confidence(1), owner_servant_id="2", owner_confidence=Confidence(confidence))
            state = BattleState(Scene.COMMAND_SELECTION, Confidence(1), (), (card,), ())
            expected, missing, mismatch = np_rules.inspect_required(
                state, (1,), roster, canonical=str,
                observed=lambda c: np_rules.owner_observed(c, roster, minimum=.8, canonical=str))
            self.assertEqual((expected, missing, mismatch), ({1: "1"}, {1}, conflict))


class StoryDecisions(unittest.TestCase):
    def test_item_protection_only_inherits_explicit_cn_opt_out(self):
        nodes = {}
        context = SimpleNamespace(get_node_data=nodes.get)
        self.assertFalse(items.tea_setting(context))
        self.assertEqual(items.story_item_override(context), {})
        nodes["资源包配置"] = {"attach": {"loaded_resource_package": "cn"}}
        self.assertEqual(items.story_item_override(context), {})
        nodes[items.CONFIG_NODE] = {"attach": {"use_teapot": False}}
        override = items.story_item_override(context)
        self.assertIs(override[items.POD_CONFIG_NODE]["attach"]["use_storm_pod"], False)
        for name in ("进本-限制编队直接开战", "进本-限制编队确认开始"):
            self.assertEqual(override[name], {"next": ["风暴罐-限制编队未核实"], "on_error": []})
        nodes[items.POD_CONFIG_NODE] = {"attach": {"use_storm_pod": "skip"}}
        self.assertEqual(items.story_item_override(context), {})
        nodes[items.POD_CONFIG_NODE]["attach"]["use_storm_pod"] = True
        with self.assertRaises(ValueError):
            items.story_item_override(context)

    def test_gate_recognition_prefers_best_result_and_rejects_malformed_detail(self):
        result = SimpleNamespace(detail={"row": 2}, best_result=SimpleNamespace(detail='{"row": 1}'))
        self.assertEqual(navigation.recognition_detail(result), {"row": 1})
        result.best_result = None
        self.assertEqual(navigation.recognition_detail(result), {"row": 2})
        result.detail = "[]"
        self.assertEqual(navigation.recognition_detail(result), {})
        result.detail = "{"
        with self.assertRaises(ValueError):
            navigation.recognition_detail(result)

    def test_map_route_and_cycles(self):
        start = "巡-初始化左滑"
        node = {"action": {"type": "Swipe"}, "repeat": 2, "next": ["巡-找到目标", {"name": "巡-未找到"}]}
        self.assertEqual(list(navigation.map_route({start: node}.get)), [start, start])
        node["next"] = [start]
        with self.assertRaisesRegex(ValueError, "循环"):
            list(navigation.map_route({start: node}.get))

    def test_retreat_requires_unambiguous_evidence_and_remaining_budget(self):
        hits = {"战斗失败_不回主界面": object(), "主线-灵脉石确认": object()}
        with self.assertRaisesRegex(story.StoryStopped, "确认框"):
            story.retry_target("native", True, False, 0, 2, hits.get)
        with self.assertRaisesRegex(story.StoryStopped, "不足"):
            story.retry_target("native", True, True, 0, 2, hits.get)
        hits.pop("主线-灵脉石确认")
        hits["主线-灵脉石不足"] = True
        self.assertIs(story.retry_target("native", True, True, 1, 2, hits.get), hits["战斗失败_不回主界面"])
        with self.assertRaisesRegex(story.StoryStopped, "已战败重进"):
            story.retry_target("native", True, True, 2, 2, hits.get)

    def test_notice_is_distinct_from_start_and_only_closes_once(self):
        key = "主线-迪拜观光通知关闭"
        visible = {"主线-迪拜通知底板": True, "主线-迪拜地图标题": True, "主线-迪拜战前编队提示": True}
        self.assertIsNone(navigation.dubai_notice(visible.get, None))
        visible.update({"主线-迪拜观光通知正文": True, "主线-迪拜通知单按钮": True,
                        key: SimpleNamespace(box=(610, 545, 40, 20), all_results=(1,))})
        self.assertEqual(navigation.dubai_notice(visible.get, None)[0], key)
        with self.assertRaisesRegex(story.StoryStopped, "重复操作"):
            navigation.dubai_notice(visible.get, key)

    def test_gate_defaults_are_isolated_and_invalid_retries_rejected(self):
        story.gate_defaults()["主线-配置"]["attach"]["use_spirit_stone"] = True
        self.assertFalse(story.gate_defaults()["主线-配置"]["attach"]["use_spirit_stone"])
        with self.assertRaises(ValueError):
            story.StoryOptions.parse({"retry_without_spirit_stone": True, "defeat_retry_limit": True})


class EventDecisions(unittest.TestCase):
    def test_dig_only_advances_on_confirmation(self):
        flow = events.EventState("mine", {"limit": 1, "items": ["bone"]})
        hit = {"board": (1, 2)}.get
        step = flow.next_step(hit, lambda: (23, 45))
        self.assertEqual(step, events.Step("tile", (23, 45)))
        self.assertEqual(flow.completed, 0)
        flow.advance(step)
        self.assertIsNone(flow.next_step(hit, lambda: (23, 45)))
        flow.advance(flow.next_step({"result": (4, 5)}.get, lambda: None))
        self.assertEqual(flow.next_step(hit, lambda: None), events.Step("limit", terminal=True))

    def test_stop_evidence_preempts_clickable_icons(self):
        flow = events.EventState("chocolate", {"limit": 3})
        self.assertEqual(flow.next_step({"female": (1, 1), "full": (2, 2)}.get, lambda: None),
                         events.Step("full", terminal=True))


class FarmDecisions(unittest.TestCase):
    def test_one_wave_candidate_uses_injected_data_and_single_copy(self):
        def member(sid):
            return {"svtId": sid, "lv": 1, "tdLv": 1, "skillLvs": [0] * 3, "appendLvs": [0] * 5,
                    "limitCount": 0}

        box = {"servants": {1: member(1), 2: member(2)}, "supports": [member(2)],
               "equips": {8: {"id": 8, "lv": 1, "limitBreak": True}}, "mysticCodes": {20: 1}}
        catalog = {"servants": [{"id": sid, "classKey": "saber", "cost": 5} for sid in (1, 2)],
                   "equips": [{"id": 8, "cost": 3}]}
        data = farm.SearchData(
            servant_data=lambda sid: {"np": {"id": 1}, "npVariants": [
                {"id": 1, "cardType": 2, "npType": "aoe" if sid == 1 else None}]},
            planner_data=lambda: {"servants": {}}, battle_formula=lambda: {"classRelation": {}},
            equip_filters=lambda: {"equips": {"8": {"mlb": {"initialNp": 100}}}},
            order_change_ids=frozenset({20}))
        quest = {"stages": [{"enemies": [{"hp": 100}]}]}
        original = deepcopy(box)
        routes = list(farm.candidates(box, quest, catalog, {"maxTrials": 1, "costLimit": 13}, data=data))
        self.assertEqual(len(routes), 1)
        self.assertEqual(routes[0]["turns"][0]["actions"][-1], {"kind": "np", "actor": 1})
        self.assertEqual(sum(bool(r.get("equip1")) for r in routes[0]["team"]), 1)
        self.assertFalse(list(farm.candidates(box, quest, catalog, {"costLimit": 12}, data=data)))
        self.assertEqual(box, original)

    def test_reject_unverified_support_and_random_replay(self):
        with self.assertRaises(farm.Rejected):
            farm.bind_member({"supports": []}, {"svtId": 1, "supportType": "friend"})
        with self.assertRaises(farm.Rejected):
            farm.inspect_effects([{"functions": [{"funcTargetType": "randomEnemy"}]}])
        with self.assertRaises(farm.Rejected):
            farm.turn_records([{"turn": 1, "actions": [{"kind": "skill"}]}])
