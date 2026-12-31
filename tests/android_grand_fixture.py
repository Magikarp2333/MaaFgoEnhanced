"""Simulated CN account and deterministic Grand replays, with real portable JSON."""
from contextlib import contextmanager
from functools import lru_cache
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "agent"), str(ROOT / "tools")]
import test_farm_flow as flow
from battle_editor.farm.mobile import export_grand

ACCOUNT = "123456789012"


@contextmanager
def desktop_plan():
    # Use the search suite's mocked Laplace result, never a connected account.
    case = flow.FarmFlowTests()
    case.catalog = flow.build_catalog(ROOT)
    try:
        case.setUp()
        engine, _ = case.mock_grand_lancer(active=True)
        quest, _ = engine.public.quest.return_value
        sample = case.root / "config/Farm/public/CN/quest/94146801_1.json"
        sample.parent.mkdir(parents=True)
        sample.write_text(json.dumps(quest), encoding="utf-8")
        flow.bind(case.root, ACCOUNT, adopt=True)
        key, state = case.search()
        case.assertEqual(state["status"], "ready", state)
        project = case.api.call("farm_prepare", key)["request"]
        # A real Laplace preflight caches these five CN servant samples.
        servants = sample.parent.parent / "servant"
        servants.mkdir(exist_ok=True)
        for sid, maximum in ((300400, 90), (303000, 80), (304800, 90), (303500, 80), (304000, 80)):
            limits = [dict(limitCount=i, lvMax=maximum - (4 - i) * 10, hpMax=5000) for i in range(5)]
            (servants / f"{sid}.json").write_text(json.dumps(dict(id=sid, limits=limits)), encoding="utf-8")
        yield case.root, project["name"], project["hash"]
        case.launch.assert_not_called()
    finally:
        case.doCleanups()


@lru_cache(maxsize=1)
def mobile_plan():
    with desktop_plan() as args:
        return export_grand(*args)
