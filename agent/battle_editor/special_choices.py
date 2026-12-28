"""Compatibility exports for modules.workshop.special_choices."""
if __package__ and __package__.endswith(".battle_editor"):
    from ..modules.workshop.special_choices import (
        SPECIAL_SKILL_GROUPS, match_special_skill, special_skill_catalog
    )
else:
    from modules.workshop.special_choices import (
        SPECIAL_SKILL_GROUPS, match_special_skill, special_skill_catalog
    )
