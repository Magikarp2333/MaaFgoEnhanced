"""Public boundaries for the shared services, without a game or desktop installation."""
import ast
from pathlib import Path
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import Mock

from agent.core import inventory, tasks
from agent.core.scheduler import PlanExpired, TaskQueue, Ticket
from agent.core.storage import ProjectError


ROOT = Path(__file__).resolve().parents[1]


class SharedContracts(unittest.TestCase):
    def test_core_never_imports_a_host_or_feature(self):
        # Include deferred imports. Only registry.register_agent_modules loads action entry points.
        for source in (ROOT / "agent/core").glob("*.py"):
            for node in ast.walk(ast.parse(source.read_text("utf8"))):
                if isinstance(node, ast.Import):
                    names = [entry.name for entry in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                else:
                    continue
                for name in names:
                    self.assertNotIn(name.removeprefix("agent.").split(".")[0],
                                     {"battle", "battle_editor", "custom", "modules", "maa", "cv2", "numpy"},
                                     f"{source.name}:{node.lineno}")

    def test_editor_free_box_and_bond_with_shared_task_state(self):
        program = """
import sys
sys.path[:0] = sys.argv[1:]
original = list(sys.path)
from agent.modules.box import observations, stages
from agent.modules import bond
from agent.core import accounts, inventory, device, storage
from agent.battle.runtime.bond_stop_state import bond_stops
from battle.runtime.bond_stop_state import bond_stops as native
from core import storage as native_storage, device as native_device
assert native is bond_stops
assert native_storage.ProjectError is storage.ProjectError
assert native_device.CaptureFailed is device.CaptureFailed
assert stages.plan_steps(stages.stage_for('skills')) == ('skills',)
assert observations.enrich("servants", 100100, {"cap": 90})["limitCount"] == 4
assert bond.canonical_id(1002100) == 1002000
assert not any(set(name.split(".")) & {"battle_editor", "custom", "maa"} for name in sys.modules)
assert original == sys.path
"""
        subprocess.run([sys.executable, "-I", "-S", "-B", "-c", program, str(ROOT), str(ROOT / "agent")],
                       check=True, timeout=15)

    def test_numeric_records_reject_duplicates_and_keep_partial_inventory_semantics(self):
        snapshot = {"kind": "servants", "count": 1, "schema_version": 1, "scan_complete": True,
                    "catalog_complete": False, "region": "CN", "servants": [{"id": "42"}]}
        status, rows = inventory.inventory_document_status(snapshot, "servants")
        self.assertEqual(list(rows), [42])
        self.assertFalse(status["catalogComplete"])
        with self.assertRaises(ValueError):
            inventory.inventory_rows(snapshot, "servants", region="JP")
        for bad in ({"count": True}, {"count": 2, "servants": [{"id": 42}, {"id": "42"}]},
                    {"servants": [{"id": False}]}, {"scan_complete": False}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                inventory.inventory_rows({**snapshot, **bad}, "servants")
        self.assertEqual(inventory.scan_ids({**snapshot, "count": "1"}, "servants", "servants"), {"42"})

    def test_task_risk_belongs_to_name(self):
        self.assertEqual(tasks.TASK_RISKS["自动推主线（beta）"], tasks.BATTLE)
        self.assertEqual(tasks.TASK_RISKS["国服Box练度扫描"], tasks.INVENTORY)
        self.assertIn(tasks.TASK_RISKS["每日1石"][0], tasks.SENSITIVE)
        self.assertIsNone(tasks.TASK_RISKS["返回主界面"])
        with self.assertRaises(TypeError):
            tasks.TASK_RISKS["每日1石"] = None


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.workers = {"a": Mock(), "b": Mock()}
        self.events = []
        self.queue = TaskQueue(self.workers, 1, closing=threading.Event(),
                               record=lambda ticket: self.events.append(ticket.public()))

    def test_unknown_launch_keeps_instance_and_capacity_without_replay(self):
        self.workers["a"].call.side_effect = OSError("lost response")
        first = Ticket("a", "battle", "plan-a", time.monotonic() + 60)
        second = Ticket("b", "battle", "plan-b", time.monotonic() + 60)
        consume = Mock()
        self.queue.submit(first, queued=True, consume=consume)
        self.queue.submit(second, queued=True)
        self.queue.tick()
        self.queue.tick()
        consume.assert_called_once_with(first)
        self.assertEqual(first.state, "unknown")
        self.assertIsNone(first.plan_id)
        self.assertEqual([call.args[0] for call in self.workers["a"].call.call_args_list], ["start_job", "status"])
        self.workers["b"].call.assert_not_called()
        self.assertTrue(all("planId" not in event for event in self.events))

    def test_expiry_cancellation_and_refused_receipt_never_launch(self):
        consume = Mock()
        ticket = Ticket("a", "battle", "plan", 0)
        with self.assertRaises(PlanExpired):
            self.queue.submit(ticket, consume=consume)
        consume.assert_not_called()
        ticket.expires = time.monotonic() + 60
        with self.assertRaises(ProjectError):
            self.queue.submit(ticket, consume=Mock(side_effect=ProjectError("busy", "busy")))
        self.queue.submit(ticket, queued=True)
        self.assertEqual(self.queue.cancel("a", ticket.ticket_id)["status"], "cancelled")
        with self.assertRaises(ValueError):
            self.queue.submit(ticket)
        self.workers["a"].call.assert_not_called()
