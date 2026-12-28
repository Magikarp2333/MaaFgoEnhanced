"""同名从者的发牌约束。仅用于复核，永远不单独授予卡牌归属。"""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
import json
from pathlib import Path

from ..core.enums import CardColor


@lru_cache(maxsize=1)
def _decks():
    """按本地 Chaldea 的普通卡色编号读取。精简安装可以没有编辑器目录。"""
    path = Path(__file__).resolve().parents[2] / "battle_editor/data/catalog.json"
    colors = {1: CardColor.ARTS, 2: CardColor.BUSTER, 3: CardColor.QUICK}
    try:
        rows = json.loads(path.read_text("utf-8-sig"))["servants"]
        return {
            str(row["id"]): Counter(colors[c] for c in row["cards"])
            for row in rows if len(row.get("cards") or ()) == 5
            and all(type(c) is int and c in colors for c in row["cards"])
        }
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}


class CommandDeck:
    """一场战斗一份记录。只在攻击结算后扣除整手五张卡，预览、重拍和重选不扣。"""

    def __init__(self):
        self.reset()

    def reset(self):
        self._used = Counter()
        self._lineup = None
        self._next = None

    def _remaining(self, cards, front, order, settled):
        if len(front) != 3 or not all(front) or len(set(front)) != 2 or len(cards) != 5:
            return None
        decks = _decks()
        if any(sid not in decks for sid in front):
            return None
        remaining = Counter({(slot, color): n for slot, sid in enumerate(front, 1)
                             for color, n in decks[sid].items()})
        lineup = (tuple(front), tuple(order[:3]))
        if self._lineup == lineup and self._next == settled and settled % 3:
            remaining.subtract(self._used)
        else:
            self.reset()
        known = Counter()
        unknown = Counter()
        for card in cards:
            sid = card.owner_servant_id
            if (sid not in front or card.color is CardColor.UNKNOWN
                    or card.confidence.source not in ("composed_card", "card_fusion")
                    or not card.confidence.passes(.82)):
                return None
            slot = card.owner_slot
            if slot is None:
                unknown[sid, card.color] += 1
            elif slot in (1, 2, 3) and front[slot - 1] == sid:
                known[slot, card.color] += 1
            else:
                return None
        remaining.subtract(known)
        if any(n < 0 for n in remaining.values()):
            return None
        for (sid, color), count in unknown.items():
            if count > sum(remaining[i, color] for i, actor in enumerate(front, 1) if actor == sid):
                return None
        return lineup, remaining, known

    def hints(self, cards, front, order, settled):
        result = self._remaining(cards, front, order, settled)
        if result is None:
            self.reset()
            return {}
        _, remaining, _ = result
        hints = {}
        for card in cards:
            if card.owner_slot is not None or front.count(card.owner_servant_id) != 2:
                continue
            eligible = [slot for slot, sid in enumerate(front, 1)
                        if sid == card.owner_servant_id and remaining[slot, card.color] > 0]
            if len(eligible) == 1:
                hints[card.ui_slot] = eligible[0]
        return hints

    def settle(self, cards, front, order, settled):
        if (settled + 1) % 3 == 0 or any(c.owner_slot is None for c in cards):
            self.reset()
            return
        result = self._remaining(cards, front, order, settled)
        if result is None:
            self.reset()
            return
        self._lineup, _, known = result
        self._used.update(known)
        self._next = settled + 1
