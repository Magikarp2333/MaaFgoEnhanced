"""Single-step event decisions from lazily supplied evidence. Only the executor confirms transitions."""
from dataclasses import dataclass

from .plan import EventPlan


@dataclass(frozen=True)
class Step:
    name: str
    point: tuple | None = None
    terminal: bool = False


def cell(row, column):
    # Four rows and seven columns in a 1280x720 capture.
    return round(661 + column*131/1.5), round(293 + row*130/1.5)


def mine_target(frame, items, bonuses, lookup, probe=False, *, locate):
    """Ordered material priority. A bonus is revealed by excavating its four neighbours."""
    for name in items:
        point = locate(frame, lookup(name), (617, 250, 612, 347))
        if point:
            x, y = point
            return cell(min(3, (y-250)*4//347), min(6, (x-617)*7//612))
    if not bonuses:
        return None
    tools = [lookup(name) for name in ("shovel", "hammer", "pickaxe")]
    hidden = set()
    for i in range(4):
        for j in range(7):
            x, y = cell(i, j)
            if any(locate(frame, t, (x-42, y-42, 84, 84)) for t in tools):
                hidden.add((i, j))
    for name in bonuses:
        for i in range(3):
            for j in range(6):
                x, y = cell(i, j)
                adjacent = [(i+a, j+b) for a in (0, 1) for b in (0, 1)]
                if locate(frame, lookup(name), (x, y, 87, 87)):
                    for pos in adjacent:
                        if pos in hidden:
                            return cell(*pos)
    if probe:
        for i in range(3):
            for j in range(6):
                if all((i+a, j+b) in hidden for a in (0, 1) for b in (0, 1)):
                    return cell(i+1, j+1)


class EventState(EventPlan):
    def __init__(self, mode, settings):
        super().__init__(mode, settings)
        self.completed = self.resets = 0
        self.stage = "start"

    @property
    def action_budget(self):
        return 80 * self.limit + 2 * self.config.get("resets", 0) + 10

    def next_step(self, hit, find_tile):
        """Use the current frame only. Read expensive template matches in priority order."""
        def first(*names):
            return next((Step(name, p) for name in names if (p := hit(name))), None)

        if self.completed >= self.limit:
            return Step("limit", terminal=True)
        if hit("end"):
            return Step("end", terminal=True)
        if self.mode == "mine":
            if hit("insufficient"):
                return Step("insufficient", terminal=True)
            if self.stage == "result":
                return first("result")
            if self.stage in ("confirm", "resetConfirm"):
                return first(self.stage)
            if hit("board"):
                if self.config.get("oneClick"):
                    return first("collect")
                point = find_tile()
                if point:
                    return Step("tile", point)
                if self.resets >= self.config.get("resets", 0):
                    return Step("no_targets", terminal=True)
                return first("reset")
        elif self.mode == "chocolate":
            for name in ("full", "insufficient"):
                if hit(name):
                    return Step(name, terminal=True)
            if self.stage == "start":
                return first("random") if hit(self.side + "Selected") else first(self.side)
            if self.stage == "exchange":
                if self.config.get("ten") and not hit("tenSelected"):
                    return first("ten")
                return first("exchange")
            if self.stage == "result":
                if hit(self.side + "Selected") and hit("random"):
                    return Step("received")
                return first("result", "skipConfirm", "skip") if self.config.get("skip") else first("result")
        else:
            if self.stage == "battle" and hit("battle"):
                return Step("fight")
            if self.mode == "tower":
                return first({"start": "floor", "party": "autoParty", "accept": "accept", "go": "go"}.get(
                    self.stage, "battle"))
            if self.config.get("skip"):
                story = first("skipConfirm", "skip")
                if story:
                    return story
            if hit("repeat"):
                return Step("repeat", terminal=True)
            if self.stage == "start":
                return first("next", "path")
            if self.stage == "go":
                return first("go")

    def advance(self, step):
        if step.name in ("fight", "received") or self.mode == "mine" and step.name == "result":
            self.completed += 1
            self.stage = "start"
        elif step.name == "resetConfirm":
            self.resets += 1
            self.stage = "start"
        else:
            self.stage = {"floor": "party", "autoParty": "accept", "accept": "go", "go": "battle",
                          "next": "go", "random": "exchange", "exchange": "result", "collect": "confirm",
                          "confirm": "result", "tile": "result", "reset": "resetConfirm"}.get(step.name, self.stage)
