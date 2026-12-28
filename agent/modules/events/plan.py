"""Validated event settings, shared without loading the MaaFramework AgentServer."""
if __package__ and __package__.endswith(".modules.events"):
    from ...battle.core.models import is_slot
    from ...battle.core.tactics import array, fields, label, require
else:
    from battle.core.models import is_slot
    from battle.core.tactics import array, fields, label, require


MODES = {"原生活动-爬塔": "tower", "原生活动-大奥": "ooku",
         "原生活动-巧克力": "chocolate", "原生活动-挖矿": "mine"}


class EventPlan:
    def __init__(self, mode, settings):
        self.mode = mode
        options = {"mine": "items bonuses probe oneClick resets", "chocolate": "side ten skip",
                   "tower": "project", "ooku": "project skip"}
        fields(settings, "limit " + options[mode])
        require(is_slot(settings.get("limit"), 1, 999), "活动次数必须为 1～999")
        for k in ("probe", "oneClick", "ten", "skip"):
            require(type(settings.get(k, False)) is bool, "无效的活动开关")
        self.config = settings
        self.limit = settings["limit"]
        self.side = settings.get("side", "female")
        require(self.side in ("female", "male"), "巧克力类型无效")
        self.items = [label(i) for i in array(settings.get("items", []), 15)]
        self.bonuses = [label(i) for i in array(settings.get("bonuses", []), 3)]
        require(is_slot(settings.get("resets", 0), 0, 99), "重置次数无效")
        if mode == "mine":
            require(bool(self.items or self.bonuses) != settings.get("oneClick", False),
                    "需选择一键挖矿或指定素材")

    def required_icons(self):
        """All possible branches of this configuration, including safe stop conditions."""
        names = {"end"}
        if self.mode == "mine":
            names.update(("board", "result", "insufficient"))
            if self.config.get("oneClick"):
                names.update(("collect", "confirm"))
            else:
                names.update(self.items + self.bonuses)
                if self.bonuses:
                    names.update(("shovel", "hammer", "pickaxe"))
                if self.config.get("resets"):
                    names.update(("reset", "resetConfirm"))
        elif self.mode == "chocolate":
            names.update((self.side, self.side + "Selected", "random", "exchange", "result", "full", "insufficient"))
            if self.config.get("ten"):
                names.update(("ten", "tenSelected"))
        elif self.mode == "tower":
            names.update(("floor", "autoParty", "accept", "go", "battle"))
        else:
            names.update(("next", "path", "go", "battle", "repeat"))
        if self.config.get("skip"):
            names.update(("skip", "skipConfirm"))
        return sorted(names)
