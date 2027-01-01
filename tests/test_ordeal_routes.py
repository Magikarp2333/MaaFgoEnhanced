"""CN chapter paths, installed map templates and stock-only Ordeal Call routing."""
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from agent.battle_editor.farm import routes
from agent.modules.farm import quest_catalog as catalog, quest_match


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "assets/resource/base"
BOUNTY = 94137201


class ChapterRoutesTests(unittest.TestCase):
    def test_shared_paths_and_punctuated_chapters_have_selectors_and_card_images(self):
        rows = routes.auto_catalog(ROOT)["stages"]
        self.assertEqual({s["section"] for s in rows},
                         {"主线 1", "主线 1.5", "主线 2", "奏章", "白纸化地球", "日常", "冠位"})
        self.assertTrue(all(s["chapterTitle"] and routes.stage_group(s)["section"] == s["section"] for s in rows))
        added = [s for s in rows if s["warId"] in (304, 308, 311)]
        self.assertEqual(Counter(s["warId"] for s in added), {304: 10, 308: 16, 311: 16})
        for stage in added:
            with self.subTest(stage=stage["name"]):
                self.assertTrue(stage["chapterTitle"].startswith({304: "2.4", 308: "2.6", 311: "2.7"}[stage["warId"]]))
                _, patches, select = routes.navigation(ROOT, stage)
                self.assertEqual(select, "关卡选择")
                case = patches[1]
                self.assertIn("米克特兰-导航" if stage["warId"] == 311 else "地图坐标导航", case)
                image = case[select]["template"]
                self.assertTrue(any((BASE.parent / layer / "image" / image).is_file() for layer in ("cn", "base")))

    def test_all_ordeal_cards_have_one_entry_and_no_refill_or_retry(self):
        source = json.loads((BASE / "pipeline/ordeal call.json").read_text("utf-8-sig"))
        rows = [s for s in routes.auto_catalog(ROOT)["stages"] if s["warId"] == 401]
        self.assertEqual(len(rows), 19)
        ordinary = routes.available(ROOT, routes.cn_day())
        for stage in rows:
            with self.subTest(stage=stage["name"]):
                self.assertNotIn(stage["questId"], ordinary)
                self.assertEqual((stage["kind"], stage["stormPods"], stage["ap"]), ("free", 1, 40))
                entry, patches, select = routes.navigation(ROOT, stage)
                self.assertEqual(patches[0][entry]["next"], "OrdealCall")
                self.assertEqual(select, "任务开始")
                nodes = source | patches[-1]
                name = "OrdealCall关卡导航"
                path = []
                while name != select:
                    self.assertNotIn(name, path)
                    path.append(name)
                    self.assertEqual(len(nodes[name]["next"]), 1)
                    name = nodes[name]["next"][0]
                card = path[-1]
                image = source[card]["recognition"]["param"]["template"]
                self.assertEqual(image, f"ordealcall/{path[1]}.png")
                self.assertTrue((BASE / "image" / image).is_file())
                for node in (card, select):
                    self.assertEqual((nodes[node]["max_hit"], nodes[node]["on_error"]), (1, []))
                self.assertEqual(nodes[select]["next"], ["OrdealCall-已到助战"])
                self.assertFalse(nodes["OrdealCall-已到助战"]["next"])

    def test_ambiguous_or_changed_ordeal_target_stops_before_navigation(self):
        stage = routes.ordeal_stages(ROOT, routes.cn_day())[BOUNTY]
        self.assertEqual(routes.stage_group(stage), {"section": "白纸化地球", "chapterTitle": "阿拉伯半岛"})
        for fields in (dict(stormPods=0), dict(stormPods=True), dict(ap=20), dict(questId=94137202),
                       dict(phase=2), dict(name="月光矿区"), dict(warId=402)):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                routes.navigation(ROOT, dict(stage, **fields))

    def test_newer_event_cache_does_not_hide_installed_ordeal_cards(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        doc = quest_match.read_index(quest_match.BUNDLED)
        event = next(r for r in doc["quests"] if r["kind"] == "event")
        path = catalog._cache(root)
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(dict(version=1, updated=doc["updated"] + 1, quests=[event])), "utf-8")
        result = catalog.resolve_current_quest(["赏金猎人数光年", "阿拉伯半岛", "AP40"], project_root=root)
        self.assertEqual((result["questId"], result["phase"], result["kind"], result["warId"]), (BOUNTY, 1, "free", 401))
        self.assertEqual((result["detail"], result["stormPods"], result["ap"]), ("白纸化地球 · 阿拉伯半岛", 1, 40))
        self.assertEqual(quest_match.match_bundled_quest(["赏金猎人数光年", "AP20"])["status"], "unknown")
        self.assertIn(event, catalog._local(root)["quests"])

    def test_release_projection_rejects_nonrepeatable_or_different_consumables(self):
        pod = dict(item=dict(id=49, type="stormpod"), amount=1)
        row = dict(id=BOUNTY, type="free", warId=401, name="赏金猎人数光年", phases=[1],
                   afterClear="repeatFirst", flags=["displayLoopmark"], openedAt=1, closedAt=4000000000,
                   consumeType="apAndItem", consume=40, consumeItem=[pod])
        invalid = [dict(consumeItem=[dict(pod, amount=2)]), dict(consumeItem=[pod, pod]), dict(isNpcOnly=True),
                   dict(consumeItem=[dict(pod, item=dict(id=48, type="item"))]), dict(flags=["raid"]),
                   dict(phases=[1, 2]), dict(phasesNoBattle=[1]), dict(consume=20), dict(flags=[])]
        quests = [row] + [dict(row, **change) for change in invalid]
        (accepted,) = catalog._ordeal_records(dict(id=401, spots=[dict(name="阿拉伯区域", quests=quests)]))
        self.assertEqual((accepted["questId"], accepted["stormPods"]), (BOUNTY, 1))
