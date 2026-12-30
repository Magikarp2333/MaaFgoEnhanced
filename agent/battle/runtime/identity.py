"""Battle-local servant instances and positive support evidence.

A plan's 0-based initial slot is stable. A 1-based UI position is not.
Only positive badges move from one observation to another. Card ownership,
availability and the current portrait are always read from the current state.
"""
from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

import cv2

from ..core.enums import Scene
from ..data.servant_identity import canonical_servant_id
from ..perception.card_fusion import ncc, normalize, red_on_white
from ..perception.card_owner import default_command_card_roots
from ..perception.frame import normalize_frame
from ..perception.opening_preview import _badge_artwork, hud_support_slots


class IdentityConflict(Exception):
    """Interrupt both the main loop and nested tactical observations."""

    def __init__(self, reason, state):
        super().__init__(f"identity:{reason}")
        self.state = state


def support_badges(image, region, scene) -> tuple[int, ...]:
    """Read only a positive badge on a confirmed screen. No input or recapture."""
    if scene not in (Scene.MAIN_BATTLE, Scene.COMMAND_SELECTION):
        return ()
    try:
        frame = normalize_frame(image)
        if frame is None:
            return ()
        frame = normalize(frame)
        roots = tuple(map(str, default_command_card_roots()))
        if scene is Scene.MAIN_BATTLE:
            regions = (region,) if region in ("CN", "JP") else ("CN", "JP")
            return tuple(sorted({slot for server in regions for slot in hud_support_slots(frame, roots, server)}))
        if region != "CN":
            return ()
        # The right end of 助战 survives buff icons over the left half of
        # the NP label. Use the bundled CN HUD artwork, not an external pack.
        art = _badge_artwork(roots, region)
        if art is None or art.shape[:2] != (24, 84):
            return ()
        small = cv2.resize(art, (63, 18), interpolation=cv2.INTER_AREA)
        suffix = cv2.cvtColor(small[:, -30:], cv2.COLOR_BGR2GRAY)
        slots = []
        for column, center in enumerate((410, 640, 870), 1):
            patch = frame[79:157, center + 54:center + 102]
            score, (x, y) = ncc(cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY), suffix)
            if score >= .75 and red_on_white(patch[y:y + 18, x:x + 30]):
                slots.append(column)
        return tuple(slots)
    except (ValueError, TypeError, OSError, cv2.error):
        return ()


@dataclass(frozen=True)
class Member:
    key: str
    servant: str
    initial: int | None


