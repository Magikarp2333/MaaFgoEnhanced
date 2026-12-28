"""主界面活动列表以实测图案位移维护目标位置，不能假定每次滑动恰好一行。"""
from dataclasses import dataclass


FIRST_ROW_Y = 379
ROW_SPACING = 170
LAST_VISIBLE_Y = 575


@dataclass
class EntryScroll:
    target_y: int
    spacing: int
    last_visible: int

    @classmethod
    def start(cls, index, first=FIRST_ROW_Y, spacing=ROW_SPACING, last=LAST_VISIBLE_Y):
        if type(index) is not int or index < 1:
            raise ValueError(f"「活动处于主界面第几个」需要填写正整数，当前值为 {index}。")
        return cls(first + (index - 1) * spacing, spacing, last)

    @property
    def visible(self):
        return self.target_y <= self.last_visible

    @property
    def anchor_y(self):
        return self.last_visible - (self.last_visible - self.target_y) % self.spacing

    def advance(self, displacement):
        if displacement is None or displacement < 20:
            return False
        self.target_y -= displacement
        return True
