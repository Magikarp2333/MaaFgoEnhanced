"""CN face-card recognition with bundled features or explicitly supplied local assets."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from functools import lru_cache
from io import BytesIO
import json
import os
from pathlib import Path

import mfaalog
import cv2
import numpy as np
from PIL import Image

from ..core.enums import CardColor
from ..core.models import CommandCard, Confidence
from ..data.servant_identity import servant_template_ids
from .config import card_bundle, fusion_default


@dataclass(frozen=True)
class Card:
    servant: str | None
    color: str | None
    support: bool | None
    slot: int | None
    face_score: float
    face_gap: float
    badge_score: float
    icon_score: float
    blocked: bool = False
    review: bool = False


@dataclass(frozen=True)
class Hand:
    cards: tuple[Card, ...]
    action: str
    reason: str
    np_support: int | None = None


def decide(cards, front, support_slot, attempt=0):
    """Slot 0: no support in front. None: do not assume a position."""

    def stale(reason):
        return Hand(tuple(replace(c, slot=None) for c in cards), "resync", reason)

    if len(cards) != 5 or len(front) != 3 or support_slot not in (None, 0, 1, 2, 3):
        raise ValueError("Expected five cards, three frontliners and a 1-based slot, zero or None")
    duplicates = {s for s in front if front.count(s) > 1}
    if len(set(front)) < 2 or (
        duplicates
        and support_slot is not None
        and (not support_slot or front[support_slot - 1] not in duplicates)
    ):
        return stale("inconsistent_roster")
    marked = {c.servant for c in cards if c.support and c.servant is not None}
    if len(marked) > 1 or (duplicates and marked - duplicates):
        return stale("incompatible_badges")
    resolved = []
    for c in cards:
        slots = [idx for idx, s in enumerate(front, 1) if s == c.servant]
        role = c.support
        slot = None
        if c.servant is not None and not slots:
            return stale("unexpected_servant")
        if len(slots) == 1:
            slot = slots[0]
            if support_slot is not None:
                expected = slot == support_slot
                if role is not None and role != expected:
                    return stale("badge_disagrees_with_slot")
                # Only a unique, known non-support can inherit a negative from the roster.
                if role is None and not expected and c.badge_score < 0.55:
                    role = False
        elif len(slots) == 2 and role is not None and support_slot is not None:
            slot = support_slot if role else next(i for i in slots if i != support_slot)
        resolved.append(replace(c, slot=slot, support=role))
    result = tuple(resolved)
    usable = [c for c in result if not c.blocked]
    if not usable:
        return Hand(result, "defer", "all_blocked")
    if any(c.servant is None or c.color is None or c.support is None for c in usable):
        return Hand(result, "retry" if attempt < 2 else "defer", "missing_evidence")
    if any(c.slot is None for c in usable):
        return Hand(result, "resync", "support_slot_unknown")
    return Hand(result, "partial" if len(usable) < 5 else "ready", "resolved")


def ncc(region, template):
    return cv2.minMaxLoc(cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED))[1::2]


def gray_template(path, size=None):
    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise FileNotFoundError(path)
    return cv2.resize(image, size, fx=2 / 3, fy=2 / 3, interpolation=cv2.INTER_AREA)


def signatures(templates):
    unit = []
    for key in "abq":
        path = templates / f"command_icon_{key}.png"
        art = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if art is None:
            raise FileNotFoundError(path)
        rgb = art[art[:, :, 3] > 128, :3].mean(axis=0)
        unit.append(rgb / np.linalg.norm(rgb))
    return np.asarray(unit)


def suit(tile, gray, unit, icons):
    roi = tile[492:598, 54:202]
    saturation = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)[:, :, 1].astype(np.float32)
    vector = np.einsum("ij,ijk->k", saturation, roi)
    scores = unit @ vector / max(1e-6, np.linalg.norm(vector))
    second, best = np.argsort(scores)[-2:]
    key = "ABQ"[best]
    shape = ncc(gray[509:615, 55:218], icons[key])[0]
    if (
        saturation.mean() < 35
        or scores[best] < 0.90
        or scores[best] - scores[second] < 0.04
        or shape < 0.70
    ):
        return None, shape
    return key, shape


def red_on_white(roi):
    b, g, r = cv2.split(roi.astype(np.int16))
    red = np.count_nonzero((r > 115) & (r - g > 25) & (r - b > 25))
    white = np.count_nonzero(np.minimum(np.minimum(b, g), r) > 185)
    return red >= 80 and white >= 240


def np_badges(image, template):
    # Columns above the five cards match frontline slots. Never interpret absence as "own".
    found = []
    for slot, center in enumerate((410, 640, 870), 1):
        roi = image[78:154, center + 50 : center + 123]
        score, (x, y) = ncc(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY), template)
        if score >= 0.75 and red_on_white(roi[y : y + 24, x : x + 33]):
            found.append(slot)
    return found


def badge(tile, gray, template, reference, dx, dy):
    score, (x, y) = ncc(gray[394:454, 192:237], template)
    if score >= 0.70:
        valid = red_on_white(tile[394 + y : 418 + y, 192 + x : 225 + x])
        return (True if valid else None), score
    if score >= 0.55:
        return None, score
    # Align to the winning portrait, independently of where the weak badge match was.
    patch = gray[dy + 36 : dy + 53, dx + 154 : dx + 194]
    if (
        patch.shape == reference.shape
        and reference.std() >= 15
        and cv2.absdiff(patch, reference).mean() < 30
        and ncc(patch, reference)[0] >= 0.80
    ):
        return False, score
    return None, score


def status_templates(folder):
    icons = []
    for key, scale in (
        ("seal_a", 1.75),
        ("seal_b", 1.75),
        ("seal_q", 1.75),
        ("sleep", 0.75),
        ("stun", 1.875),
    ):
        path = folder / f"command_{key}.png"
        raw = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if raw is None:
            raise FileNotFoundError(path)
        art = cv2.resize(
            raw,
            None,
            fx=scale * 2 / 3,
            fy=scale * 2 / 3,
            interpolation=cv2.INTER_AREA if scale < 1.5 else cv2.INTER_CUBIC,
        )
        icons.append((cv2.cvtColor(art, cv2.COLOR_BGRA2GRAY), (art[:, :, 3] >= 128).astype(np.uint8)))
    return icons


def blocked(gray, icons):
    roi = gray[448:578, :128]
    for icon, mask in icons:
        score = cv2.matchTemplate(roi, icon, cv2.TM_CCOEFF_NORMED, mask=mask)
        if np.any(np.isfinite(score) & (score >= 0.70)):
            return True
    return False


def normalize(frame):
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or frame.dtype != np.uint8:
        raise ValueError("Expected BGR uint8")
    h, w = frame.shape[:2]
    if h < 360 or abs(w / h - 16 / 9) > 0.01:
        raise ValueError("Crop the game viewport to 16:9 before recognition")
    if (h, w) == (720, 1280):
        return frame
    return cv2.resize(
        frame, (1280, 720), interpolation=cv2.INTER_AREA if w > 1280 else cv2.INTER_LINEAR
    )


def portrait_patches(path, background):
    """Keep only the two grayscale regions actually compared on a 720p card."""
    with Image.open(path) as source:
        layer = source.convert("RGBA").resize((332, 332), Image.Resampling.LANCZOS)
    art = background.copy()
    art.paste(layer, (0, 0), layer)
    view = cv2.resize(cv2.cvtColor(np.asarray(art), cv2.COLOR_RGBA2GRAY), (238, 238))
    return view[54:118, 70:153].copy(), view[36:53, 154:194].copy()


class CardReader:
    """Uses local assets. Provide a callable matching MaaFgo's detect() for slow-path review."""

    def __init__(self, bbc: Path, mash: Path):
        assets = bbc / "assets"
        self.roots = (assets / "commands_CH", assets / "commands_JP")
        self.extra = None
        with Image.open(assets / "UIimage/command_bg.png") as source:
            bg = source.convert("RGBA")
        self.background = Image.new("RGBA", (332, 332))
        self.background.paste(bg, (55, 33), bg)
        servers = mash / "src-tauri/resources/servers"
        self.unit = signatures(servers / "shared/templates/battle")
        self.status = status_templates(servers / "shared/templates/battle")
        self.badge = gray_template(servers / "cn/templates/battle/icon_support.png", (33, 24))
        self.icons = {
            k[0]: gray_template(assets / f"battle/CH/{k}.png") for k in ["Arts", "Buster", "Quick"]
        }
        self._start()

    @classmethod
    def bundled(cls, root):
        resource, raw = card_bundle(root)
        reader = cls.__new__(cls)
        reader.roots = tuple(resource / layer / "image/CommandCards" for layer in ("cn", "base"))
        with np.load(BytesIO(raw), allow_pickle=False) as data:
            reader.background = Image.fromarray(data["background"])
            reader.unit = data["unit"]
            reader.badge = data["badge"]
            reader.icons = {k: data["icon_" + k] for k in "ABQ"}
            reader.status = [(data[f"status_{i}"], data[f"mask_{i}"]) for i in range(5)]
            reader.extra = {}
            for sid, face, label in zip(data["ids"], data["faces"], data["labels"], strict=True):
                reader.extra.setdefault(str(sid), []).append((face, label))
        reader._start()
        return reader

    def _start(self):
        self.bank = lru_cache(maxsize=24)(self._variants)
        self.pool = ThreadPoolExecutor(max_workers=5)

    def close(self):
        self.pool.shutdown()
        self.bank.cache_clear()

    def _variants(self, number):
        # The built-in catalog also maps alternate forms to their owner's identity.
        images = {}
        for sid in servant_template_ids(number) if self.extra is not None else (number,):
            variants = list(self.extra.get(sid, ())) if self.extra is not None else []
            for folder in self.roots:
                for path in sorted((folder / sid).glob("card_servant_[0-9]*.png")):
                    variants.append(portrait_patches(path, self.background))
            for face, label in variants:
                images[face.tobytes(), label.tobytes()] = (face, label)
        return tuple(images.values())

    def _read_tile(self, tile, bank):
        gray = cv2.cvtColor(tile, cv2.COLOR_BGR2GRAY)
        color, icon_score = suit(tile, gray, self.unit, self.icons)
        if blocked(gray, self.status):
            return Card(None, color, None, None, 0, 0, 0, icon_score, blocked=True)
        ranks = []
        for number, variants in bank.items():
            score, (x, y), art = max(
                ((*ncc(gray[422:530, 66:191], face), label) for face, label in variants),
                key=lambda item: item[0],
            )
            ranks.append((score, number, x - 4, y + 368, art))
        ranks.sort(key=lambda r: r[0], reverse=True)
        score, number, dx, dy, art = ranks[0]
        gap = score - ranks[1][0]
        role, confidence = badge(tile, gray, self.badge, art, dx, dy)
        if score < 0.82 or gap < 0.07:
            number = None
            if role is False:
                role = None
        return Card(number, color, role, None, score, gap, confidence, icon_score)

    @staticmethod
    def _review(review, img, front, support_slot, cards, uncertain):
        faces = review(img, front, support_slot=support_slot or None)
        for k in uncertain:
            c, f = cards[k], faces[k]
            if not (
                f.visual_present
                and f.authoritative
                and f.score >= 0.82
                and f.margin >= 0.07
                and f.color
            ):
                continue
            number = next((s for s in front if s == f.servant_id), None)
            if (
                number is None
                or c.servant not in (None, number)
                or c.color not in (None, f.color.value)
            ):
                continue
            # 仅接纳同一帧合成识别器明确读出的角标或被角标覆盖的原画。
            # 单独的头像相似度不能区分两名同名从者。
            role = c.support
            evidence = getattr(f, "owner_is_support", None)
            if (role is None and front.count(number) == 2 and support_slot in (1, 2, 3)
                    and type(evidence) is bool and f.owner_slot is not None
                    and evidence == (f.owner_slot == support_slot)):
                role = evidence
            cards[k] = replace(
                c,
                servant=number,
                color=f.color.value,
                support=role,
                review=True,
                face_score=f.score,
                face_gap=f.margin,
            )

    def read(self, frame, front, support_slot, *, review=None, attempt=0):
        front = tuple(front)
        if len(front) != 3 or len(set(front)) < 2 or any(not valid_id(n) for n in front):
            return Hand((), "resync", "unsupported_roster")
        img = normalize(frame)
        bank = {n: self.bank(n) for n in dict.fromkeys(front)}
        if not all(bank.values()):
            return Hand((), "defer", "missing_art")
        jobs = [
            self.pool.submit(self._read_tile, img[:, x : x + 256], bank) for x in range(0, 1280, 256)
        ]
        cards = [j.result() for j in jobs]
        np_slots = np_badges(img, self.badge)
        if len(np_slots) > 1:
            return Hand(tuple(cards), "resync", "multiple_np_badges")
        seen = np_slots[0] if np_slots else None
        if seen is not None and support_slot not in (None, seen):
            return Hand(tuple(cards), "resync", "np_slot_conflict", seen)
        if support_slot is None:
            support_slot = seen
        ambiguous = [
            k for k, c in enumerate(cards)
            if not c.blocked and c.support is None and front.count(c.servant) == 2 and support_slot
        ]
        uncertain = [k for k, c in enumerate(cards)
                     if not c.blocked and (c.servant is None or c.color is None or k in ambiguous)]
        if uncertain and review is not None and (ambiguous or any(c.icon_score >= 0.70 for c in cards)):
            self._review(review, img, front, support_slot, cards, uncertain)
        return replace(decide(cards, front, support_slot, attempt), np_support=seen)


