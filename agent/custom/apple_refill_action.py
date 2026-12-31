from time import monotonic, sleep

import numpy as np

from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction
from maa.event_sink import NotificationType
from maa.tasker import TaskerEventSink

if __package__ and __package__.endswith(".custom"):
    from ..modules.rewards import android_refills, refill
    from . import mfaalog
else:
    import sys
    from pathlib import Path

    _agent = str(Path(__file__).resolve().parents[1])
    if _agent not in sys.path:
        sys.path.insert(0, _agent)
    from modules.rewards import android_refills, refill
    import mfaalog


# 保留旧动作的导入入口。
APPLE_NAMES = refill.APPLE_NAMES
ORDINARY_APPLES = refill.ORDINARY_APPLES
PREFIX = refill.PREFIX
STOCK = refill.STOCK
RefillUnconfirmed = refill.RefillUnconfirmed
ListUnconfirmed = refill.ListUnconfirmed
priority_order = refill.priority_order


def _active_policies():
    if __package__ and __package__.endswith(".custom"):
        from ..core.run_policy import ACTIVE
    else:
        from core.run_policy import ACTIVE
    return ACTIVE


def _policy_for(action):
    limited = getattr(action, "limited_policy", None)
    if limited is not None:
        return limited
    policies = _active_policies()
    return policies.get(action.context.get_task_job().job_id) if policies else None


@AgentServer.tasker_sink()
class AppleLimitLifecycle(TaskerEventSink):
    def on_tasker_task(self, tasker, noti_type, detail):
        if noti_type in (NotificationType.Succeeded, NotificationType.Failed):
            android_refills.finish(detail.task_id)


def apple_row_disabled(image, y, tolerance):
    """国服 1280×720 列表，按图标顶边定位两块无字背景。"""
    # 两套色板最近的通道差为 65，容差不能让两组区间重叠。
    if type(tolerance) is not int or not 0 <= tolerance <= 32:
        raise RefillUnconfirmed("苹果行色差容限应为 0 至 32 的整数")
    if image.shape != (720, 1280, 3) or not 110 <= y <= 566 - 101:
        raise ListUnconfirmed("苹果列表行不完整")
    # 翻底时银、蓝、铜图标顶边分别为 148、296、442。采样名称右侧和回复量右侧。
    # 国服 PNG/JPEG 实测中位数跨帧偏差不超过 2，灰显约为正常亮度的 40%。
    # 容差可通过执行节点 attach.row_color_tolerance 调整。用底栏排除整屏变暗，
    # 即使所有苹果都灰显，也不需要依赖另一个可用行。
    def matches(patch, bgr):
        return np.max(np.abs(np.median(patch, axis=(0, 1)) - bgr)) <= tolerance

    if not matches(image[582:617, 490:520], [110, 86, 55]):
        raise ListUnconfirmed("苹果列表底栏颜色异常")
    upper = image[y + 8:y + 36, 620:760]
    lower = image[y + 58:y + 90, 850:945]
    if matches(upper, [218, 234, 241]) and matches(lower, [162, 143, 109]):
        return False
    if matches(upper, [87, 94, 96]) and matches(lower, [65, 58, 44]):
        return True
    raise ListUnconfirmed("苹果列表行未匹配可用或灰显底色")


