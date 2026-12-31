"""One fixed CN Grand job. Only confirmed empty inventory can open the shop."""
from dataclasses import dataclass

from ..rewards.refill import RefillUnconfirmed

CAPACITY = 9
MAX_EXCHANGE = 40
PRICE = 10


def usable_pods(energy, policy):
    """Never exchange more than remaining AP and this job's apple allowances can cover."""
    current, maximum = energy
    refill = {"gold": maximum, "silver": maximum // 2, "blue": 40, "copper": 10}
    for item, limit in policy.apples.items():
        current += max(0, limit - policy.spent[item]) * refill[item]
    return min(CAPACITY, current // 40)


@dataclass(frozen=True)
class Offer:
    remaining: int
    balance: int
    price: int = PRICE

    def __post_init__(self):
        if (type(self.remaining) is not int or not 0 <= self.remaining <= MAX_EXCHANGE
                or type(self.balance) is not int or self.balance < 0
                or type(self.price) is not int or self.price != PRICE):
            raise ValueError("风暴罐商店余量、绿方块余额或单价异常")

    def after(self, amount):
        if type(amount) is not int or not 1 <= amount <= min(CAPACITY, self.remaining, self.balance // PRICE):
            raise ValueError("本次风暴罐兑换数量无效")
        return Offer(self.remaining - amount, self.balance - PRICE * amount)


class StormRun:
    """A batch ends before FGO can prompt for a missing pod on continuous entry."""

    def __init__(self, limit, screen, publish):
        if type(limit) is not int or not 1 <= limit <= MAX_EXCHANGE:
            raise ValueError("无效的本次风暴罐授权")
        self.limit, self.screen, self.publish = limit, screen, publish
        self.bought = self.pending = self.end = 0
        self.shop_left = None
        self.closed = False

    def _report(self, stock, **changes):
        self.publish(stormPodsBought=self.bought, manaPrismsSpent=PRICE * self.bought,
                     stormShopRemaining=self.shop_left, stormPodsRemaining=stock,
                     stormPending=self.pending, **changes)

    def _stop(self, reason):
        self.closed = True
        self._report(0, stopReason=reason, completed=self.end)
        return 0

    def next_batch(self, completed):
        if self.closed or self.pending or completed != self.end:
            raise ValueError("清罐场次或兑换结果未核实，不能重试")
        try:
            return self._next(completed)
        except RefillUnconfirmed:
            self.closed = True
            self.publish(stopReason="refill_stopped", completed=completed)
            raise
        except Exception:
            self.closed = True
            self.publish(stopReason="storm_exchange_unconfirmed" if self.pending else "storm_check_failed",
                         stormPending=self.pending, completed=completed)
            raise

    def _next(self, completed):
        stock = self.screen.home(completed)
        if type(stock) is not int or not 0 <= stock <= CAPACITY or (completed and stock):
            raise ValueError("终端库存与已核实胜场不符，请核对风暴罐")
        self._report(stock, completed=completed)
        if stock == 0:
            if self.shop_left == 0:
                return self._stop("storm_depleted")
            if self.bought >= self.limit:
                return self._stop("storm_limit")
            offer = self.screen.open_shop()
            if not isinstance(offer, Offer) or (self.shop_left is not None and offer.remaining != self.shop_left):
                raise ValueError("商店余量已变化，未继续兑换")
            self.shop_left = offer.remaining
            self._report(0)
            if offer.remaining and self.screen.affordable is None:
                raise ValueError("未核实当前 AP，不兑换风暴罐")
            if not offer.remaining or offer.balance < PRICE or not self.screen.affordable:
                self.screen.leave_shop()
                if not offer.remaining:
                    return self._stop("storm_depleted")
                return self._stop("storm_prisms_low" if offer.balance < PRICE else "storm_ap_low")
            stock = min(CAPACITY, self.limit - self.bought, offer.remaining, offer.balance // PRICE,
                        self.screen.affordable, CAPACITY + self.limit - completed)
            expected = offer.after(stock)
            self.screen.prepare(offer, stock)
            # From this point a failed click or a lost reply must not lead to a second order.
            self.pending = stock
            self._report(None)
            receipt = self.screen.confirm(offer, stock)
            if receipt != expected:
                raise ValueError("绿方块扣款或商店余量未核实，请手动核对，未重试")
            self.screen.leave_shop()
            owned = self.screen.stock()
            if type(owned) is not int or owned != stock:
                raise ValueError("兑换后终端的风暴罐数不符，未重试")
            self.shop_left = expected.remaining
            self.bought += stock
            self.pending = 0
            self._report(stock)
        if completed + stock > CAPACITY + self.limit:
            raise ValueError("超出预检的出击上限")
        self.screen.enter(stock)
        self.end = completed + stock
        return stock
