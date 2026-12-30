"""Offline identity matching and completion evidence for the inventory overview."""
from dataclasses import dataclass, field

if __package__ and __package__.endswith(".modules.box"):
    from ...core.inventory import scan_ids
else:
    from core.inventory import scan_ids


def distinct_grids(candidates, *, pitch, separation, limit, prefer_short=False):
    """相位按行距循环。相邻峰只保留支持度最高的一个，给不同网格留出复核名额。"""
    ranked = sorted(candidates, key=lambda row: (
        prefer_short and row["diagnostic"].get("short_bond_equips", False),
        row["support"], row["score_sum"] / len(row["rows"]), len(row["rows"]),
    ), reverse=True)
    distinct = []
    for candidate in ranked:
        distances = (abs(candidate["phase"] - selected["phase"]) for selected in distinct)
        if all(min(delta, pitch - delta) >= separation for delta in distances):
            distinct.append(candidate)
        if len(distinct) >= limit:
            break
    return distinct


def _keep_best(observed, pairs):
    """同 ID 的不同外观、同屏多份和跨页重叠只保留最高分证据，同分保留较早记录。"""
    for item_id, hit in pairs:
        old = observed.get(item_id)
        if old is None or hit[0] > old[0]:
            observed[item_id] = hit


def iter_cell_hits(scores_by_card, centers, variants, threshold, margin):
    """按画面顺序保留同名副本。每格先合并同 ID 的外观，再与不同 ID 的次高分比较。"""
    for card_index, center in enumerate(centers):
        scores = scores_by_card[card_index]
        best_by_id = {}
        for variant_index, (item_id, template_name) in enumerate(variants):
            score = float(scores[variant_index])
            previous = best_by_id.get(item_id)
            if previous is None or score > previous[0]:
                best_by_id[item_id] = (score, template_name)
        ranked = sorted(best_by_id.items(), key=lambda item: item[1][0], reverse=True)
        if not ranked:
            continue
        item_id, (score, template_name) = ranked[0]
        second_score = ranked[1][1][0] if len(ranked) > 1 else -1.0
        if score >= threshold and score - second_score >= margin:
            yield item_id, (score, center, template_name)


def rank_cells(scores_by_card, centers, variants, threshold, margin):
    """库存统计对重复位置和同一 ID 分别只保留最高分。"""
    best_by_center = {}
    for item_id, hit in iter_cell_hits(scores_by_card, centers, variants, threshold, margin):
        center = hit[1]
        old = best_by_center.get(center)
        if old is None or hit[0] > old[1][0]:
            best_by_center[center] = (item_id, hit)
    hits = {}
    _keep_best(hits, best_by_center.values())
    return hits


def stable_hits(first, second, max_delta):
    """两帧同 ID 且中心稳定时取后一帧，不能用高分代替位置核对。"""
    stable = {}
    for item_id, one in first.items():
        two = second.get(item_id)
        if two is None:
            continue
        delta = max(abs(one[1][0] - two[1][0]), abs(one[1][1] - two[1][1]))
        if delta <= max_delta:
            stable[item_id] = two
    return stable


def recovered_hits(pending, previous, current, max_delta):
    """闪光初筛位置和相邻两帧复核位置必须同时满足偏差上限。"""
    confirmed = {}
    for item_id, center in pending.items():
        if item_id not in previous or item_id not in current:
            continue
        points = (center, previous[item_id][1], current[item_id][1])
        if all(max(axis) - min(axis) <= max_delta for axis in zip(*points)):
            confirmed[item_id] = current[item_id]
    return confirmed


