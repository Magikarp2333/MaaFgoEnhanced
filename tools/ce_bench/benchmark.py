"""Replay saved MuMu formation screenshots without starting a game or connecting to ADB."""
import argparse
import csv
import hashlib
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path
from time import perf_counter_ns

for env in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[env] = "1"

import cv2
import numpy as np

# MaaFgo's embedded interpreter does not add the script directory to sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from recognition import COLUMNS, ListSearch, Inventory, decode, inv, load_gallery, thumbnail


def read_inputs(root, labels):
    with labels.open(encoding="utf8", newline="") as f:
        rows = list(csv.reader(f))[1:]
    if not rows:
        raise ValueError("No labeled rows")
    needed = {r[0] for r in rows}
    frames = {}
    for path in root.rglob("*.png"):
        key = hashlib.sha256(path.read_bytes()).hexdigest()
        if key in needed:
            frames[key] = decode(path)
            if frames[key].shape != (720, 1280, 3):
                raise ValueError(f"Expected 1280x720 PNG at {path}")
            needed.remove(key)
            if not needed:
                break
    if needed:
        raise ValueError(f"{len(needed)} screenshots missing. First unmatched SHA256: {min(needed)}")
    slots = []
    for key, y, *ids in rows:
        if len(ids) != len(COLUMNS) or not 350 <= int(y) <= 656:
            raise ValueError("Expected six labels and enough margin to replay a complete strip")
        slots.extend((key, x, int(y), int(ce)) for x, ce in zip(COLUMNS, ids))
    return frames, slots


def first_rows(slots, gallery):
    """First occurrence of each ordered six-ID row. Count repeated IDs once per row."""
    seen, representatives = set(), Counter()
    for j in range(0, len(slots), 6):
        row = tuple(item[-1] for item in slots[j:j+6])
        if row not in seen:
            seen.add(row)
            for key in set(row).intersection(gallery):
                representatives[slots[j][0], key] += 1
    return len(seen), representatives


def queries(slots, gallery):
    """One query per visible (page, ID), plus a visually similar absent target."""
    positions = defaultdict(list)
    excluded = {k for _, _, _, k in slots}
    for name, x, y, key in slots:
        if key in gallery:
            positions[name, key].append((x + 73, y + 28))
    all_ids = list(gallery)
    distractors = [i for i, k in enumerate(all_ids) if k not in excluded]
    vectors = thumbnail([gallery[k][0] for k in all_ids])
    scores = vectors @ vectors[distractors].T
    nearest = {k: all_ids[distractors[j]] for k, j in zip(all_ids, scores.argmax(axis=1))}
    return list((name, key, centers) for (name, key), centers in positions.items()) + [
        (name, key, []) for name, key in dict.fromkeys((n, nearest[k]) for n, k in positions)
    ]


