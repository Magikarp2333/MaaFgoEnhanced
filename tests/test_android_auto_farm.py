"""Standalone Android farming from a synthetic, privacy-projected login."""
from collections import Counter
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ("tests", "tools", "agent", "agent/custom")]

import prepare_android
import android_auto_farm as ui
import android_grand_action as mobile
import auto_battle_repeat_action as repeat
from android_grand import prepare_grand_runtime
from battle.runtime import progress
from battle_editor.farm import android_auto as auto
from battle_editor.farm.routes import navigation
from battle_editor.storage import digest
from box_friend import FriendCheck
from box_scan_action import ScanBox
from core import accounts
from test_android_fixed_party import Phone, encoded

CODE = "123456789012"
IDS = (2300500, 604200, 100100, 200100, 300100, 600100, 603800, 700500)


def sample():
    return dict(version=1, owner=accounts.identity(CODE), serverTime=1781234567, tables=dict(
        userSvt=[dict(id=n, svtId=sid, lv=90 if n <= 5 else 60, skillLv1=10, skillLv2=10,
                      skillLv3=10, limitCount=4, treasureDeviceLv1=1, adjustAtk=100, adjustHp=100)
                 for n, sid in enumerate(IDS, 1)],
        userSvtCollection=[dict(svtId=sid, friendshipRank=4, friendshipExceedCount=0) for sid in IDS],
        userEquip=[dict(equipId=210, lv=10)]))


class FarmingPhone(Phone):
    def __init__(self, settings):
        self.job = NS(job_id=35136)
        self.tasker = NS(stopping=False, controller=object())
        self.nodes = {ui.ENTRY: {"attach": settings}, repeat._NODE_REPEAT: {"attach": {"battle_count": 2}}}
        self.receipts = []
        self.hits = Counter()
        self.victory = True

    def run_task(self, entry, pipeline_override=None):
        if entry == "章节导航":
            self.hits["关卡选择"] += 1
        elif entry == "原生自动战斗调度":
            policy = repeat.run_policy.ACTIVE[self.job.job_id]
            assert not policy.apples and not policy.seals and not policy.recovery
            for name in ("执行自动编队", "Chaldea助战action"):
                assert self.nodes[name]["attach"]["farm_strict"]
                assert self.nodes[name]["attach"]["weekly_native"]
            self.receipts.append(policy.project)
            if self.victory:
                progress.publish(battleResult="victory")
        elif entry != "回主界面":
            raise AssertionError(entry)
        return NS(entry=entry, status=NS(succeeded=True, failed=False))


class AndroidAutoFarmTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.file = self.root / "config/Farm/Android"
        self.file.mkdir(parents=True)
        self.settings = dict(target="93000002", stage_label="爆炸中心地 · 4 AP", max_ap=8, cost_limit=117,
                             capture_ref=self.save(sample()))
        self.context = FarmingPhone(self.settings)
        self.enterContext(patch.dict(os.environ, {"MAAFGO_PLATFORM": "android"}))
        self.enterContext(patch("battle_editor.bond_optimizer.program_root", return_value=ROOT))
        self.enterContext(patch("battle_editor.catalog.program_root", return_value=ROOT))
        self.enterContext(patch("battle_editor.local_runner.program_root", return_value=ROOT))
        for mod in (mobile, repeat, progress):
            self.enterContext(patch.object(mod, "instance_root", return_value=self.root))
        self.enterContext(patch("chaldea.CACHE_DIR", str(self.root / "config/Battle")))
        loader = repeat.run_policy.load_policy
        self.enterContext(patch.object(repeat.run_policy, "load_policy", side_effect=lambda p: loader(p, self.root)))
        self.enterContext(patch.object(mobile, "resolve_resource_package", return_value="cn"))
        self.enterContext(patch.object(ScanBox, "_init_scale", self.scale))
        self.enterContext(patch.object(FriendCheck, "wait", return_value=True))
        self.identify = self.enterContext(patch.object(FriendCheck, "identify",
                                          side_effect=lambda **_: accounts.bind(self.root, CODE)))
        self.messages = self.enterContext(patch.object(mobile.mfaalog, "progress"))
        self.errors = self.enterContext(patch.object(repeat.mfaalog, "error"))

    @staticmethod
    def scale(scanner):
        scanner.sx = scanner.sy = 1.
        return True

    def save(self, doc):
        raw = json.dumps(doc).encode()
        key = digest(raw)
        (self.file / (key + ".json")).write_bytes(raw)
        return key

    def execute(self):
        path = self.file / (self.settings["capture_ref"] + ".json")
        if path.is_file():
            self.settings["capture_payload"] = encoded(path.read_bytes())
        return mobile.AndroidAutoFarm().run(self.context, NS(node_name=ui.ENTRY)).success

    def test_native_jobs_from_capture_verify_every_run_and_leave_no_temporary_plans(self):
        self.assertTrue(self.execute(), (self.messages.call_args_list, self.errors.call_args_list))
        self.assertEqual(len(self.context.receipts), 2)
        self.assertEqual(self.identify.call_count, 2)
        self.assertFalse(list((self.root / "config/Battle").glob("*.json")))
        self.assertFalse(accounts.current(self.root)[1])
        self.assertNotIn("MAAFGO_PROGRESS_DIR", os.environ)

    def test_missing_victory_never_retries_even_if_maa_reports_success(self):
        self.context.victory = False
        self.assertFalse(self.execute())
        self.assertEqual(len(self.context.receipts), 1, self.messages.call_args_list)

    def test_no_fallback_for_changed_snapshot_unknown_account_or_low_ap(self):
        self.settings["max_ap"] = 7
        self.assertFalse(self.execute())
        self.identify.assert_not_called()
        self.settings["max_ap"] = 8
        (self.file / (self.settings["capture_ref"] + ".json")).write_bytes(b"{}")
        self.assertFalse(self.execute())
        self.settings["capture_ref"] = self.save({**sample(), "owner": "a" * 64})
        self.assertFalse(self.execute())
        self.settings["capture_ref"] = "../../name"
        self.assertFalse(self.execute())
        self.assertFalse(self.context.receipts)

    def test_generated_targets_all_resolve_with_the_packaged_navigation_files(self):
        assets = ROOT / "assets"
        phone = prepare_android.adapt_interface(prepare_android.load_interface(assets), assets)
        task = next(t for t in phone["task"] if t["name"] == ui.ENTRY)
        self.assertEqual(task["resource"], ["B服(小米/应用宝服)"])
        self.assertNotIn("吃苹果", task["option"])
        prepare_android.copy_agent(ROOT / "agent", self.root / "agent")
        prepare_grand_runtime(ROOT, self.root)
        self.assertTrue((self.root / "agent/battle_editor/farm/android_auto.py").is_file())
        stages = []
        with patch("battle_editor.local_runner.program_root", return_value=self.root):
            for group in phone["option"][ui.TARGET]["cases"]:
                for case in phone["option"][group["option"][0]]["cases"]:
                    values = dict(case["pipeline_override"][ui.ENTRY]["attach"], max_ap=99, cost_limit=117)
                    day, stage, _ = auto.request(self.root, values, 1)
                    self.assertTrue(navigation(self.root, stage)[0])
                    stages.append(stage)
        self.assertEqual(sum("daily" in s for s in stages), 11)
        self.assertGreater(len(stages), 100)
