from copy import deepcopy
from pathlib import Path
import json
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
from project_mcp import Backend, NativeRunner, EditorError


class RoundTripTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = Backend(ROOT, NativeRunner(ROOT))

    def setUp(self):
        self.original = json.loads((ROOT / "tests/fixtures/bbc/爱尔奎特_光狐_光狐.json").read_bytes())
        self.original["round1_turn0_skill"] = [
            ["Start", 1, [], ["np", [1, "≥", 80], [0, "≥", 0], [0, "≥", 0]]],
            [4, 1], ["Start", 0, []], [13, 3], ["End"], ["End"]]
        self.original["round1_turn0_condition"] = []
        self.data = self.api.call("import_bbc", {"config": self.original})["data"]
        self.rules = self.data["delegate"]["maaTactics"]

    def export(self):
        return self.api.call("export_bbc", {"data": self.data, "sourceConfig": self.original})

    def test_equivalent_bbc_retains_unknown_fields_and_exact_tokens(self):
        original = deepcopy(self.original)
        out = self.export()
        self.assertEqual(original, out["config"])
        self.assertTrue(out["roundTripVerified"])

    def test_nested_conditions_extra_actions_and_crit_threshold_round_trip(self):
        before = deepcopy(self.original)
        outer = self.rules["turns"][0]["blocks"][0]
        outer["when"]["np"][0][2] = 90
        inner = outer["steps"][1]
        inner["when"]["statuses"] = [[2, "sleep", False]]
        inner["when"]["cards"] = [
            {"slots": [[{"slot": 1, "color": "B", "minCrit": 80}], [{"kind": "np", "slot": 2}],
                       [{"color": c} for c in "BAQ"] + [{}]], "different": [False, True], "colorFirst": True}]
        self.rules["extra"][0]["blocks"] = [{"steps": [{"skill": 4, "target": 1}]}]
        result = self.export()
        self.assertEqual(before, self.original)
        self.assertEqual(result["config"]["round1_extraSkill"], [[4, 1]])
        row = result["config"]["round1_turn0_condition"][0]
        self.assertEqual(row["card1"]["criticalStar"], 8)
        self.assertEqual(self.api.call("import_bbc", {"config": result["config"]})["data"]["delegate"],
                         self.data["delegate"])

    def test_no_silent_loss_or_source_substitution(self):
        self.rules["turns"][0]["blocks"][0]["when"]["ready"] = [[1, "number", True]]
        with self.assertRaises(EditorError):
            self.export()
        self.original["server"] = "other"
        with self.assertRaises(EditorError) as err:
            self.export()
        self.assertEqual(err.exception.code, "source_mismatch")
