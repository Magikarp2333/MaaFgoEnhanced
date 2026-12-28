"""Compatibility exports for modules.workshop.validation."""
if __package__ and __package__.endswith(".battle_editor"):
    from ..modules.workshop.validation import (
        ORDER_CHANGE_IDS, SELF_DEPARTURE_NPS, CHEN_GONG_ID, MAX_VALIDATION_ISSUES, MAX_ACTIONS,
        CARD_TYPES, DEFAULTS, card_color, _unspecified_friend, _identified_member, _has_support_filter,
        validate_battle, validate, match_special_skill
    )
else:
    from modules.workshop.validation import (
        ORDER_CHANGE_IDS, SELF_DEPARTURE_NPS, CHEN_GONG_ID, MAX_VALIDATION_ISSUES, MAX_ACTIONS,
        CARD_TYPES, DEFAULTS, card_color, _unspecified_friend, _identified_member, _has_support_filter,
        validate_battle, validate, match_special_skill
    )
