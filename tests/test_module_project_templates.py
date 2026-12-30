"""Check the editor and native job preflight on temporary, offline projects."""
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from agent.battle_editor import local_runner, native_jobs, tactics_settings
from agent.battle_editor.storage import BattleStorage
from agent.core.run_policy import load_policy
from agent.modules.jobs.native import project_templates


class ProjectTemplatesTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.runner = SimpleNamespace(root=self.root, layer="cn", window=None)
        grand = {"svtId": 100100, "grandSvt": True, "maaVerifyGrand": True,
                 "equip1": {"id": 77}, "equip2": {"id": 88}}
        friend = {"svtId": 200200, "supportType": "friend", "maaFriendOnly": True, "maaTags": ["tag.png"]}
        self.data = {
            "team": {"onFieldSvts": [grand, None, None], "backupSvts": [friend, None, None]},
            "actions": [{"type": "attack", "attacks": []}],
            "delegate": {"maaTactics": {"waves": [1], "turns": [{
                "blocks": [{"when": {"statuses": [[1, "sleep", False]]}, "steps": [{"spell": "np", "target": 1}]}],
                "cards": [{"slots": [[{"code": "star"}], [{}], [{}]]}]}]}},
        }
        self.record = BattleStorage(self.root).save_battle("测试", self.data, create=True)
        self.policy = {"sha256": self.record["hash"], "seals": 1, "drops": {"ce5": 1},
                       "recovery": {"layer": "cn", "launcher": True, "frozenSeconds": 50}}
        path = self.root / "config/Tactics/projects" / self.record["name"]
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(self.policy), "utf-8")

    def job(self, **limits):
        args = {"kind": "battle", "options": {"limits": limits}, "fusion": {"cards": False}}
        with patch.object(native_jobs, "build_override", return_value=("entry", {})):
            return native_jobs.build_job(self.runner, args, self.record)

    def test_editor_and_native_check_the_same_templates(self):
        job = self.job()
        audit = tactics_settings.audit_templates(self.root, self.data, self.policy)
        self.assertEqual(job.icons, {"codes/star.png", "status/sleep.png", "grand/77.png", "grand/88.png",
                                     "support/friend.png", "support/tag.png", "drops/ce5.png",
                                     "recovery/cn-launcher.png", "recovery/cn-frozen.png"})
        self.assertEqual([item["path"] for item in audit["templates"]], sorted(job.icons))
        self.assertEqual(audit["blockers"], job.blockers)

    def test_only_relevant_assets_are_required_for_formation_and_events(self):
        self.assertEqual(project_templates("formation", self.data, {}, "jp"), ({"grand/77.png", "grand/88.png"}, []))
        for kind in ("tower", "ooku"):
            icons, blockers = project_templates(kind, self.data, {}, "cn")
            self.assertEqual(icons, {"codes/star.png", "status/sleep.png"})
            self.assertEqual(blockers, ["令咒动作需要国服和本机正额度，仅同关周回可用"])

    def test_invalid_project_is_not_walked_but_local_policy_is_checked(self):
        data = {"delegate": {"maaTactics": {"statuses": [None]}}}
        audit = tactics_settings.audit_templates(self.root, data, self.policy, "jp")
        self.assertIn("应用重启设置与所选区服不一致", audit["blockers"])
        self.assertEqual([item["path"] for item in audit["templates"]],
                         ["drops/ce5.png", "recovery/cn-frozen.png", "recovery/cn-launcher.png"])

    def test_restricted_snapshot_survives_failed_replacement(self):
        job = self.job(seals=0, disableRecovery=True)
        self.assertIn("令咒动作需要国服和本机正额度，仅同关周回可用", job.blockers)
        self.assertFalse(any(icon.startswith("recovery/") for icon in job.icons))
        folder = self.root / "progress"
        folder.mkdir()
        local_runner.write_policy(folder, job.snapshot)
        with patch("os.replace", side_effect=PermissionError), self.assertRaises(PermissionError):
            local_runner.write_policy(folder, self.job().snapshot)
        self.assertEqual(list(folder.iterdir()), [folder / "policy.json"])
        with patch.dict(os.environ, MAAFGO_PROGRESS_DIR=str(folder)):
            actual = load_policy({"chaldea_import_source": job.name}, self.root)
        self.assertEqual((actual.seals, actual.recovery), (0, {}))