def make_pages(frames, slots, shift):
    """Pack real strips into mock 8-column pages with a unique label per page.

    Separate duplicates so the production deduplication of identical CE IDs
    cannot change a per-slot metric. Unfilled slots stay black.
    """
    groups, keys = [], []
    for index, (_, _, _, key) in enumerate(slots):
        for group, seen in zip(groups, keys):
            if len(group) < 32 and key not in seen:
                break
        else:
            group, seen = [], set()
            groups.append(group)
            keys.append(seen)
        group.append(index)
        seen.add(key)
    for page, indices in enumerate(groups):
        canvas = np.zeros((720, 1280, 3), np.uint8)
        offsets = [shift * (-1 if (page + j) % 2 else 1) for j in range(4)]
        origins = [145 + j * inv.INVENTORY_ROW_PITCH for j in range((len(indices)+7)//8)]
        centers = []
        for j, index in enumerate(indices):
            name, x, y, key = slots[index]
            strip = frames[name][y-8:y+64, x-8:x+155]
            row, col = divmod(j, 8)
            left = inv.EQUIP_FACE_X[col]
            top = origins[row] + inv.EQUIP_TEMPLATE_TOP_OFFSET + offsets[row]
            canvas[top-6:top+48, left-6:left+116] = cv2.resize(strip, (122, 54))
            centers.append((left + 55, top + 21, key, index))
        yield canvas, origins, centers


def close(center, expected):
    return center is not None and any(
        abs(center[0]-x) <= 6 and abs(center[1]-y) <= 6 for x, y in expected
    )


def replay(methods, jobs, repeats):
    """Warm each route. Rotate their order, excluding input prep and grading."""
    outputs, samples = {}, defaultdict(list)
    names = list(methods)
    for fn in methods.values():
        fn(*jobs[0])
    for trial in range(repeats):
        for pos, job in enumerate(jobs):
            start = (pos + trial) % len(names)
            for name in names[start:] + names[:start]:
                t = perf_counter_ns()
                result = methods[name](*job)
                samples[name].append((perf_counter_ns()-t)/1e6)
                if not trial:
                    outputs[name, pos] = result
                elif outputs[name, pos] != result:
                    raise RuntimeError("Non-deterministic output")
    return outputs, {name: np.asarray(v) for name, v in samples.items()}


def stats(times):
    if not len(times):
        return dict(median_ms=None, p95_ms=None, calls=0)
    median, p95 = np.percentile(times, [50, 95])
    return dict(median_ms=round(float(median), 3), p95_ms=round(float(p95), 3),
                calls=len(times))


def evaluate_lists(frames, tasks, routes, repeats, representatives):
    methods = {name: func for name, (func, _) in routes.items()}
    jobs = [(frames[page], key) for page, key, _ in tasks]
    predictions, timings = replay(methods, jobs, repeats)
    result = {}
    for name in routes:
        count = Counter()
        ids = set()
        misses = Counter()
        for j, (page, key, expected) in enumerate(tasks):
            center = predictions[name, j]
            if not expected:
                count["negatives"] += 1
                count["false_accept"] += int(center is not None)
                continue
            count["positives"] += 1
            if close(center, expected):
                count["correct"] += 1
                count["row_correct"] += representatives[page, key]
                ids.add(key)
            else:
                count["wrong_location" if center else "missed"] += 1
                misses[key] += 1
        # Time the same queries for all routes; no instant missing-template exits.
        shared = set.intersection(*(set(available) for _, available in routes.values()))
        timed = [k in shared for _, k, _ in tasks] * repeats
        result[name] = dict(count, found_ids=len(ids), misses=dict(misses),
                            **stats(timings[name][timed]))
    return result


def held_out_hits(pages, engine):
    """Remove all variants of each true ID from that slot's search, before top-k."""
    hits = 0
    for frame, origins, centers in pages:
        withheld = [key for _, _, key, _ in centers]
        withheld.extend([0] * (8*len(origins) - len(withheld)))
        hits += len(engine.search(frame, origins, held_out=withheld))
    return hits


def evaluate_pages(pages, gallery, methods, repeats):
    jobs = [(canvas, origins) for canvas, origins, _ in pages]
    outputs, timings = replay(methods, jobs, repeats)
    results = {}
    for name in methods:
        count, misses, ids = Counter(), Counter(), set()
        for i, (_, _, centers) in enumerate(pages):
            found = {}
            for k, center in outputs[name, i]:
                matches = [j for x, y, _, j in centers if close(center, [(x, y)])]
                if len(matches) != 1 or matches[0] in found:
                    count["extra"] += 1
                else:
                    found[matches[0]] = k
            for _, _, key, j in centers:
                if key not in gallery:
                    count["unscored"] += 1
                    count["unscored_hits"] += int(j in found)
                elif key == found.get(j):
                    count["correct"] += 1
                    ids.add(key)
                else:
                    count["wrong_id" if j in found else "missed"] += 1
                    misses[key] += 1
        full = [len(centers) == 32 for _, _, centers in pages] * repeats
        results[name] = dict(count, found_ids=len(ids), misses=dict(misses),
                             **stats(timings[name][full]))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames", type=Path, required=True)
    parser.add_argument("--faces", type=Path, required=True)
    parser.add_argument("--labels", type=Path, default=Path(__file__).with_name("labels.csv"))
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.rounds <= 0:
        parser.error("--rounds must be positive")
    cv2.setNumThreads(1)
    frames, slots = read_inputs(args.frames, args.labels)
    base = load_gallery()
    full = load_gallery(args.faces)
    tasks = queries(slots, full)
    if not tasks:
        parser.error("No labeled ID has a template in the gallery")
    report = dict(opencv=cv2.__version__, numpy=np.__version__, frames=len(frames),
                  slots=len(slots), rounds=args.rounds, gallery=len(base), supplemented=len(full),
                  missing_ids=sorted(set(full)-set(base)))
    ls, ls_plus = ListSearch(base), ListSearch(full)
    routes = {"maa": (ls.original, base), "maa_plus": (ls_plus.original, full),
              "fusion": (ls.search, base), "fusion_plus": (ls_plus.search, full),
              "no_local_plus": (lambda f, k: ls_plus.search(f, k, False), full)}
    report["distinct_rows"], representatives = first_rows(slots, full)
    report["row_queries"] = sum(representatives.values())
    report["distinct_ids"] = len({key for _, key, c in tasks if c})
    report["list"] = evaluate_lists(frames, tasks, routes, args.rounds, representatives)
    print("List replay complete", flush=True)
    engine, plus = Inventory(base), Inventory(full)
    methods = {"maa": engine.original, "maa_plus": plus.original,
               "fusion": engine.search, "fusion_plus": plus.search,
               "no_local_plus": lambda f, rows: plus.search(f, rows, False)}
    for shift in (0, 2):
        pages = list(make_pages(frames, slots, shift))
        name = f"mock_shift_{shift}"
        report[name] = evaluate_pages(pages, full, methods, args.rounds)
        report[name]["held_out_hits"] = held_out_hits(pages, plus)
        print(name, "complete", flush=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", "utf8")


if __name__ == "__main__":
    main()
