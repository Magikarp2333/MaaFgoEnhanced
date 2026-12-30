"""战斗设置与提醒按根任务去重，不随每场编队会话重建。"""
from threading import RLock

from .battle_settings import BattleSettings


class SkillConfirmationReminders:
    def __init__(self):
        self._lock = RLock()
        self._tasks: dict[int, tuple[str, BattleSettings]] = {}

    def task_started(self, task_id: int, owner: str) -> None:
        with self._lock:
            self._tasks[task_id] = (owner, BattleSettings())

    def settings(self, task_id: int) -> BattleSettings:
        with self._lock:
            if task_id not in self._tasks:
                self._tasks[task_id] = ("", BattleSettings())
            return self._tasks[task_id][1]

    def claim(self, task_id: int) -> bool:
        with self._lock:
            settings = self.settings(task_id)
            if settings.reminded:
                return False
            settings.reminded = True
            return True

    def finish(self, task_id: int) -> None:
        with self._lock:
            self._tasks.pop(task_id, None)

    def stop_owner(self, owner: str) -> None:
        with self._lock:
            for task_id, (task_owner, _) in list(self._tasks.items()):
                if not owner or task_owner in ("", owner):
                    self._tasks.pop(task_id)


skill_confirmation_reminders = SkillConfirmationReminders()
