"""Identify unlimited box events from quest metadata, independent of locale.

Refresh from Chaldea public game data (snapshot 2026-12-21T21:19:38 UTC).
In events.*.json select events where any lottery has `limited` explicitly
false. Keep each event's warIds confirmed by wars.*.json (war.eventId ==
event.id). Two early events only have an event ID. Limited reruns have
different IDs even when their names are identical.
"""

_EVENT_WARS = {
    80016: (), 80028: (), 80035: (8091,), 80067: (8161,), 80084: (8188,),
    80087: (8196,), 80116: (8290,), 80223: (8313,), 80259: (8350,),
    80264: (8351,), 80301: (8356,), 80306: (8358,), 80328: (8364,),
    80347: (8365,), 80363: (8368, 8369, 8370, 8371, 8372), 80405: (8379,),
    80429: (8384,), 80455: (8387,), 80506: (8390,), 80549: (8397,),
    80586: (8408,), 80646: (8414,),
}
_WAR_EVENTS = {war: event for event, wars in _EVENT_WARS.items() for war in wars}


def is_lottery_quest(quest: dict) -> bool:
    """Accept a catalog row or quest phase. Require IDs to agree when both exist."""
    event, war = quest.get("eventId"), quest.get("warId")
    if war is None:
        return type(event) is int and event in _EVENT_WARS
    if type(war) is not int or war not in _WAR_EVENTS:
        return False
    return event is None or (type(event) is int and event == _WAR_EVENTS[war])
