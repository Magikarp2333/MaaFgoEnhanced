"""每张呼符应且只能收到一次单次完成确认。"""
from dataclasses import dataclass


def summon_count(value) -> int | None:
    if isinstance(value, bool) or not str(value).isdigit() or not 1 <= int(value) <= 9999:
        return None
    return int(value)


@dataclass
class TicketBatch:
    count: int
    completed: int = 0

    def confirm(self, succeeded: bool, done_hits: int) -> bool:
        """二回召唤仍只消耗一张。确认失败不增加计数，由执行层原地停止。"""
        if not succeeded or done_hits != 1 or self.completed >= self.count:
            return False
        self.completed += 1
        return True
