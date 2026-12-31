"""Return to one verified CN Grand stage without starting a new task or budget."""
from collections import Counter
import re

import numpy as np

from battle.runtime import run_policy
from battle_editor.farm import routes
from core.device import is_android
from core.paths import program_root
from modules.battle.repeat import _REFILL_STOPS
from modules.farm.quest_screen import inspect_quest_frame
from modules.rewards.refill import ORDINARY_APPLES, RefillUnconfirmed, budget_order
from utils.line_ocr import load_reader


_ROUTE_HITS = (
    "冠位戴冠战列表", "右侧下滑-冠位戴冠战列表", "冠位戴冠战-职介",
    "冠位戴冠战-查找职介", "冠位戴冠战-查找职介上滑", "冠位戴冠战-进入副本", "戴冠战-先下滑到最下面",
)
# Tour.wait checks tuple coordinates within a 10px tolerance on two frames.
# Keep state codes farther apart so unlike screens can never count as a pair.
_SUPPORT, _LIST, _OPEN_LIST, _START = 0, 100, 200, 300


def _card_words(image, words):
    """OCR sometimes drops a detached Ⅰ. Count only complete, isolated strokes.

    Both the detected name and the independent whole-line OCR pass through here.
    Never infer the missing rank from the requested stage or the card position.
    """
    for word in words:
        if not re.fullmatch(r"冠位钻研战[一-龥]{2,5}", routes._grand_text(word["text"])):
            continue
        x, y, _, h = word["box"]
        cy = y + h // 2
        if not 740 <= x <= 800 or not 95 <= cy <= 655:
            continue
        white = image[cy-10:cy+12, x:x+320].min(axis=2) > 155
        cols = np.flatnonzero(white.any(axis=0))
        gaps = np.flatnonzero(np.diff(cols) >= 16)
        if len(gaps) != 1:
            continue
        tail = cols[gaps[0]+1:]
        bars = np.split(tail, np.where(np.diff(tail) > 1)[0] + 1)
        if (1 <= len(bars) <= 3 and tail[-1] - tail[0] <= 12
                and all(len(bar) <= 3 and white[:, bar].any(axis=1).sum() >= 12 for bar in bars)):
            word["text"] += "ⅠⅡⅢ"[len(bars)-1]
    return words


def _dialog(image, root, stage, expected_stock):
    # The foreground confirmation is independent of the card OCR. The CN
    # quest reader checks two title crops, the question and the start button.
    result = inspect_quest_frame(image, project_root=root)
    lines = result["lines"]
    if stage.get("stormPods") == 0:
        return (result["screen"] == "confirm" and len(lines) == 2 and lines[1] == "AP40"
                and routes._grand_text(lines[0]) == routes._grand_text(stage["name"]))
    if (result["screen"] != "confirm" or len(lines) != 3 or lines[1:] != ["AP40", "风暴罐"]
            or routes._grand_text(lines[0]) != routes._grand_text(stage["name"])):
        return False
    reader = load_reader(str(root))
    stock = str(expected_stock) if expected_stock is not None else "[1-9]"
    for y, pattern in ((369, "风暴罐消耗[：:]1"), (401, "风暴罐持有[：:]" + stock)):
        text, score = reader.read(image[y-20:y+20, 573:852])
        if score < .90 or not re.fullmatch(pattern, "".join(text.split())):
            return False
    return True


def _refill(context, policy, order):
    before = policy.spent.copy()
    override = run_policy.overrides(policy)
    # If the child cannot see the bound policy it must not inherit any
    # unbudgeted desktop priority slots.
    if not is_android():
        override["全局-苹果接续-执行"]["attach"].update({f"slot{i}": "none" for i in range(1, 5)})
    # Never allow StopTask to report an exhausted inventory as a successful
    # root task. Keep the list open and return the stop to the batch owner.
    for name in _REFILL_STOPS:
        override[name] = {"action": {"type": "DoNothing"}, "next": [], "on_error": []}
    detail = context.run_task("全局-苹果接续-执行", pipeline_override=override)
    if (not detail or not detail.status.succeeded or context.tasker.stopping
            or any(context.get_hit_count(node) for node in _REFILL_STOPS)
            or not any(policy.spent == before + Counter([apple]) for apple in order)):
        raise RefillUnconfirmed("冠位补体库存耗尽或未确认单个苹果的使用，已停止")