@dataclass
class ScanProgress:
    """每次从顶部开始的扫描独立计数。只有到底证据和可靠身份同时成立才可生成扫描指标。"""
    max_swipes: int
    short_list_scan: bool
    thumb_delta: int
    diff_threshold: float
    bottom_rounds: int
    content_rounds: int
    observed: dict = field(default_factory=dict, init=False)
    previous_thumb: int | None = field(default=None, init=False)
    pages: int = field(default=0, init=False)
    unchanged: int = field(default=0, init=False)
    content_unchanged: int = field(default=0, init=False)
    unmatched_cells: int = field(default=0, init=False)
    zero_hit_pages: int = field(default=0, init=False)
    bottom_detection: str | None = field(default=None, init=False)

    def record(self, hits, visible_count):
        """只传入已通过界面和零命中复查的页面，截图重试不计为新页。"""
        self.bottom_detection = None
        self.pages += 1
        if not hits:
            self.zero_hit_pages += 1
        _keep_best(self.observed, hits.items())
        self.unmatched_cells += max(0, visible_count - len(hits))

    def thumb_stable(self, thumb):
        return (thumb is not None and self.previous_thumb is not None
                and abs(thumb - self.previous_thumb) <= self.thumb_delta)

    def advance(self, thumb, content_diff, *, at_bottom, short_layout):
        # 任一屏出现滑块或缺少短列表证据，就不能再用短列表方式判定到底。
        self.short_list_scan = self.short_list_scan and thumb is None and short_layout
        stable_content = content_diff is not None and content_diff <= self.diff_threshold
        self.content_unchanged = self.content_unchanged + 1 if stable_content else 0
        stable_page = self.thumb_stable(thumb) and at_bottom and stable_content
        self.unchanged = self.unchanged + 1 if stable_page else 0
        self.previous_thumb = thumb
        if self.unchanged >= self.bottom_rounds:
            self.bottom_detection = "scrollbar"
        elif self.short_list_scan and self.content_unchanged >= self.content_rounds:
            self.bottom_detection = "short_bond_list"
        if self.bottom_detection:
            return "complete" if self.observed else "empty"
        if self.content_unchanged >= self.content_rounds:
            return "stalled"
        if self.pages > self.max_swipes:
            return "limit"
        return "swipe"

    def metrics(self, detail_recoveries):
        if not self.bottom_detection or not self.observed:
            raise ValueError("缺少库存到底证据或可靠身份")
        # 第一次观察前没有下滑，之后每次成功下滑只对应一屏。
        return {
            "pages_scanned": self.pages,
            "swipes": self.pages - 1,
            "unmatched_candidate_cells": self.unmatched_cells,
            "zero_hit_pages": self.zero_hit_pages,
            "detail_recoveries": detail_recoveries,
            "bottom_confirmed": True,
            "bottom_detection": self.bottom_detection,
            "recognition_valid": True,
        }


def make_document(kind, list_key, catalog, observed, covered, missing, metrics, *, generated_at):
    """按旧版库存扫描格式构建快照。列表扫描不能确定羁绊上限或礼装满破状态。"""
    by_id = {str(item.get("id")): item for item in catalog}
    entries = []
    for item_id, hit in observed.items():
        source = by_id.get(item_id)
        if source is None:
            continue
        if kind == "servants":
            entry = {
                "id": item_id,
                "collection_no": source.get("collection_no"),
                "name": source.get("name", ""),
                "class": source.get("class", ""),
                "rarity": source.get("rarity"),
                "bond": source.get("bond", {}),
                "bond_level": 0,
                "bond_limit": None,
                "matched_template": hit[2],
                "match_score": round(float(hit[0]), 4),
            }
        else:
            entry = {
                "id": item_id,
                "collection_no": source.get("collection_no"),
                "name": source.get("name", ""),
                "rarity": source.get("rarity"),
                "filter_tag": source.get("filter_tag", ""),
                "bond": source.get("bond", {}),
                "limit_break": None,
                "limit_break_known": False,
                "matched_template": hit[2],
                "match_score": round(float(hit[0]), 4),
            }
        entries.append(entry)
    entries.sort(key=lambda item: (item.get("collection_no") is None, item.get("collection_no") or 0, item["id"]))
    document = {
        "schema_version": 1,
        "kind": kind,
        "source": "scan",
        "generated_at": generated_at,
        "scan_complete": True,
        "catalog_complete": not missing,
        "catalog_count": len(catalog),
        "template_covered_count": covered,
        "missing_template_ids": missing,
        "count": len(entries),
        "scan": metrics,
        list_key: entries,
    }
    # 沿用编队扫描的文本 ID 校验，不能把不同文本编号按数值归并。
    scan_ids(document, kind, list_key)
    return document
