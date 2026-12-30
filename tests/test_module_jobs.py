"""Headless task compilation and shared workshop contracts, with no local installation."""
from copy import deepcopy
from types import SimpleNamespace
import unittest

from agent.core.storage import ProjectError
from agent.modules.bond.forecast import forecast_bond
from agent.modules.jobs import native, project, tools
from agent.modules.jobs.catalog import CatalogRules
from agent.modules.workshop import drafts, schema, special_choices, validation


class ProjectRules(unittest.TestCase):
    def test_project_fields_keep_safe_defaults_and_hide_pipeline_internals(self):
        option = {"default_case": "gold", "cases": [{"name": "gold", "option": ["数量"],
                                                       "pipeline_override": {"node": {}}}]}
        self.assertEqual(project.option_field("吃苹果", option, available=True)["default"], "none")
        self.assertEqual(project.option_items(option), [{"name": "gold", "option": ["数量"]}])
        inputs = {"type": "input", "inputs": [{"name": "n", "default": "2", "internal": 1}]}
        self.assertEqual(project.option_field("数量", inputs, available=True)["default"], "2")
        self.assertEqual(project.option_items(inputs), [{"name": "n", "default": "2"}])
        inputs["inputs"].append({"name": "limit", "default": "3"})
        self.assertEqual(project.option_field("数量", inputs, available=True)["default"], {"n": "2", "limit": "3"})
        self.assertNotIn("default", project.option_field("数量", inputs, available=False, include_default=False))

    def test_mandatory_pods_must_be_budgeted_separately_from_ap(self):
        stage = {"ap": 40, "stormPods": 1}
        for kind in ("farm_rotate", "battle"):
            for cap in (None, 0, 1, 2, 999):
                job = native.JobSpec(kind, {}, count=2)
                native.configure_storm_budget(job, stage, {} if cap is None else {"maxStormPods": cap})
                self.assertEqual(bool(job.blockers), (cap or 0) < 2)
                self.assertEqual(job.policy["apRequired"], 80)
                self.assertEqual(job.policy["stormPodsRequired"], 2)
                risks = native.preview_risks(kind, job.policy, {})
                self.assertEqual([r["amount"] for r in risks if r["code"] == "storm"], [2])
            for cap in (False, True, -1, 1000, "1", 1.0):
                with self.assertRaises(ValueError):
                    native.configure_storm_budget(job, stage, {"maxStormPods": cap})
            with self.assertRaises(ValueError):
                native.configure_storm_budget(job, None, {"maxStormPods": 1})
            self.assertIn("maxStormPods", tools.job_forms()[kind]["fields"])
        self.assertNotIn("maxStormPods", tools.job_forms()["weekly"]["fields"])

    def compile_options(self, options, supplied):
        catalog = CatalogRules({"name": "test"}, [{"option": options}])
        step = project.ProjectStep("日常战斗", "entry")
        project.apply_options(step, {"option": ["吃苹果"]}, catalog, {}, supplied,
                              bind_team=self.fail, scan=self.fail, bind_file=self.fail)
        project.check_options(step, supplied)
        return step

    def test_default_disables_refills_and_rejects_inactive_fields(self):
        options = {"吃苹果": {"default_case": "gold", "cases": [
            {"name": "none"}, {"name": "gold", "option": ["数量"]}]},
            "数量": {"type": "input", "inputs": [{"name": "n", "pipeline_type": "int"}],
                   "pipeline_override": {"entry": {"attach": {"limit": "{n}"}}}}}
        self.assertEqual(self.compile_options(options, {}).options, {"吃苹果": "none"})
        with self.assertRaisesRegex(ValueError, "未启用"):
            self.compile_options(options, {"数量": "3"})
        step = self.compile_options(options, {"吃苹果": "gold", "数量": "3"})
        self.assertEqual(step.overrides, [{"entry": {"attach": {"limit": 3}}}])
        self.assertIn("apples", [risk["code"] for risk in step.risks])

    def test_active_cycle_is_bounded(self):
        case = {"name": "gold", "option": ["吃苹果"]}
        with self.assertRaisesRegex(ValueError, "嵌套过深"):
            self.compile_options({"吃苹果": {"cases": [case]}}, {"吃苹果": "gold"})

    def test_confirmations_only_cover_named_risks_and_never_clear_other_blocks(self):
        step = project.ProjectStep("日常战斗", "entry", options={"吃苹果": "colorful"})
        project.check_options(step, {})
        def preview(confirmed):
            job = native.JobSpec("project", {}, steps=[step])
            return project.summarize(job, {"confirmRisks": confirmed})

        self.assertEqual(preview([]).validation["requiredConfirmations"], ["apples", "quartz"])
        self.assertTrue(preview(["apples"]).blockers)
        with self.assertRaisesRegex(ValueError, "不一致"):
            preview(["apples", "quartz", "flame"])
        approved = preview(["quartz", "apples"])
        self.assertFalse(approved.blockers)
        result = approved.describe({}, configured=True, state={"status": "idle", "externalBusy": True},
                                   layer="cn", device="memory")
        self.assertFalse(result["canStart"])
        self.assertFalse(approved.blockers)
        self.assertEqual(approved.policy, {})

    def test_guarded_story_does_not_inherit_spending_options(self):
        job = native.JobSpec("story", {})
        native._guarded_quest(job, "cn", {"bondHandling": "check"})
        self.assertEqual(job.policy["refills"], {})
        self.assertFalse(job.override["主线-配置"]["attach"]["use_spirit_stone"])
        self.assertFalse(job.override["原生战斗-风暴罐配置"]["attach"]["use_storm_pod"])
        self.assertNotIn("formation", [r["code"] for r in native.preview_risks(job.kind, {}, job.battle_options)])

    def test_import_task_name_comes_from_host_but_scope_and_region_are_checked(self):
        job = native.JobSpec("inventory", {})
        for layer, scope in (("jp", "skills"), ("cn", "arbitrary")):
            with self.assertRaises(ValueError):
                native.configure_task(job, layer, {"importScope": scope}, [], has_project=False, import_task="scan")
        native.configure_task(job, "cn", {"importScope": "skills"}, [], has_project=False, import_task="scan")
        self.assertEqual(job.override, {"scan": {"attach": {"stage": "import_skills"}}})

    def test_tool_descriptions_are_independent_and_match_validation(self):
        def descriptors():
            return {row["name"]: row for row in tools.project_tools({}, {})}
        rows = descriptors()
        self.assertEqual(rows.keys(), tools.TOOLS.keys())
        rows["preview_job"]["inputSchema"]["required"].clear()
        self.assertEqual(descriptors()["preview_job"]["inputSchema"]["required"], ["kind"])
        self.assertFalse(rows["start_job"]["annotations"]["readOnlyHint"])
        for data in ({"questId": True, "phase": 3}, {"phase": 3},
                     {"questId": 1, "phase": 3, "override": {}}):
            with self.assertRaises(ValueError):
                tools.validate_arguments("farm_quest", data)


