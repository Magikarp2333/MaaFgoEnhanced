"""Optional desktop integration test. Run from the project root with a local tools/laplace-kit.

    MAAFGO_TEST_SOURCE_BRIDGE=1 python -m unittest discover -s tests -p test_real_source_bridge.py -v

This downloads the pinned Chaldea source and constants, then public Atlas records.
Set MAAFGO_BRIDGE_SAMPLE to a new file (e.g. /tmp/job.json) to keep the successful
order-change request for Android. No profile, game connection or saved box is used.
"""
import json
import os
from pathlib import Path
import tempfile
import unittest


@unittest.skipUnless(os.environ.get("MAAFGO_TEST_SOURCE_BRIDGE") == "1",
                     "set MAAFGO_TEST_SOURCE_BRIDGE=1 to download, compile and replay Chaldea")
class RealSourceBridgeTests(unittest.TestCase):
    def test_download_compile_and_replay(self):
        from agent.battle_editor.farm import bridge, bridge_data, laplace
        from agent.battle_editor.farm.search import candidates
        from console.components import Components
        from tests.test_farm_search import ARC, CASTORIA, FOX, IBUKI, KALEIDOSCOPE, MORGAN, OBERON, PAINTING, member, roster

        class Recorder(laplace.Laplace):
            def _execute(self, request, data):
                reply = super()._execute(request, data)
                self.missing.extend(reply.get("missing_data") or [])
                self.job = dict(job_id=reply["job_id"], input_digest=reply["input_digest"], request=request, data=data)
                return reply

        with tempfile.TemporaryDirectory(prefix="enhanced-source-test-") as temp:
            root = Path(temp).resolve()
            components = Components(root)
            base = root / "config/Farm"
            self.assertEqual(components.base, base)
            components.handle({"action": "start", "kind": "bridge"})
            components.thread.join()
            status = components.handle({"action": "status"})
            self.assertEqual(status["job"]["state"], "done", status["job"]["message"])
            self.assertTrue(status["source"]["ready"] and status["bridge"]["ready"])

            hashes = bridge_data.install_sample(base)
            public = laplace.PublicData(root, offline=True)
            engine = Recorder(public)
            self.assertEqual(engine.bridge, bridge.destination(base))
            quest, _ = public.quest(93000003, 3, hashes[93000003])

            # Construct just the metadata needed for route selection from the public
            # sample. The editor's full catalog can include local inventory records.
            servants = [public.get("servant", sid) for sid in (ARC, IBUKI, MORGAN, FOX, CASTORIA, OBERON)]
            catalog = {
                "servants": [dict(id=s["id"], classKey=s["className"], cost=s["cost"]) for s in servants],
                "equips": [dict(id=eid, cost=public.get("equip", eid)["cost"]) for eid in (KALEIDOSCOPE, PAINTING)],
            }
            for hero, support in ((ARC, FOX), (IBUKI, CASTORIA), (MORGAN, FOX)):
                swap = hero == MORGAN
                if swap:
                    box = roster((hero, support, OBERON), support, ce=PAINTING)
                else:
                    box = roster((hero, support), support)
                    box["mysticCodes"] = {20: 10}
                plan = next(candidates(box, quest, catalog, {"attacker": hero}))
                party = [*plan["team"], member(200100), member(300100)]
                if len(party) < 6:
                    party.append(member(MORGAN))
                engine.missing = []
                trace = engine.verify(quest, party, plan["turns"], plan["mysticCodeId"], 10)
                self.assertEqual([step["wave"] for step in trace], [1, 2, 3])
                self.assertEqual([len(step["damage"]) for step in trace], [2, 2, 3])
                for step in trace:
                    self.assertEqual([np["slot"] for np in step["npBefore"]], [1])
                    self.assertGreaterEqual(step["npBefore"][0]["np"], 100)
                    for hit in step["damage"]:
                        self.assertEqual(hit["actor_slot"], 1)
                        self.assertGreater(hit["hp"], 0)
                        self.assertGreaterEqual(hit["damage"], hit["hp"])
                        self.assertEqual(hit["remaining_hp"], 0)
                    slots = [s["slot"] for s in step["after"]]
                    self.assertEqual(slots, [1, 2, 4 if swap and step["wave"] == 3 else 3])
                if hero == ARC:
                    # Without the starting charge the exact same actions must fail.
                    party[0].pop("equip1")
                    with self.assertRaises(laplace.Rejected):
                        engine.verify(quest, party, plan["turns"], plan["mysticCodeId"], 10)
                if swap:
                    # The host must resolve the simulator's missing skills offline
                    # and supply them in the successful follow-up request.
                    skills = {s["id"] for s in engine.job["data"]["base_skills"]}
                    self.assertEqual(skills, {966456, 966458})
                    self.assertEqual({int(url.rsplit("/", 1)[-1]) for url in engine.missing}, skills)
                    if output := os.environ.get("MAAFGO_BRIDGE_SAMPLE"):
                        with Path(output).open("x", encoding="utf8") as file:
                            json.dump(engine.job, file, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