def valid_id(value):
    return isinstance(value, str) and value.isascii() and value.isdigit() and 0 < len(value) <= 12


@lru_cache(maxsize=1)
def configured_reader(root: Path, force=False):
    """Reuse the same worker pool and portrait cache throughout an agent session."""
    return _load_reader(root, force)


def assets_ready(root: Path) -> bool:
    """MCP can outlive installations and config changes. Never cache preview failures."""
    reader = _load_reader(root, True)
    if reader is None:
        return False
    reader.close()
    return True


def _load_reader(root, force):
    """A job can override the switch without rewriting either local asset path."""
    path = root / "config/card_fusion.json"
    try:
        if not force:
            override = os.environ.get("MAAFGO_JOB_CARDS")
            if not (override == "1" if override is not None else fusion_default(root, "card")):
                return None
        data = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
        if not isinstance(data, dict):
            return None
        if "bbchannel" in data or "mash" in data:
            return CardReader(root / data["bbchannel"], root / data["mash"])
        return CardReader.bundled(root)
    except (KeyError, TypeError, ValueError, OSError, cv2.error, IndexError, RecursionError) as exc:
        mfaalog.diagnostic(f"[CardFusion] unavailable, using composer: {exc}")
        return None


def try_read(recognizer, image, roster, support_slot):
    """Never reinterpret an incomplete/foreign roster or guess between duplicate portraits."""
    if getattr(recognizer, "regions", ()) != ("CN",) or len(roster) != 3:
        return None
    front = tuple(str(s).strip() for s in roster)
    if (
        not all(valid_id(s) and not s.startswith("0") for s in front)
        or len(set(front)) < 2
        or support_slot not in (None, 0, 1, 2, 3)
    ):
        return None
    reader = configured_reader(recognizer.root)
    if reader is None:
        return None
    try:
        frame = image.to_numpy() if hasattr(image, "to_numpy") else image
        if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] not in (3, 4):
            return None
        hand = reader.read(frame[:, :, :3], front, support_slot, review=recognizer.detect)
    except (OSError, ValueError, cv2.error) as exc:
        mfaalog.diagnostic(f"[CardFusion] unreadable assets or frame, using composer: {exc}")
        return None
    if not hand.cards:
        return None
    if (len(set(front)) == 2 and support_slot is None and hand.np_support is None
            and hand.reason in ("support_slot_unknown", "missing_evidence")):
        # A missing badge can mask the same lack of a support position.
        # Let the composer keep the copies unresolved. Do not drop conflicts.
        return None
    if hand.reason == "missing_evidence":
        # Unique IDs unambiguously determine their own slots even if the badge is obscured.
        # The runtime does not need their support flag. Never infer it from an absent badge.
        usable = [c for c in hand.cards if not c.blocked]
        if all(c.slot and c.color for c in usable):
            return replace(hand, action="partial" if len(usable) < 5 else "ready", reason="resolved")
        if len(set(front)) == 3:
            return None
    return hand


def command_card(slot, c):
    source = "card_fusion"
    reason = "identified" if c.slot else ("blocked" if c.blocked else "fusion_unconfirmed")
    # Restricted cards skip portrait matching. Keep the independently verified colour
    # confidence for the five-card validator without granting an owner or an attack.
    score = c.icon_score if c.blocked else c.face_score
    return CommandCard(
        slot,
        CardColor(c.color) if c.color else CardColor.UNKNOWN,
        c.slot,
        Confidence(score if c.color else 0.0, source),
        owner_confidence=Confidence(c.face_score if c.slot else 0.0, source),
        owner_servant_id=c.servant,
        owner_margin=c.face_gap,
        owner_template="fusion/composer_review" if c.review else "fusion/portrait",
        owner_reason=reason,
        owner_is_support=c.support,
    )