def enter(tour, stage, day, policy, expected_stock=None, *, fixed_count=None):
    """From a checked terminal to the verified support page of the same quest."""
    scanner = tour.s
    ctx = scanner.context
    root = ctx.get_task_job().job_id
    if routes.grand_target(stage) != stage or (fixed_count is None and stage["stormPods"] != 1):
        raise ValueError("自动清罐只支持每场消耗一个风暴罐的固定冠位关卡")
    if expected_stock is not None and (type(expected_stock) is not int or not 1 <= expected_stock <= 9):
        raise ValueError("未核实本次终端风暴罐库存")

    def verify():
        scanner._check()
        if fixed_count is not None:
            from core.android_session import verify_repeat
            if (not is_android() or verify_repeat(root, policy, fixed_count, None) != stage
                    or policy.storm_exchange is not None):
                raise ValueError("普通冠位任务的关卡或额度已变化")
        elif (not policy or not policy.storm_exchange or policy.storm_exchange.get("stage") != stage
              or policy.storm_exchange.get("day") != day):
            raise ValueError("冠位任务、日期、关卡或资源额度与首次出击不一致，已停止")
        if (not policy or run_policy.ACTIVE.get(root) is not policy or ctx.get_task_job().job_id != root
                or routes.cn_day() != day
                or policy.recovery or policy.seals or any(policy.flame_limits.values())
                or any(n and key not in ORDINARY_APPLES for key, n in policy.apples.items())
                or any(ctx.get_hit_count(node) for node in _REFILL_STOPS)):
            raise ValueError("冠位任务、日期、关卡或资源额度与首次出击不一致，已停止")
        policy.verify()

    verify()
    tour.wait(tour.at_home, "未确认国服终端首页", 12)
    entry, (nodes,), target = routes.navigation(tour.root, stage)
    for node in _ROUTE_HITS:
        if ctx.get_hit_count(node) and not ctx.clear_hit_count(node):
            raise RuntimeError(f"无法重置冠位导航节点「{node}」")
    detail = ctx.run_task(entry, pipeline_override=nodes)
    if not detail or not detail.status.succeeded:
        raise RuntimeError("未能从国服终端进入目标冠位列表")
    verify()

    def words(im, roi, *, line=False):
        return _card_words(im, tour._grand_words(im, roi, line=line))

    selected, quest = tour.open_grand_card(target, day, words=words)
    if selected != stage:
        raise ValueError("冠位导航目标与原关卡不一致")

    # AP can run out before or after the confirmation. Never tap from a
    # polling callback, or retry a persisting button without a confirmed refill.
    confirmed = opening_ap = started = False
    refilled = 0

    def screen(im):
        if scanner._marker("OrdealCall-风暴罐不足", im):
            raise ValueError("风暴罐不足，未补体，已保留现场")
        if scanner._marker("全局-苹果接续-列表", im):
            return _LIST, 0, 0
        prompt = ctx.run_recognition("戴冠战-体力不足", im)
        if prompt and prompt.hit:
            if opening_ap or prompt.box is None:
                return None
            x, y, w, h = prompt.box
            return _OPEN_LIST, x + w // 2, y + h // 2
        if scanner._marker("戴冠战-确定弹窗有打开", im):
            if started:
                return None
            start = ctx.run_recognition("进本-点击任务开始", im)
            if (not start or not start.hit or start.box is None
                    or not _dialog(im, program_root(tour.root), stage, expected_stock)):
                return None
            x, y, w, h = start.box
            return _START, x + w // 2, y + h // 2
        if scanner._marker("冠位戴冠战-助战确认", im):
            if not confirmed:
                raise ValueError("未确认目标冠位关卡和风暴罐消耗，停在助战页")
            return _SUPPORT, 0, 0

    while True:
        state, x, y = tour.wait(screen, "未确认目标冠位关卡、消耗或助战页", 12)
        verify()
        if routes.grand_stage(quest, day) != stage:
            raise ValueError("冠位关卡开放条件或消耗已变更")
        if state == _SUPPORT:
            return stage
        if state == _START:
            tour.tap(x, y)
            confirmed = started = True
            continue
        order = budget_order({}, policy)
        if not order:
            raise RefillUnconfirmed("AP 不足且本次未授权苹果或剩余额度已用尽，已停止")
        if refilled >= 4:  # Even four copper apples restore the full 40 AP.
            raise RefillUnconfirmed("本场补体后仍显示 AP 不足，已停止")
        if state == _OPEN_LIST:
            tour.tap(x, y)
            opening_ap = True
        else:
            _refill(ctx, policy, order)
            refilled += 1
            opening_ap = started = False
