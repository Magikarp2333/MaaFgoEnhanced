"""Full Android admission, desktop proof, policy snapshot and real repeat loop, with simulated game I/O."""
import base64
from collections import Counter
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ("tests", "agent", "agent/custom", "tools")]
from android_grand_fixture import ACCOUNT, mobile_plan
from android_grand import prepare_grand_runtime
from prepare_android import copy_agent
import android_grand_action as mobile
import auto_battle_repeat_action as repeat
import storm_exchange
from battle.runtime import progress
from box_friend import FriendCheck
from box_scan_action import ScanBox
from core import accounts, android_session
from modules.farm.storm_pods import Offer
from modules.rewards import android_refills
from storm_shop import PodShop


def encoded(raw):
    return "data=G" + base64.urlsafe_b64encode(gzip.compress(raw)).decode().rstrip("=")


class Phone:
    def __init__(self, name, raw):
        self.job = NS(job_id=421738)
        self.tasker = NS(stopping=False, controller=object())
        self.hits, self.receipts = Counter(), []
        self.options = dict(grand_mode="exchange", grand_plan=name, grand_payload=encoded(raw), storm_limit=30)
        self.nodes = {mobile.ENTRY: {"attach": self.options}, repeat._NODE_REPEAT: {"attach": {"battle_count": 2}},
                      "全局-苹果接续-执行": {"attach": {
                          "preferred": "custom", "android_limited": True,
                          "slot1": "gold", "slot2": "silver", "slot3": "blue", "slot4": "copper",
                          "limit_gold": 9, "limit_blue": 0, "limit_silver": 0, "limit_copper": 0}}}

    def clone(self):
        return self

    def get_node_data(self, name):
        return self.nodes.get(name, {})

    def override_pipeline(self, nodes):
        for key, value in nodes.items():
            self.nodes.setdefault(key, {}).update(value)
        return True

    def get_task_job(self):
        return self.job

    def clear_hit_count(self, node):
        self.hits.pop(node, None)
        return True

    def get_hit_count(self, node):
        return self.hits[node]

    def run_task(self, entry, pipeline_override):
        policy = repeat.run_policy.ACTIVE[self.job.job_id]
        if policy.battle in (1, 3, 12, 21, 30):
            policy.reserve("gold", policy.apples["gold"])
        self.receipts.append((policy.battle, policy.spent["gold"]))
        self.hits["连续出击_继续"] += 1
        progress.publish(battleResult="victory")
        return NS(entry=entry, status=NS(succeeded=True, failed=False))


class AndroidFixedPartyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        raw = mobile_plan()
        self.name = "枪冠_1234.json"
        self.ctx = Phone(self.name, raw)
        self.grant = dict(nonce=str(uuid4()), plan=self.name, limit=30, version=1,
                          sha256=hashlib.sha256(raw).hexdigest(), apples={"gold": 9})
        self.enterContext(patch.dict(os.environ, {"MAAFGO_PLATFORM": "android"}))
        self.addCleanup(android_refills.finish, self.ctx.job.job_id)
        for mod in (mobile, repeat, progress, storm_exchange):
            self.enterContext(patch.object(mod, "instance_root", return_value=self.root))
        for mod in (mobile, storm_exchange):
            self.enterContext(patch.object(mod, "resolve_resource_package", return_value="cn"))
        loader = repeat.run_policy.load_policy
        self.enterContext(patch.object(repeat.run_policy, "load_policy",
                                       side_effect=lambda param, root=self.root: loader(param, root)))
        self.enterContext(patch.object(repeat, "_configure_rotation", return_value=False))
        self.enterContext(patch.object(ScanBox, "_init_scale", self.scale))
        self.identify = self.enterContext(patch.object(FriendCheck, "identify", side_effect=self.account))
        self.report = self.enterContext(patch.object(mobile, "_report"))
        self.errors = self.enterContext(patch.object(mobile.mfaalog, "error"))
        self.stock = 2
        self.offer = Offer(30, 400)
        self.orders = []
        self.enterContext(patch.object(storm_exchange.GrandScreen, "home", autospec=True, side_effect=self.home))
        self.enterContext(patch.object(storm_exchange.GrandScreen, "stock", side_effect=lambda: self.stock))
        self.enterContext(patch.object(storm_exchange.GrandScreen, "enter", side_effect=self.enter))
        self.enterContext(patch.object(PodShop, "open", side_effect=lambda: self.offer))
        self.enterContext(patch.object(PodShop, "prepare"))
        self.enterContext(patch.object(PodShop, "confirm", side_effect=self.confirm))
        self.enterContext(patch.object(PodShop, "leave"))

    @staticmethod
    def scale(scanner):
        scanner.sx = scanner.sy = 1
        return True

    def account(self, **kwargs):
        return accounts.bind(self.root, ACCOUNT)

    def home(self, screen, completed):
        screen.verify()
        screen.affordable = 9
        return self.stock

    def confirm(self, offer, amount, day, before):
        before()
        self.assertEqual(self.stock, 0)
        self.orders.append(amount)
        self.stock = amount
        self.offer = offer.after(amount)
        return self.offer

    def enter(self, stock):
        self.assertEqual(stock, self.stock)
        self.stock = 0

    def authorize(self, **changes):
        os.environ["PI_MAAFGO_STORM_GRANT"] = json.dumps({**self.grant, **changes})

    def prepare_runtime(self):
        copy_agent(ROOT / "agent", self.root / "agent")
        prepare_grand_runtime(ROOT, self.root)

    def test_full_loop_keeps_apple_budget_and_consumes_one_launch_only(self):
        self.prepare_runtime()
        self.authorize()
        result = mobile._execute(self.ctx)
        self.assertTrue(result.success, self.errors.call_args_list)
        self.assertEqual(self.orders, [9, 9, 9, 3])
        self.assertEqual(self.ctx.receipts[-1], (32, 5))
        self.assertEqual(self.report.call_args.args[0]["stopReason"], "storm_depleted")
        self.assertEqual(self.report.call_args.args[0]["manaPrismsSpent"], 300)
        self.assertIsNone(accounts.current(self.root)[1])
        self.assertNotIn("MAAFGO_PROGRESS_DIR", os.environ)
        self.assertNotIn("PI_MAAFGO_STORM_GRANT", os.environ)
        self.authorize()
        with self.assertRaisesRegex(ValueError, "授权已使用"):
            mobile._execute(self.ctx)
        self.assertEqual(len(self.orders), 4)

    def test_no_approval_or_changed_approval_stops_before_account_check(self):
        for changes in (None, {"apples": {"gold": 10}}, {"limit": 40}, {"plan": "其他.json"},
                        {"sha256": "a" * 64}, {"nonce": "../unsafe"}):
            if changes is not None:
                self.authorize(**changes)
            with self.assertRaisesRegex(ValueError, "本次清罐确认"):
                mobile._execute(self.ctx)
        self.identify.assert_not_called()
        self.assertFalse(self.orders)

    def test_normal_fixed_run_never_exchanges(self):
        self.prepare_runtime()
        self.ctx.options.update(grand_mode="repeat", max_pods=2)
        with patch.object(mobile, "enter_fixed") as enter:
            result = mobile._execute(self.ctx)
        self.assertTrue(result.success, self.errors.call_args_list)
        self.assertEqual(self.ctx.receipts[-1], (2, 1))
        self.assertFalse(self.orders)
        enter.assert_called_once()
        self.assertIsNone(enter.call_args.args[1].storm_exchange)

    def test_import_is_bounded_and_never_overwrites_another_plan(self):
        target = self.root / "config/Battle" / self.name
        target.parent.mkdir(parents=True)
        target.write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "不一致"):
            mobile._execute(self.ctx)
        self.assertEqual(target.read_bytes(), b"{}")
        for source in (encoded(b"a" * (mobile._MAX_BYTES + 1)), encoded(b"test")[:-1], "data=Gbad"):
            with self.assertRaises(ValueError):
                mobile._payload(source)

    def test_batch_receipt_is_scoped_and_single_use(self):
        for count in (999, 201, 1):
            key = str(uuid4())
            os.environ["PI_MAAFGO_BATCH_ID"] = key
            android_session.acknowledge_batch(self.root, count)
            path = self.root / "log" / f"maafgo-batch-{key}.ok"
            self.assertEqual(path.read_bytes(), str(count).encode("ascii"))
            android_session.acknowledge_batch(self.root, 1)
            self.assertNotIn("PI_MAAFGO_BATCH_ID", os.environ)
        for count in (0, 1000, False):
            os.environ["PI_MAAFGO_BATCH_ID"] = str(uuid4())
            with self.assertRaises(ValueError):
                android_session.acknowledge_batch(self.root, count)
