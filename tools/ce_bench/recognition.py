"""Offline CE recognition experiment. No device, controller or inventory writes."""
from pathlib import Path
import json
import sys

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
import inventory_scan_action as inv
import formation_action as formation

COLUMNS = (111, 298, 486, 673, 861, 1048)
LIST_DIR = ROOT / "assets/resource/base/image/EquipFaces/list"


def decode(path):
    image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"Cannot decode {path}")
    return image


def load_gallery(faces=None):
    """Local resources only. Never trigger an external DLC lookup."""
    equips = json.loads((ROOT / "agent/custom/equip_list.json").read_text("utf8"))["equips"]
    gallery = {}
    for item in equips:
        key = item["collection_no"]
        stem = f"f_{item['id']}0"
        names = dict.fromkeys([*item.get("images", []), stem + ".png"])
        images = [decode(LIST_DIR / name) for name in names if (LIST_DIR / name).is_file()]
        if not images and faces:
            image = decode(faces / (stem + "_bordered.png"))
            images.append(cv2.resize(image, (176, 192))[37:93, 20:167].copy())
        if images:
            gallery[key] = images
    return gallery


def gray(image):
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def central(image):
    """Avoid the edges and the possible lower half 'equipped' overlay."""
    h, w = image.shape[:2]
    return image[2:h // 2, w // 9:w - w // 9]


def refine(region, template, local):
    """Bounded colour check followed by gated, co-located artwork verification."""
    scores = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
    _, full, _, (x, y) = cv2.minMaxLoc(scores)
    if not np.isfinite(full):
        return 0, (0, 0)
    if full >= inv.EQUIP_DIRECT_THRESHOLD:
        return full, (x, y)
    if not local:
        return 0, (0, 0)
    h, w = template.shape[:2]
    # A badge can cover the left edge but leave the rest of the strip intact.
    left = w // 5
    if full >= 0.60:
        broad = cv2.matchTemplate(region[2:, left:], template[2:, left:], cv2.TM_CCOEFF_NORMED)
        _, score, _, offset = cv2.minMaxLoc(broad)
        if np.isfinite(score) and score >= formation.EQUIP_LIST_THRESHOLD:
            return score, offset
    # A dark label can obscure the bottom half. Require both upper artwork
    # and a grey check at the same displacement when the full score is weak.
    end = h // 2
    masked = template[2:end, left:]
    search = region[2:region.shape[0]-h+end, left:]
    _, upper, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(search, masked, cv2.TM_CCOEFF_NORMED))
    if np.isfinite(upper) and upper >= 0.90:
        band = central(gray(region[v:v+h, u:u+w]))
        score = float(cv2.matchTemplate(band, central(gray(template)), cv2.TM_CCOEFF_NORMED)[0, 0])
        if score >= 0.85 and (full >= 0.60 or score >= 0.90):
            return upper, (u, v)
    return 0, (0, 0)


def thumbnail(image):
    array = np.stack([cv2.resize(x, (24, 8), interpolation=cv2.INTER_AREA) for x in image])
    vectors = array.reshape(len(image), -1).astype(np.float32)
    vectors -= vectors.mean(axis=1, keepdims=True)
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-6)


