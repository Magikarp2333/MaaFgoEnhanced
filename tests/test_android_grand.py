"""Offline replay of a desktop-generated fixed Grand job in a filtered Android PI."""
import json
import os
from pathlib import Path
from shutil import copyfile
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tools"), str(ROOT / "agent")]
from android_grand_fixture import ACCOUNT, desktop_plan, mobile_plan
from android_grand import prepare_grand_runtime
from prepare_android import copy_agent
from battle_editor.box_accounts import bind
from battle_editor.farm.mobile import FIELD, _pack, _unpack, export_grand
from battle_editor.storage import EditorError
from battle_editor.weekly_progress import record
from battle_editor.farm.android_grand import check_android_saved, prepare_grand


class AndroidGrandTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.name = "测试枪冠_0b01.json"
        self.path = self.root / "config/Battle" / self.name
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(mobile_plan())
        self.plan = json.loads(self.path.read_bytes())
        self.home, self.owner = bind(self.root, ACCOUNT)

    def test_isolated_android_distribution_has_all_required_data_and_overrides(self):
        copy_agent(ROOT / "agent", self.root / "agent")
        prepare_grand_runtime(ROOT, self.root)
        for path in ("agent/battle_editor/server.py", "agent/custom/battle_editor_action.py",
                     "agent/battle_editor/ai_team/compiler.py", "agent/battle_editor/data/ui"):
            self.assertFalse((self.root / path).exists())
        self.assertFalse((self.root / "agent/config").exists())
        self.assertIn("- options/**", (ROOT / "Android/profile.yaml").read_text("utf-8"))
        snippet = r"""
import sys
from pathlib import Path
root = Path.cwd()
sys.path[:0] = [str(root / 'agent'), str(root / 'agent/custom')]
import storm_exchange, storm_navigation
from battle_editor.farm.android_grand import prepare_grand, get_android_quest
from battle_editor.farm.routes import navigation
name = sys.argv[1]
plan = prepare_grand(root, name, 39, limit=30, apples={'blue': 2, 'copper': 10})
stage = plan.snapshot['stormExchange']['stage']
assert plan.snapshot['policy'] is None
assert plan.snapshot['androidApples'] == plan.snapshot['limits']['refills'] == {'blue': 2, 'copper': 10}
assert plan.policy['maxManaPrisms'] == 300
assert plan.policy['maxStormPods'] == plan.policy['stormPodsRequired'] == 39
assert not plan.policy['recovery'] and not plan.policy['seals'] and not plan.policy['flameLimits']
assert plan.validation['grandBondForecast']
assert get_android_quest(root, name, stage)['id'] == 94146801
assert navigation(root, stage)[0] == '冠位戴冠战-开始'
nodes = plan.override
for key in ('Chaldea助战action', '执行自动编队'):
    attach = nodes[key]['attach']
    assert attach['farm_grand'] and attach['farm_strict']
    assert attach['chaldea_import_source'] == name
assert nodes['原生战斗-风暴罐配置']['attach']['grand_entry_pod']
assert not nodes['原生战斗-风暴罐配置']['attach']['use_storm_pod']
assert nodes['结算-羁绊满停止']['enabled']
assert nodes[plan.entry]['attach']['storm_exchange'] == 30
assert nodes[plan.entry]['action']['param']['custom_action_param']['farm_strict']
assert not (root / 'config/Tactics/projects' / name).exists()
# Exercise the actual lazy imports from both strict and ordinary formation.
from types import SimpleNamespace
from battle.runtime.run_policy import ACTIVE, RunPolicy
from battle.perception.formation_training import level_proves_ascension
from chaldea import fetch_share_data
from formation_action import AutoFormationFromChaldea
data, _, _ = fetch_share_data(name, allow_network=False)
action = AutoFormationFromChaldea()
action.context = SimpleNamespace(get_task_job=lambda: SimpleNamespace(job_id=456))
action.farm_strict = action.farm_grand = True
action.expected = action._build_expected(data)
assert action._ascension_limits(300400) is None
ACTIVE[456] = RunPolicy(project=root / 'config/Battle' / name, digest=plan.hash)
action._load_android_limits(name, data)
for member in action.expected:
    if member['kind'] == 'LOCAL':
        lv, stage, _ = member['copy_spec']
        assert level_proves_ascension(action._ascension_limits(member['svt_id']), lv, stage)
assert not (root / 'config/Farm/public').exists()
action._release_run_images()
assert action._ascension_limits(300400) is None
action.farm_strict = action.farm_grand = False
assert action._ascension_limits(300400) == {'lvMax': 90}
assert action._ascension_limits(800100) is None
del ACTIVE[456]
again = prepare_grand(root, name, 2, max_pods=2)
assert 'stormExchange' not in again.snapshot
assert not again.snapshot['limits']['refills']
assert again.snapshot['policy'] is None
"""
        replay = subprocess.run([sys.executable, "-I", "-B", "-c", snippet, self.name], cwd=self.root,
                                capture_output=True, text=True, env=dict(os.environ, MAAFGO_PLATFORM="android"))
        self.assertEqual(replay.returncode, 0, replay.stderr)
        self.assertFalse((self.home / "config/Farm/CN/box.json").exists())

    def test_build_rejects_an_incomplete_fixed_party_runtime(self):
        with self.assertRaisesRegex(ValueError, "缺少安卓版冠位运行文件"):
            prepare_grand_runtime(ROOT, self.root)

    def test_preexisting_local_apple_cap_can_only_be_reduced(self):
        from battle_editor.storage import BattleStorage
        from battle_editor.farm import android_grand
        from android_grand_fixture import flow

        settings = self.root / "config/Tactics/projects" / self.name
        settings.parent.mkdir(parents=True)
        sha = BattleStorage(self.root).read_battle(self.name)["hash"]
        saved = {"sha256": sha, "refills": {"gold": 2, "colorful": 3}, "seals": 2}
        settings.write_text(json.dumps(saved), encoding="utf-8")
        (self.root / "options").mkdir()
        for key in ("Chaldea导入手动输入", "原生自动战斗助战方式"):
            copyfile(ROOT / f"assets/options/{key}.json", self.root / f"options/{key}.json")
        with patch.object(android_grand, "build_catalog", return_value=flow.build_catalog(ROOT)):
            plan = prepare_grand(self.root, self.name, 1, apples={"gold": 1}, max_pods=1)
            self.assertEqual(plan.policy["refills"], {"gold": 1})
            self.assertEqual(plan.policy["seals"], 0)
            self.assertEqual(plan.snapshot["policy"], saved)
            self.assertNotIn("androidApples", plan.snapshot)
            with self.assertRaisesRegex(ValueError, "超出本机额度"):
                prepare_grand(self.root, self.name, 1, apples={"gold": 3}, max_pods=1)
        self.assertEqual(json.loads(settings.read_bytes()), saved)

    def test_export_is_bound_and_contains_no_nonparty_cards_or_permissions(self):
        bundle = _unpack(self.plan[FIELD])
        self.assertNotIn(ACCOUNT, json.dumps(bundle))
        self.assertEqual(set(bundle), {"owner", "quest", "growth", "box", "limits"})
        self.assertEqual(sum(bool(card) for card in bundle["box"]["servants"].values()), 5)
        self.assertEqual(set(bundle["limits"]), {"300400", "303000", "304800", "303500", "304000"})
        self.assertEqual(bundle["limits"]["300400"][4], {"limitCount": 4, "lvMax": 90})
        self.assertNotIn("refills", json.dumps(bundle))
        with desktop_plan() as (root, name, digest):
            with self.assertRaisesRegex(ValueError, "版本"):
                export_grand(root, name, "stale")
            bind(root, "000012345678")
            with self.assertRaises((ValueError, EditorError)):
                export_grand(root, name, digest)

    def test_formation_rejects_conflicting_local_table_or_other_job(self):
        from battle_editor.farm.android_grand import get_android_limits
        from core.run_policy import RunPolicy
        with self.assertRaisesRegex(ValueError, "编队时"):
            get_android_limits(self.root, self.name, self.plan, RunPolicy(project=self.path, digest="stale"))
        local = self.root / "config/Farm/public/CN/servant/300400.json"
        local.parent.mkdir(parents=True)
        rows = _unpack(self.plan[FIELD])["limits"]["300400"]
        rows[0]["lvMax"] -= 1
        original = json.dumps(dict(id=300400, limits=rows)).encode()
        local.write_bytes(original)
        with self.assertRaisesRegex(ValueError, "冲突"):
            check_android_saved(self.root, self.name, self.plan, 1)
        self.assertEqual(local.read_bytes(), original)

    def test_export_rejects_oversized_android_transfer_even_below_file_limit(self):
        import base64
        import random
        payload = base64.b64encode(random.Random(1234).randbytes(210000)).decode()
        with desktop_plan() as args, patch("battle_editor.farm.mobile._pack", return_value={"payload": payload}):
            with self.assertRaisesRegex(ValueError, "256 KiB"):
                export_grand(*args)

    def test_other_account_and_live_caps_override_exported_data(self):
        bind(self.root, "000012345678")
        with self.assertRaisesRegex(ValueError, "账号"):
            check_android_saved(self.root, self.name, self.plan, 1)
        bind(self.root, ACCOUNT)
        record(self.root, self.owner["tag"], caps=[300400])
        with self.assertRaisesRegex(EditorError, "满绊"):
            check_android_saved(self.root, self.name, self.plan, 1)

    def test_existing_phone_box_is_neither_replaced_nor_ignored(self):
        path = self.home / "config/Farm/CN/box.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        original = b'{"region":"CN","servants":[{"svtId":300400,"lv":1}]}'
        path.write_bytes(original)
        with self.assertRaisesRegex(EditorError, "BOX"):
            check_android_saved(self.root, self.name, self.plan, 1)
        self.assertEqual(path.read_bytes(), original)

    def test_tampered_document_or_capsule_is_rejected(self):
        for source in ("plan", "account", "party", "quest", "limits", "missing_table", "broken"):
            with self.subTest(source=source):
                doc = json.loads(mobile_plan())
                raw = _unpack(doc[FIELD])
                if source == "plan":
                    doc["team"]["name"] = "Changed"
                if source == "account":
                    raw["owner"] = "0" * 64
                if source == "party":
                    raw["box"]["servants"]["300400"]["lv"] = 1
                if source == "quest":
                    raw["quest"]["CN"]["consume"] = 1
                if source == "limits":
                    raw["limits"]["300400"][1]["lvMax"] = 50
                if source == "missing_table":
                    raw["limits"].pop("300400")
                doc[FIELD] = _pack(raw)
                if source == "broken":
                    doc[FIELD]["payload"] += "AAAA"
                self.path.write_text(json.dumps(doc), encoding="utf8")
                with self.assertRaises((EditorError, ValueError)):
                    check_android_saved(self.root, self.name, doc, 1)

    def test_arbitrary_inputs_cannot_authorize_apple_or_exchange(self):
        for apples in ({"colorful": 1}, {"gold": -1}, {"silver": 10000}, {"copper": True}):
            with self.subTest(apples=apples), self.assertRaises(ValueError):
                prepare_grand(self.root, self.name, 1, max_pods=1, apples=apples)
        for limit in (30, 0, True, "40", 41):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                prepare_grand(self.root, self.name, 49, limit=limit)
        with self.assertRaises(EditorError):
            prepare_grand(self.root, "../bad.json", 1, max_pods=1)


if __name__ == "__main__":
    unittest.main()