class WorkshopRules(unittest.TestCase):
    def test_schema_rejects_boolean_for_number(self):
        spec = schema.object_schema({"n": {"type": "integer"}})
        self.assertEqual(schema.parse_result('{"n":2}', spec), {"n": 2})
        with self.assertRaises(ProjectError):
            schema.parse_result('{"n":true}', spec)

    def test_edit_same_slot_retains_equipment_without_mutating_previous_preview(self):
        old = {"team": [{"slot": 2, "svtId": 17, "equipId": 5, "lv": 70}],
               "turns": [{"turn": 1}], "mysticCodeId": 20}
        saved = deepcopy(old)
        result = drafts.merge_plan(old, {"team": [{"slot": 2, "svtId": 17, "lv": 80}],
                                       "turns": [], "mysticCodeId": None, "unresolved": []})
        self.assertEqual(result["team"], [{**old["team"][0], "lv": 80}])
        self.assertEqual(old, saved)

    def test_battle_validation_preserves_input_and_checks_unknown_tactics(self):
        data = {"actions": [], "delegate": {"maaTactics": {"invalid": True}}}
        before = deepcopy(data)
        report = validation.validate_battle(data)
        self.assertEqual(data, before)
        self.assertIn("invalid_tactics", [issue["code"] for issue in report["issues"]])
        self.assertTrue(special_choices.special_skill_catalog()["groups"])

    def test_tea_and_new_level_fifteen_bonus_use_different_runs(self):
        profile = SimpleNamespace(canonical={}, servants={1: {"id": 1}, 2: {"id": 2}},
                                  owned_servants={}, _equipped=lambda *a: ())
        report = forecast_bond(profile, {"team": {"onFieldSvts": [{"svtId": 1}, {"svtId": 2}]}},
                               {"bondBase": 100, "runs": 2, "teaRuns": 1, "frontBonus": False,
                                "slots": {"1": {"remaining": 200, "to15": 200}}})
        self.assertEqual([r["bond15Percent"] for r in report["segments"]], [0, 25])
        self.assertEqual([r["effective"] for r in report["members"]], [200, 325])
        self.assertEqual(report["summary"]["overflow"], 125)