class AppleRefill:
    def __init__(self, context, row_color_tolerance):
        self.row_color_tolerance = row_color_tolerance
        self.limited_policy = None
        self.cn = False
        self.context = context
        self.controller = context.tasker.controller

    def task(self, name, override=None):
        if self.context.tasker.stopping:
            raise RefillUnconfirmed("任务已停止")
        result = self.context.run_task(PREFIX + name, override)
        if result is None or not result.status.succeeded:
            raise RefillUnconfirmed(name)

    def recognize(self, name, image, **params):
        node = PREFIX + name
        override = {node: {"recognition": {"param": params}}} if params else None
        result = self.context.run_recognition(node, image, override)
        return result if result and result.hit else None

    def list_frame(self):
        if self.context.tasker.stopping:
            raise RefillUnconfirmed("任务已停止")
        image = self.controller.post_screencap().wait().get()
        title = self.recognize("列表", image) if image is not None else None
        if not title or not title.best_result:
            raise ListUnconfirmed("未识别到体力回复道具列表")
        self.cn = title.best_result.text.strip().startswith("行")
        return image

    def wait_for_list(self, read):
        """只重读画面，等待期间不重复滑动或选择道具。"""
        deadline = monotonic() + 3.0
        while True:
            if self.context.tasker.stopping:
                raise RefillUnconfirmed("任务已停止")
            try:
                return read()
            except ListUnconfirmed:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise
                sleep(min(0.25, remaining))

    def read_page_stock(self, apple, *, maximize, require_found=False, require_available=False):
        def read():
            nonlocal require_found
            image = self.list_frame()
            try:
                row = self.stock(apple, image, maximize=maximize)
            except ListUnconfirmed:
                # 已看到图标但库存不明，后续帧丢失图标也不能当作耗尽。
                require_found = True
                raise
            if require_available and (row is None or row[0] == 0):
                raise ListUnconfirmed(f"重新定位 {apple} 时库存未获确认")
            if require_found and row is None:
                raise ListUnconfirmed(f"未定位到 {apple}，无法确认库存")
            return image, row

        return self.wait_for_list(read)

    def stock(self, apple, image, *, maximize=False, verify_count=False):
        """未定位返回 None。定位后返回 (库存, 点击框)，未读库存或灰显无点击框时对应项为 None。"""
        template = "apple_stone.png" if apple == "colorful" else f"apple_{apple}.png"
        icon = self.recognize("道具图标", image, template=template)
        if icon is None:
            return None
        x, y, w, h = icon.box
        if self.cn and apple in ORDINARY_APPLES:
            if apple_row_disabled(image, y, self.row_color_tolerance):
                return None, None  # 暂不可用，不推断库存为零
            if not verify_count and (apple != "copper" or not maximize):
                return None, [x, y, w, h]
        if verify_count:
            # CN 720p: at the top the gold and silver icons begin at y=271/418.
            # Run detection as well as recognition, confined to the current row.
            count = self.recognize("持有数量", image, roi=[775, max(105, y - 8), 214, 59],
                                   only_rec=False, threshold=refill.MIN_CONFIDENCE, expected="^" + STOCK.pattern + "$")
            if (not count or len(count.filtered_results) != 1 or not count.best_result
                    or not refill.MIN_CONFIDENCE <= count.best_result.score <= 1):
                raise RefillUnconfirmed(f"{apple} 持有数量不明确，已停止补体")
        else:
            count = self.recognize("持有数量", image, roi=[775, max(112, y - 3), 200, 45])
        text = count.best_result.text if count and count.best_result else ""
        owned = refill.parse_stock(text, apple, cn=self.cn)
        return owned, [x, y, w, h]

    def verify_reserve(self, apple, box, reserves):
        """Use two new captures. A cached, gray or unreadable row never authorizes spending."""
        refill.require_protected_apple(apple, reserves)
        readings = []
        region = self.cn
        for i in range(2):
            if i:
                sleep(.2)
            image = self.list_frame()
            row = self.stock(apple, image, verify_count=True)
            readings.append(refill.checked_stock(apple, row, box, same_region=self.cn == region))
        allowed = refill.above_reserve(apple, readings, reserves)
        mfaalog.info(f"[苹果接续] {apple} 两次确认库存 {readings[0]}，保留 {reserves[apple]}")
        return allowed

    def consume(self, apple, box, maximize=False, stock=None):
        override = refill.selection(apple, box, maximize=maximize, stock=stock)
        policy = _policy_for(self)
        if policy:
            if maximize:
                raise RefillUnconfirmed("本机额度不允许批量使用补体道具")
            if policy.refill_reserves:
                if not self.verify_reserve(apple, box, policy.refill_reserves):
                    return False
            limited = getattr(self, "limited_policy", None) is not None
            if limited or policy.refill_reserves or getattr(policy, "storm_exchange", None):
                override[PREFIX + "确认文字"]["recognition"]["param"].update(
                    refill.single_confirmation(apple, cn=self.cn))
            if limited:
                android_refills.reserve(self.context, policy, apple)
                if getattr(self, "project_limited", False):
                    if __package__ and __package__.endswith(".custom"):
                        from ..battle.runtime.progress import publish
                    else:
                        from battle.runtime.progress import publish
                    publish(spent=dict(policy.spent))
            else:
                policy.reserve(apple, policy.apples.get(apple, 0))
        mfaalog.info(f"[苹果接续] 核对并使用 {apple}")
        self.task("选择道具", override)
        return True

    def refill(self, preferred, *, order=None, maximize=False, depleted=None):
        policy = _policy_for(self)
        protected = bool(policy and policy.refill_reserves)
        custom = order is not None
        order = refill.refill_order(preferred, order, maximize=maximize, protected=protected)
        if depleted is None:
            depleted = set()
        self.wait_for_list(self.list_frame)
        frames = {}
        position = None
        for apple in order:
            if apple in depleted:
                continue
            # 铜、青位于下半段。优先翻到目标页，避免每次补体力都先归顶。
            for page in refill.pages_for(apple):
                if page not in frames:
                    self.task(page)
                    position = page
                    frames[page], row = self.read_page_stock(apple, maximize=maximize)
                else:
                    try:
                        row = self.stock(apple, frames[page], maximize=maximize)
                    except ListUnconfirmed:
                        if position != page:
                            self.task(page)
                            position = page
                        frames[page], row = self.read_page_stock(apple, maximize=maximize, require_found=True)
                if row is None and custom and self.cn and apple == "copper" and page == "列表翻底":
                    # 赤铜果实在国服最后一行，归顶后无法看到。复核列表，仍缺图标才补划一次。
                    image, row = self.read_page_stock(apple, maximize=maximize)
                    if row is None:
                        mfaalog.info("[苹果接续] 未看到赤铜果实，重新翻到列表底部")
                        self.task(page)
                        image, row = self.read_page_stock(apple, maximize=maximize, require_found=True)
                    position = page
                    frames[page] = image
                if row is not None:
                    break
            if row is None:
                if not custom:
                    continue
                page = position
                frames[page], row = self.read_page_stock(apple, maximize=maximize, require_found=True)
            if refill.stock_depleted(apple, row, protected=protected):
                depleted.add(apple)
                continue
            if position != page:
                self.task(page)
                position = page
                frames[page], row = self.read_page_stock(apple, maximize=maximize, require_available=True)
            if row[1] is None:
                if protected:
                    raise RefillUnconfirmed(f"{apple} 重新定位后无法复核库存")
                mfaalog.info(f"[苹果接续] {apple} 列表行灰显，本次跳过")
                continue
            if maximize and apple == "copper" and row[0] > 1:
                self.consume(apple, row[1], maximize=True, stock=row[0])
            else:
                if self.consume(apple, row[1]) is False:
                    continue  # Two agreeing readings confirmed the floor. Try the next allowed fruit.
            return
        self.task("普通苹果耗尽")


