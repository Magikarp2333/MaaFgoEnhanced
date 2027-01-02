"""Files shared by desktop packaging and MCP source-change detection.

The manifest is static. It neither imports business logic nor discovers local scripts at runtime.
"""
from types import MappingProxyType


CORE_FILES = (
    "__init__.py", "accounts.py", "android_session.py", "device.py", "inventory.py", "leases.py", "manifest.py",
    "paths.py", "registry.py", "run_policy.py", "runtime_state.py", "scheduler.py", "storage.py", "tasks.py",
)
FEATURE_FILES = MappingProxyType({
    "battle": (
        "__init__.py", "decision.py", "np.py", "repeat.py", "scoring.py", "settings.py", "strategy.py",
        "trial.py",
    ),
    "bbc": (
        "__init__.py", "battle.py", "connection.py", "conversion.py",
    ),
    "bond": (
        "__init__.py", "completion.py", "forecast.py", "matcher.py", "memory.py", "once.py", "options.py",
        "planner.py", "policy.py", "roster.py", "state.py",
    ),
    "box": (
        "__init__.py", "box_cn.json", "inventory.py", "observations.py", "readings.py", "stages.py",
        "tour.py",
    ),
    "enhancement": (
        "__init__.py", "expball.py", "servant.py", "growth_cn.json",
    ),
    "events": (
        "__init__.py", "entry.py", "finale.py", "flow.py", "guards.py", "inventory.py", "lottery.py",
        "plan.py",
    ),
    "farm": (
        "__init__.py", "current_quests_cn.json", "lottery.py", "quest_bond_cn.json", "quest_catalog.py",
        "quest_match.py", "quest_screen.py", "replay.py", "screen_limits.py", "search.py",
        "storm_pods.py", "storm_stock.py", "support_recovery.py", "team.py",
    ),
    "formation": (
        "__init__.py", "copies.py", "identity.py", "mystic.py", "planner.py",
    ),
    "jobs": (
        "__init__.py", "catalog.py", "native.py", "project.py", "tools.py",
    ),
    "navigation": (
        "__init__.py", "map.py", "ordeal.py",
    ),
    "rewards": (
        "__init__.py", "android_refills.py", "exchange.py", "giftbox.py", "refill.py", "tickets.py",
    ),
    "story": (
        "__init__.py", "interlude.py", "items.py", "navigation.py", "options.py", "policy.py", "seraph.py",
    ),
    "support": (
        "__init__.py", "criteria.py", "policy.py",
    ),
    "workshop": (
        "__init__.py", "drafts.py", "plan.py", "schema.py", "skill_catalog.py", "special_choices.py",
        "validation.py",
    ),
})

RUNTIME_FILES = (
    *(f"core/{name}" for name in CORE_FILES),
    "modules/__init__.py",
    *(f"modules/{feature}/{name}" for feature, files in FEATURE_FILES.items() for name in files),
)