class BattleIdentities:
    """One tracker per runtime. The runtime alone commits swaps and retirements."""

    def __init__(self, initial):
        self.battle_id = uuid4().hex
        self.initial = tuple(Member(f"{self.battle_id}:{i}", sid, i)
                             if (sid := canonical_servant_id(raw)) else None
                             for i, raw in enumerate(initial))
        self._observed = {}
        self._support = None
        self.guest_front = ()
        self._source = None
        self._observed_turn = None
        self.badges = ()
        self.unverified_slots = set()
        self.conflict = None
        self.pending = None

    def members(self, roster, order, retired):
        # A portrait learned without a matching initial record is a distinct
        # observation. Never assign a replacement to the departed actor's ID.
        result = []
        for pos, raw in enumerate(roster):
            i = order[pos]
            initial = self.initial[i]
            sid = canonical_servant_id(raw)
            if i in retired:
                member = initial if pos >= 3 else None
            elif not sid:
                member = None
            elif initial and initial.servant == sid:
                member = initial
            else:
                member = self._observed.get(i)
                if not member or member.servant != sid:
                    member = self._observed[i] = Member(uuid4().hex, sid, None)
            result.append(member)
        return tuple(result)

    def support_slot(self, members, roles):
        if self.conflict:
            return None
        slots = [slot for slot, member in enumerate(members[:3], 1)
                 if member and (member == self._support or roles.get(member.initial) is True)]
        return slots[0] if len(slots) == 1 else None

    def visual_support(self, member):
        return member is not None and member == self._support

    def observe(self, members, roles, badges, state, turn, *, planned=False, allow_guest_front=False):
        # Forget visual evidence if its bearer is no longer accounted for.
        self.badges = badges
        self.unverified_slots.clear()
        if self.conflict:
            return self.conflict
        if self._support not in members:
            self._support = self._source = self._observed_turn = None
        # 国服剧情可能锁定整个前排。主界面三枚角标同时命中才记录。
        # 直接接续时部分灵衣头像可能未知，仍保留 None，不凭角标绑定其技能或卡牌身份。
        front_ids = [m.servant for m in members[:3] if m]
        if (allow_guest_front and not self.guest_front and self._support is None
                and state.scene is Scene.MAIN_BATTLE and badges == (1, 2, 3)
                and (not roles or roles == {0: True, 1: True, 2: True})
                and not any(members[3:]) and len(set(front_ids)) == len(front_ids)):
            self.guest_front = members[:3]
            self._observed_turn = turn
        if self.guest_front:
            if (not allow_guest_front or any(members[3:])
                    or any(old and old != now for old, now in zip(self.guest_front, members))
                    or len(set(front_ids)) != len(front_ids)
                    or any(value is not True for value in roles.values())):
                self.conflict = "guest_front_changed"
            elif state.scene is Scene.MAIN_BATTLE and badges == (1, 2, 3):
                self.guest_front = members[:3]
        elif sum(roles.values()) > 1:
            self.conflict = "multiple_formation_supports"
        elif len(badges) > 1:
            self.conflict = "multiple_support_badges"
        elif badges:
            member = members[badges[0] - 1]
            if member:
                if (roles.get(member.initial) is False
                        or any(value and key != member.initial for key, value in roles.items())
                        or (self._support and member != self._support)):
                    self.conflict = "support_slot_conflict"
                else:
                    self._support = member
                    self._source = "hud_badge" if state.scene is Scene.MAIN_BATTLE else "np_badge"
                    self._observed_turn = turn
        if self.conflict or state.scene is not Scene.COMMAND_SELECTION:
            return self.conflict
        front = [m.servant for m in members[:3] if m]
        protect_roster = planned or roles or self._support or self.guest_front or len(set(front)) != len(front)
        for card in (*state.cards, *state.np_cards):
            slot = getattr(card, "owner_slot", None) or getattr(card, "servant_slot", None)
            if not slot or not card.owner_confidence.passes(.80):
                continue
            member = members[slot - 1]
            sid = canonical_servant_id(card.owner_servant_id)
            if member and sid and member.servant != sid:
                # In free battle an unverified, unique roster may be stale.
                # Keep the fresh hand playable but do not link it to old members.
                if not protect_roster:
                    self.unverified_slots.add(slot)
                    continue
                self.conflict = "card_owner_conflict"
                break
            marked = getattr(card, "owner_is_support", None)
            role, _ = self._role(member, roles)
            if role is not None and marked is not None and role != marked:
                self.conflict = "card_role_conflict"
                break
        return self.conflict

    def _role(self, member, roles):
        if not member or self.conflict:
            return None, None
        if member == self._support:
            return True, self._source
        if member.initial in roles:
            return roles[member.initial], "formation"
        if member in self.guest_front:
            return True, "hud_badge"
        if self._support:
            return False, "other_support_confirmed"
        return None, None

    def snapshot(self, members, roles, order, retired, state, *, empty=()):
        rows = []
        for slot, member in enumerate(members, 1):
            inactive = order[slot - 1] in retired
            role, source = self._role(member, roles)
            if inactive:
                status = "retired"
            elif slot == self.pending:
                member = role = source = None
                status = "pending_replacement"
            elif slot in self.unverified_slots:
                member = role = source = None
                status = "unknown"
            elif not member:
                status = "empty" if order[slot - 1] in empty else "unknown"
            else:
                status = "active" if slot <= 3 else "reserve"
            origin = None
            if member:
                if member.initial is None:
                    origin = "observed_frontline"
                elif member.initial in roles:
                    origin = "formation"
                else:
                    origin = "initial_roster"
            rows.append({
                "memberId": member.key if member else None,
                "initialSlot": member.initial if member else None,
                "currentSlot": None if inactive else slot,
                "status": status,
                "servantId": member.servant if member else None,
                "identitySource": origin,
                "isSupport": role,
                "roleSource": source,
                "observedTurn": self._observed_turn if member and (
                    member == self._support or member in self.guest_front) else None,
            })

        def owner(slot, sid, confidence):
            if self.conflict or not slot or slot in self.unverified_slots or not confidence.passes(.80):
                return None
            member = members[slot - 1]
            if member and member.servant == canonical_servant_id(sid):
                return member.key
            return None

        return {
            "battleId": self.battle_id,
            "members": rows,
            "conflict": self.conflict,
            "pendingReplacement": self.pending,
            "supportSlot": self.support_slot(members, roles),
            "supportBadgeSlots": list(self.badges) if state.scene in (Scene.MAIN_BATTLE, Scene.COMMAND_SELECTION) else [],
            "faceCards": [{"uiSlot": card.ui_slot, "memberId": owner(
                card.owner_slot, card.owner_servant_id, card.owner_confidence)} for card in state.cards],
            "npCards": [{"servantSlot": card.servant_slot, "memberId": owner(
                card.servant_slot, card.owner_servant_id, card.owner_confidence)} for card in state.np_cards],
        }