@AgentServer.custom_action("refill_with_other_apples")
class RefillWithOtherApples(CustomAction):
    def run(self, context, argv):
        node = context.get_node_data(argv.node_name) or {}
        settings = node.get("attach", {})
        preferred = settings.get("preferred")
        if not isinstance(preferred, str) or preferred not in (*APPLE_NAMES, "custom"):
            return CustomAction.RunResult(success=False)
        try:
            if settings.get("reserve_required"):
                policy = _active_policies().get(context.get_task_job().job_id)
                if preferred != "custom" or not policy or not policy.refill_reserves:
                    raise RefillUnconfirmed("本次任务的库存保护设置未绑定，已停止补体")
            action = AppleRefill(context, settings.get("row_color_tolerance", 8))
            action.limited_policy = android_refills.limited_policy(context, settings)
            action.project_limited = settings.get("project_limited") is True
            if preferred == "custom":
                budget = _policy_for(action)
                limited = budget is not None
                order = refill.budget_order(settings, budget)
                # 只保留当前刷本任务里 OCR 明确读到零的道具。
                root = context.get_task_job().job_id
                if getattr(self, "_root", None) != root:
                    self._root = root
                    self._depleted = set()
                action.refill(preferred, order=order, maximize=not limited and settings.get("maximize") is True,
                              depleted=self._depleted)
            else:
                action.refill(preferred)
        except RefillUnconfirmed as error:
            if not context.tasker.stopping:
                mfaalog.warning(f"[苹果接续] {error}")
            return CustomAction.RunResult(success=False)
        return CustomAction.RunResult(success=True)
