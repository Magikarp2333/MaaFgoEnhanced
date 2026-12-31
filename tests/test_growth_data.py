"""Offline checks for the public growth tables and Domus Aurea conversion."""
import json
from pathlib import Path
import tempfile
import unittest

from tools import build_growth_data as growth


class GrowthExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = growth.OUTPUT.read_bytes()
        cls.db = json.loads(cls.raw)

    def test_sources_and_ids_match_the_bundled_indexes(self):
        db = self.db
        self.assertEqual(db["version"], 1)
        self.assertEqual(growth.encode(db), self.raw)
        for name, digest in growth.PINNED.items():
            self.assertEqual(db["sources"][name]["sha256"], digest)
        catalog = json.loads(growth.CATALOG.read_bytes())
        servants = {str(r["id"]): r["collectionNo"] for r in catalog["servants"]}
        self.assertGreaterEqual(len(db["servants"]), 449)
        self.assertEqual(len({s["no"] for s in db["servants"].values()}), len(db["servants"]))
        for sid, row in db["servants"].items():
            self.assertGreater(row["no"], 0)
            self.assertEqual(row["no"], servants[sid])
        self.assertEqual(db["equips"], {str(r["collectionNo"]): r["id"]
                                        for r in catalog["equips"] if r["collectionNo"] > 0})
        self.assertEqual(db["equips"].keys(), db["equipNames"].keys())
        self.assertTrue(all(db["equipNames"].values()))
        self.assertEqual(db["equipNames"]["191"], "星之王冠")
        self.assertEqual(db["mysticNames"]["1"], "魔术礼装·迦勒底")
        self.assertNotIn("1700100", db["servants"])  # Enemy-only Solomon.
        self.assertNotIn("600710", db["servants"])  # Hyde transformation.

    def test_material_references_and_step_ranges(self):
        db = self.db
        self.assertEqual(db["items"]["1"], "QP")
        self.assertEqual(db["fou"], {"fouHp3": 9570300, "fouAtk3": 9670300, "fouHp": 9570400,
                                    "fouAtk": 9670400, "fouHp5": 9570600, "fouAtk5": 9670600})
        self.assertTrue(all(db["items"][str(v)] for v in db["fou"].values()))
        coins = set()
        for sid, row in db["servants"].items():
            with self.subTest(sid=sid):
                coin = str(row["coin"])
                self.assertNotIn(coin, coins)
                coins.add(coin)
                self.assertEqual(len(row["ascension"]), 0 if sid == "800100" else 4)
                self.assertEqual(len(row["skill"]), 9)
                self.assertEqual(len(row["append"]), 10)
                self.assertEqual(row["append"][0], {coin: 120})
                levels = row["grailLevels"]
                self.assertEqual((levels[0], levels[-1]), (row["lvMax"], 120))
                self.assertEqual(len(row["grail"]), len(levels) - 1)
                self.assertEqual(levels, sorted(set(levels)))
                for level, cost in zip(levels[1:], row["grail"]):
                    self.assertEqual(cost.get(coin, 0), 30 if level > 100 else 0)
                self.assertEqual(len(row["bond"]), 6)
                costumes = [v["cost"] for v in row["costumes"].values()]
                for cost in row["ascension"] + row["skill"] + row["append"] + row["grail"] + row["bond"] + costumes:
                    for key, count in cost.items():
                        self.assertTrue(db["items"][key])
                        self.assertIs(type(count), int)
                        self.assertGreater(count, 0)

    def test_morgan_and_mash(self):
        row = self.db["servants"]["704000"]
        self.assertEqual((row["no"], row["name"], row["coin"]), (309, "摩根", 70400001))
        self.assertEqual(row["ascension"][0], {"1": 100000, "7007": 5})
        self.assertEqual(row["skill"][0], {"1": 200000, "6007": 5})
        self.assertEqual(row["skill"][-1], {"1": 20000000, "6999": 1})
        self.assertEqual(row["append"][4], {"1": 1600000, "6107": 12, "6525": 2})
        self.assertEqual(row["grail"][5], {"1": 15000000, "7999": 1, "70400001": 30})
        self.assertEqual(sum(cost["1000"] for cost in row["bond"][:5]), 5)
        self.assertEqual(row["bond"][5], {"1": 50000000, "1001": 1})
        self.assertIn("冬之女王", row["costumes"]["704030"]["name"])
        self.assertEqual(row["costumes"]["704030"]["cost"]["1"], 3000000)
        mash = self.db["servants"]["800100"]
        self.assertEqual(mash["grailLevels"][:3], [80, 85, 90])
        self.assertEqual(mash["grail"][:3], [{}, {}, {"7999": 1, "1": 6000000}])

    def test_drop_routes_use_open_cn_quests_and_order_by_ap_per_item(self):
        db = self.db
        index = json.loads(growth.QUESTS.read_bytes())
        self.assertEqual(db["sources"]["dropRegion"], "JP")
        self.assertGreater(db["domusVer"], 0)
        self.assertEqual(db["sources"]["questsUpdated"], index["updated"])
        quests = {q["questId"]: q for q in index["quests"]}
        self.assertGreaterEqual(len(db["drops"]), 96)
        kinds = set()
        for item, routes in db["drops"].items():
            self.assertIn(item, db["items"])
            self.assertEqual(len(routes), len({q["questId"] for q in routes}))
            costs = []
            for route in routes:
                source = quests[route["questId"]]
                kinds.add(route["kind"])
                self.assertLessEqual(source["openedAt"], index["updated"])
                self.assertGreaterEqual(source["closedAt"], 2145888000)
                for field in ("kind", "ap", "phase", "name", "spot", "chapter"):
                    self.assertEqual(route[field], source[field])
                self.assertGreater(route["runs"], 0)
                self.assertGreater(route["rate"], 0)
                costs.append(route["ap"] / route["rate"])
            self.assertEqual(costs, sorted(costs))
        self.assertEqual(kinds, {"free", "daily"})


class GrowthBuilderTests(unittest.TestCase):
    def test_sparse_percentages_and_unavailable_quests(self):
        base = dict(kind="free", ap=20, phase=3, name="测试", spot="地点", chapter="章节",
                    openedAt=10, closedAt=2145888000)
        variants = [{}, {"kind": "daily"}, {"openedAt": 101}, {"closedAt": 150},
                    {"kind": "event"}, {"ap": 10}, {}, {}]
        quests = [{**base, **v, "questId": i} for i, v in enumerate(variants)]
        domus = dict(questIds=list(range(8)), itemIds=[6503], apCosts=[20]*8, runs=[100]*6+[0, 100],
                     sparseMatrix={"0": {"0": 40.5, "1": 125, "2": 90, "3": 90, "4": 90,
                                         "5": 90, "6": 90, "7": 0}})
        drops = growth.drop_table(domus, {"quests": quests, "updated": 100}, {"6503": "英雄之证"})
        self.assertEqual([(q["questId"], q["rate"]) for q in drops["6503"]], [(1, 1.25), (0, 0.405)])

    def test_reject_missing_levels_or_inconsistent_sources(self):
        with self.assertRaises(ValueError):
            growth.steps({"1": {"items": [], "qp": 100}}, range(1, 3), {})
        with self.assertRaises(ValueError):
            growth.material_cost({"items": [{"item": {"id": 6503, "name": "变更"}, "amount": 5}],
                                  "qp": 100}, {"6503": "英雄之证"})
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "constData.json").write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "does not match"):
                growth.read_export("constData.json", Path(temp), {})


if __name__ == "__main__":
    unittest.main()
