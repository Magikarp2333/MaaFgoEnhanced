"""Build CN recognition features offline from local BBchannel, Mash and MaaFgo assets."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle.perception.card_fusion import CardReader, portrait_patches
from battle.perception.config import CARD_FEATURES


def compact_background(background):
    # Only these two windows contribute to the 238px gray portrait and badge
    # samples after linear interpolation. Discard all unrelated image pixels.
    pixels = np.asarray(background)
    result = np.zeros_like(pixels)
    for y, x in ((slice(74, 166), slice(96, 215)), (slice(49, 75), slice(213, 272))):
        result[y, x] = pixels[y, x]
    return result


def similar(source, native):
    face, label = source
    def score(a, b):
        return cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0]
    # These are asset deduplication thresholds, not in-game acceptance thresholds.
    return any(score(face, other) >= .98 and score(label, badge) >= .90 for other, badge in native)


def build(bbc, mash, output):
    reader = CardReader(bbc, mash)
    try:
        bg = compact_background(reader.background)
        base = Image.fromarray(bg)
        arrays = {"background": bg, "unit": reader.unit, "badge": reader.badge}
        arrays.update(("icon_" + k, v) for k, v in reader.icons.items())
        for i, (status, mask) in enumerate(reader.status):
            arrays[f"status_{i}"] = status
            arrays[f"mask_{i}"] = mask
        folders = [ROOT / "assets/resource" / layer / "image/CommandCards" for layer in ("cn", "base")]
        ids = sorted({s.name for directory in reader.roots for s in directory.iterdir()
                      if s.is_dir() and s.name.isdecimal() and int(s.name) > 0}, key=int)

        def supplements(sid):
            native = [portrait_patches(p, base) for folder in folders
                      for p in sorted((folder / sid).glob("card_servant_[0-9]*.png"))]
            refs = reader.bank(sid)
            return len(refs), [(int(sid), face, label) for face, label in refs
                               if not similar((face, label), native)]

        with ThreadPoolExecutor(max_workers=5) as pool:
            rows = list(pool.map(supplements, ids))
        extra = [item for _, items in rows for item in items]
        if not extra or len(ids) < 400 or len(extra) > 150:
            raise ValueError("Check the source asset directories and portrait coverage")
        keys, faces, labels = zip(*extra)
        arrays.update(ids=np.asarray(keys, dtype=np.int32), faces=np.stack(faces), labels=np.stack(labels))
        with output.open("wb") as stream:
            np.savez_compressed(stream, **arrays)
        print(f"{len(ids)} IDs, {sum(n for n, _ in rows)} unique references, "
              f"{len(keys)} supplemental windows across {len(set(keys))} IDs")
        print("CARD_FEATURES_SHA256 =", hashlib.sha256(output.read_bytes()).hexdigest())
    finally:
        reader.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bbchannel", required=True, type=Path)
    parser.add_argument("--mash", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / CARD_FEATURES)
    args = parser.parse_args()
    build(args.bbchannel, args.mash, args.output)