class ListSearch:
    """Find a requested CE on an entire 1280x720 formation screen."""

    def __init__(self, gallery):
        self.stock = formation.AutoFormationFromChaldea()
        # Keep the original matcher as the control even when the app defaults to fusion.
        self.stock.equip_fusion_enabled = False
        self.stock.sx = self.stock.sy = 1.0
        self.gallery = gallery
        self.bands = {key: [cv2.resize(central(gray(t)), (28, 26)) for t in images]
                      for key, images in gallery.items()}

    def original(self, frame, key):
        best = max((self.stock._match_equip_list(frame, t) for t in self.gallery.get(key, [])),
                   default=None, key=lambda hit: hit[0] if hit else -1)
        return best[1] if best and best[0] >= formation.EQUIP_LIST_THRESHOLD else None

    def search(self, frame, key, local=True):
        if key not in self.gallery or not frame.any():
            return None
        # Fixed columns, variable vertical position. No label coordinates used here.
        strips = np.vstack([cv2.resize(gray(frame[350:718, x+16:x+131]), (28, 368))
                            for x in COLUMNS])
        best = (0, None)
        for band, template in zip(self.bands[key], self.gallery[key]):
            corr = cv2.matchTemplate(strips, band, cv2.TM_CCOEFF_NORMED).ravel()
            # Avoid all seam-crossing matches and incomplete cards.
            valid = np.stack([corr[start+2:start+315] for start in range(0, len(strips), 368)])
            col, approx = np.unravel_index(valid.argmax(), valid.shape)
            x, y = COLUMNS[col], 350 + int(approx)
            top = max(y - 5, 350)
            score, (dx, dy) = refine(frame[top:min(y+61, 718), x-5:x+152], template, local)
            if score > best[0]:
                best = (score, (x - 5 + dx + 73, top + dy + 28))
        return best[1]


class Inventory:
    """Run the stock post-grid pipeline and the candidate alternative on the same pages."""

    def __init__(self, gallery):
        self.stock = inv.BuildPlayerInventory()
        # _match_cells returns ID-keyed hits. The fusion path expects per-cell candidates.
        self.stock.equip_fusion_enabled = False
        self.stock.sx = self.stock.sy = 1.0
        self.ids = np.array([k for k, images in gallery.items() for _ in images])
        self.templates = [cv2.resize(t, inv.EQUIP_TEMPLATE_SIZE)
                          for images in gallery.values() for t in images]
        self.stock.equip_full_templates = dict(enumerate(self.templates))
        self.variants = [(int(k), j) for j, k in enumerate(self.ids)]
        self.matrix = np.stack([inv._normalized_vector(t[inv.EQUIP_TEMPLATE_CUT_TOP:],
                                                       inv.EQUIP_FEATURE_SIZE)
                                for t in self.templates])
        self.small = thumbnail(self.templates)
        self.upper = thumbnail([central(t) for t in self.templates])

    def original(self, frame, origins):
        coarse = self.stock._match_cells(
            frame, self.matrix, self.variants,
            lambda f: self.stock._visible_equip_features(f, origins),
            inv.EQUIP_THRESHOLD, inv.EQUIP_MARGIN,
        )
        hits = self.stock._direct_equip_hits(coarse, frame)
        return [(key, hit[1]) for key, hit in hits.items()]

    def search(self, frame, origins, local=True, held_out=None):
        positions = [(x, origin + inv.EQUIP_TEMPLATE_TOP_OFFSET)
                     for origin in origins for x in inv.EQUIP_FACE_X]
        patches = [frame[y:y+42, x:x+110] for x, y in positions]
        scores = np.maximum(thumbnail(patches) @ self.small.T,
                            thumbnail([central(t) for t in patches]) @ self.upper.T)
        if held_out is not None:
            scores[self.ids[None, :] == np.asarray(held_out)[:, None]] = -np.inf
        choices = np.argpartition(-scores, 3, axis=1)[:, :3]
        hits = {}
        for (x, y), row, candidates in zip(positions, scores, choices):
            region = frame[y-5:y+47, x-5:x+115]
            best = {}
            threshold = max(0.48, row[candidates].max() - 0.18)
            for j in candidates:
                if row[j] < threshold:
                    continue
                score, (dx, dy) = refine(region, self.templates[j], local)
                key = int(self.ids[j])
                if score > best.get(key, (0,))[0]:
                    best[key] = (score, (x - 5 + dx + 55, y - 5 + dy + 21))
            ranked = sorted(best, key=best.get, reverse=True)
            if not ranked:
                continue
            key = ranked[0]
            if len(ranked) > 1 and best[key][0] - best[ranked[1]][0] < 0.04:
                continue
            if best[key][0] > hits.get(key, (0,))[0]:
                hits[key] = best[key]
        return [(key, hit[1]) for key, hit in hits.items()]
