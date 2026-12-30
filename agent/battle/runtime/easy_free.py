"""Short ordinary-card turns for verified, repeatable CN free quest waves."""
from dataclasses import replace
from functools import lru_cache
from itertools import permutations

from ..core.enums import CardColor, PrimitiveKind, Scene
from ..core.models import BattleAction, CardPick, is_slot
from . import free_damage, free_facts

if __package__ and __package__.endswith(".battle.runtime"):
    from ...core.paths import instance_root
    from ...modules.battle import scoring
else:
    from core.paths import instance_root
    from modules.battle import scoring


# CN repeatLast phase 3. The HP tuples are a prefix of a three-wave map,
# in HUD order (deckId 3, 2, 1). Unlisted waves use the normal strategy.
# XF and Marseille were observed on both accounts. Other entries are Atlas
# JP candidates only: every wave still needs an exact live CN HUD match.
_QUESTS = {
    93000003: ("未确认坐标XC", "map/Fuyuki/大桥.png",
               ((None, 808, 808), (None, 1017, 1007), (1807, 1017, 1421))),
    93000004: ("未确认坐标XD", "map/Fuyuki/鲜红港口.png",
               ((None, 1366, 1407), (1754, 1407, 1407), (1754, 1366, 1407))),
    93000005: ("未确认坐标XE", "map/Fuyuki/骸骨彷徨的教会.png",
               ((1172, 1172, 1607), (1407, 1807, 1407))),
    93000006: ("未确认坐标XF", "map/Fuyuki/烧尽崩塌的校舍.png",
               ((2937, 1754, 1754), (3027, 2407, 2407), (None, 8121, 9533))),
    93000008: ("变动坐标点0号", "map/Fuyuki/大空洞.png",
               ((3763, 3763, 3763), (4988, 5140, 4835))),
    93000101: ("栋雷米", "map/Orleans/贞德诞生之地.png",
               ((None, 959, 959), (None, 1054, 1264), (3808, 1264, 1264))),
    93000103: ("拉沙里泰", "map/Orleans/卢瓦尔河畔.png",
               ((5400, 2764, 2764), (None, 5400, 5400), (8436, 6597, 6597))),
    93000104: ("汝拉", "map/Orleans/太古之森.png",
               ((None, 4000, 4000), (5371, 5766, 5766))),
    93000105: ("里昂", "map/Orleans/死者之城.png",
               ((None, 3808, 3808), (4018, 3209, 3209))),
    93000106: ("蒂耶尔", "map/Orleans/刃物之镇.png",
               ((5400, 5400, 5400), (5700, 6597, 6597))),
    93000107: ("奥尔良", "map/Orleans/命运的堡垒.png",
               ((10368, 4673, 4673), (None, 7068, 7068))),
    93000109: ("马赛", "map/Orleans/毗邻地中海.png",
               ((3598, 3598, 3178), (4058, 2764, 3633), (19666, 4058, 4058))),
    93000110: ("波尔多", "map/Orleans/美酒干杯.png",
               ((5191, 5191, 5191), (None, 6342, 6280), (7033, 7033, 11322))),
}
_DAILY_TITLES = {(target, title): qid for qid, (target, title, _) in _QUESTS.items()}


def _daily_quest(context):
    """Read the actual MXU navigation and support handoff, never the default title alone."""
    try:
        if (context.get_hit_count("关卡选择") != 1
                or context.get_hit_count("关卡选择-确认进入助战界面") != 1):
            return None
        target = context.get_node_data("地图坐标导航")["attach"]["quests"]
        titles = context.get_node_data("关卡选择")["recognition"]["param"]["template"]
        if not isinstance(titles, list) or not titles:
            return None
        name = titles[0].replace("\\", "/")
        folder, _, filename = name.rpartition("/")
        if any(item.replace("\\", "/") != f"{folder}/small/{filename}" for item in titles[1:]):
            return None
        return _DAILY_TITLES.get((target, name))
    except (AttributeError, KeyError, TypeError, RuntimeError, ValueError):
        return None


def for_battle(param, share, context=None, *, root=None):
    """Use verified weekly/daily navigation or an explicitly supplied quest ID."""
    if param.get("weekly_native") is True:
        proof = (share or {}).get("_maaWeekly")
        if not isinstance(proof, dict) or proof.get("phase") != 3:
            return None
        quest = proof.get("questId")
    elif "easy_free_quest_id" in param:
        quest = param["easy_free_quest_id"]
    else:
        quest = _daily_quest(context) if context is not None else None
    if type(quest) is int and quest in _QUESTS:
        return EasyFree(quest, root if root is not None else instance_root())
    return None


class EasyFree:
    """A fresh main-screen observation authorizes just the matching command hand."""

    def __init__(self, quest, root=None):
        self.quest = quest
        self.root = root
        self.training = None
        self.forecast = None
        self.returned = None
        self.applied = (None, ())
        self.proposal = None
        self.boosts = ()
        self.gauges = {}
        self.finishing = None
        self.waves = _QUESTS[quest][2]
        self.wave = 0
        self.turn = None
        self.hp = {}

    def observe(self, turn, observation):
        previous, self.turn = self.turn, None
        if observation is None:
            return False
        wave, hp = observation
        if wave == self.wave + 1 and wave <= len(self.waves):
            expected = self.waves[wave-1]
            if hp != {i: value for i, value in enumerate(expected, 1) if value is not None}:
                return False
        elif wave == self.wave and previous is not None and turn == previous + 1:
            # A repeat is safe only if the last hand actually made progress.
            if hp == self.hp or any(not 0 < value <= self.hp.get(slot, 0) for slot, value in hp.items()):
                return False
        else:
            return False
        self.wave, self.hp, self.turn = wave, hp, turn
        return True

    def _party(self, runtime, ids):
        if self.training is None:
            self.training = {}
            # Resolve training once per battle and only for confirmed owned
            # members. A borrowed copy must not inherit the player's stats.
            formation = runtime.initial_formation
            if self.root and formation:
                try:
                    if __package__.endswith(".battle.runtime"):
                        from ...battle_editor.farm.box import load_box
                    else:
                        from battle_editor.farm.box import load_box
                    box = load_box(self.root)["servants"]
                    for slot in formation.slots[:3]:
                        if slot.status == "identified" and slot.is_support is False:
                            sid = slot.servant_id
                            self.training[slot.slot, sid] = box.get(int(sid))
                except Exception as exc:
                    runtime.decider.logger.warning(f"[低难自由本] 练度不可用，使用基础攻击力：{type(exc).__name__}")
        return {slot: free_facts.trained(sid, self.training.get((slot, sid)))
                for slot, sid in enumerate(ids, 1)}

    def _prepare(self, runtime, state, target):
        self.forecast, self.boosts, self.gauges = None, (), {}
        ids = free_damage.lineup(state)
        if not ids or target not in self.hp or max(self.hp.values()) <= 2000:
            return
        party = self._party(runtime, ids)
        if not all(party.values()) or not free_facts.formula():
            return
        self.forecast = free_damage.Forecast(self.quest, self.wave, self.hp, target, party)
        # Keep the existing face-only path on small packs. Do not scan
        # charge gauges on ordinary turns with no applicable charge skill.
        if self.returned == self.turn or max(self.hp.values()) < 5000:
            return
        self.boosts = tuple(free_damage.usable_boosts(
            state, party, runtime.decider.skill_policy, runtime.profile))
        if runtime.decider.card_policy.np_first:
            from ..perception.battle_hud import easy_free_charge
            for _, boost, affects in self.boosts:
                for slot in affects:
                    if boost.charge and party[slot].np and slot not in self.gauges:
                        self.gauges[slot] = easy_free_charge(
                            runtime.ctx, runtime._observation_image, runtime._hud_ocr, slot)

    def _finish(self, runtime, state, observation):
        """Only Lyon's observed boss formation can shorten a normal third wave."""
        from ..perception import battle_hud
        ids = free_damage.lineup(state)
        if (not ids or observation[1] != {1: 40150, 2: 8264, 3: 8264}
                or observation[2] not in observation[1] or not runtime.decider.card_policy.np_first):
            return None
        self._party(runtime, ids)
        party = {i: free_facts.finisher(sid, self.training.get((i, sid)))
                 for i, sid in enumerate(ids, 1)}
        if not all(party.values()) or not free_facts.formula():
            return None
        normal = runtime.decider.decide(state, turn_index=runtime._turn_index)
        if (not normal.servant_skills or normal.master_skills or normal.skill_sequence
                or normal.order_change or normal.target_enemy is not None):
            return None
        forecast = free_damage.Forecast(self.quest, 3, observation[1], observation[2], party)
        args = (runtime.ctx, runtime._observation_image, runtime._hud_ocr)
        gauges = {i: battle_hud.easy_free_charge(*args, i)
                  for i, member in party.items() if member.np and member.np.aoe}

        @lru_cache(maxsize=1)
        def healthy():
            health = battle_hud.easy_free_party_health(*args)
            return len(health) == 3 and all(type(h) is int and h > 5000 for h in health)

        choice = free_damage.finish_subset(forecast, state, runtime.decider.skill_policy, runtime.profile,
                                           normal.servant_skills, gauges, healthy)
        if not choice or runtime.ctx.tasker.stopping:
            return None
        slot, skills, hits = choice
        self.finishing = runtime._settled_count, ids, slot, party[slot].np.color
        runtime.decider.logger.info(f"[低难自由本] 里昂末波 全体宝具={slot} 预计伤害={hits} "
                                    f"技能={len(normal.servant_skills)}→{len(skills)}")
        return replace(normal, servant_skills=skills, rationale_tag="easy_free:finish")

    def _finish_hand(self, runtime, state):
        _, ids, slot, color = self.finishing
        cards = [c for c in state.np_cards if c.servant_slot == slot]
        ready = (len(cards) == 1 and free_damage.lineup(state) == ids and cards[0].available
                 and not cards[0].blocked_reason and cards[0].confidence.passes(.8)
                 and cards[0].owner_confidence.passes(.8) and cards[0].owner_servant_id == ids[slot-1]
                 and (cards[0].color is None or cards[0].color.value == color))
        # The main HUD only justified reducing the queue. It never authorizes
        # a blind NP selection. Fill from the newly observed hand after buffs.
        return runtime.decider.decide(replace(state, np_cards=tuple(cards) if ready else ()),
                                      turn_index=runtime._turn_index)

    def _recheck(self, runtime, state, observation):
        """After returning from the hand, consume this proposal exactly once."""
        proposal, self.proposal = self.proposal, None
        prediction = self.forecast
        self.boosts = ()
        if (not proposal or not prediction or runtime.ctx.tasker.stopping
                or observation != (self.wave, self.hp, prediction.target)
                or free_damage.lineup(state) != tuple(m.sid for m in prediction.party.values())):
            self.turn = None
            return ()
        for action, boost, affects in free_damage.usable_boosts(
                state, prediction.party, runtime.decider.skill_policy, runtime.profile):
            if action != proposal.skill:
                continue
            if proposal.charge_slot:
                from ..perception.battle_hud import easy_free_charge
                slot = proposal.charge_slot
                value = easy_free_charge(runtime.ctx, runtime._observation_image, runtime._hud_ocr, slot)
                if (slot not in affects or value != self.gauges.get(slot)
                        or type(value) is not int or not 0 <= value < 100 <= value + boost.charge):
                    return ()
            self.selected_boost = (boost, affects)
            return (action,)
        return ()

    def confirm_skill(self, runtime, skill):
        """An automatic skill may have been skipped despite successful execution."""
        from ..perception.config import SERVANT_SKILL_CD_NODE
        image = runtime._skill_frontline_observation[1]
        node = SERVANT_SKILL_CD_NODE.format(servant_slot=skill.servant_slot, skill_index=skill.skill_index)
        if image is not None and runtime._skill_cd_hit(node, image) is True:
            self.applied = self.selected_boost

    def _damage_choice(self, runtime, state):
        self.proposal = None
        if not self.forecast or free_damage.lineup(state) != tuple(
                m.sid for m in self.forecast.party.values()):
            return None
        policy = runtime.decider.card_policy
        choice = self.forecast.choose(state, runtime.profile, policy.np_first, self.boosts, self.gauges,
                                      self.applied)
        if not choice:
            return None
        tag = "easy_free:damage"
        if choice.skill and self.returned != self.turn:
            self.proposal = choice
            tag = "easy_free:preview"
        runtime.decider.logger.info(
            f"[低难自由本] 波次={self.wave} 预计剩余HP={choice.remaining} "
            f"补强={choice.skill} 充能槽={choice.charge_slot} 出牌={choice.picks}")
        return BattleAction(None, choice.picks, rationale_tag=tag)

    def decide(self, runtime, state):
        turn = runtime._settled_count
        profile = runtime.profile
        if state.scene is Scene.MAIN_BATTLE:
            if self.finishing and self.finishing[0] == turn:
                return BattleAction(None, (), rationale_tag="easy_free:already_prepared")
            from ..perception.battle_hud import easy_free_wave
            observation = None
            if state.scene_confidence.passes(profile.min_scene_confidence):
                try:
                    lyon = (self.quest == 93000105 and self.wave == 2 and self.turn == turn - 1
                            and self.finishing is None and free_damage.lineup(state) is not None)
                    observation = easy_free_wave(runtime.ctx, runtime._observation_image, runtime._hud_ocr,
                                                 max_wave=3 if lyon else len(self.waves), include_target=True)
                    if lyon and observation and len(observation) == 3 and observation[0] == 3:
                        self.turn = None
                        return self._finish(runtime, state, observation)
                except Exception as exc:
                    runtime.decider.logger.warning(f"[低难自由本] 敌人核验失败，沿用常规策略：{type(exc).__name__}")
            if self.returned == turn:
                try:
                    actions = self._recheck(runtime, state, observation)
                except Exception as exc:
                    runtime.decider.logger.warning(f"[低难自由本] 补强复核失败，取消施法：{type(exc).__name__}")
                    actions = ()
                return BattleAction(None, (), servant_skills=actions, rationale_tag="easy_free:rechecked")
            self.proposal, self.forecast = None, None
            self.applied = (None, ())
            if self.observe(turn, observation[:2] if observation else None):
                if len(observation) == 3:
                    try:
                        self._prepare(runtime, state, observation[2])
                    except Exception as exc:
                        self.forecast = None
                        runtime.decider.logger.warning(f"[低难自由本] 跳过估伤：{type(exc).__name__}")
                runtime.decider.logger.info(f"[低难自由本] {self.quest} 波次={self.wave} HP={self.hp} 跳过自动技能")
                return BattleAction(None, (), rationale_tag="easy_free:no_auto_skills")
        elif self.finishing and self.finishing[0] == turn and state.command_ready(profile.min_scene_confidence):
            return self._finish_hand(runtime, state)
        elif self.turn == turn and state.command_ready(profile.min_scene_confidence):
            cards = [c for c in state.cards if c.can_attack and c.color is not CardColor.UNKNOWN
                     and is_slot(c.ui_slot, 1, 5) and c.confidence.passes(profile.min_card_confidence)]
            if len(cards) >= 3 and len({c.ui_slot for c in cards}) == len(cards):
                try:
                    choice = self._damage_choice(runtime, state)
                    if choice:
                        return choice
                except Exception as exc:
                    runtime.decider.logger.warning(f"[低难自由本] 沿用普通选卡：{type(exc).__name__}")
                picks = self._faces(cards, state, runtime.decider.card_policy)
                runtime.decider.logger.info(f"[低难自由本] {self.quest} 波次={self.wave} 优先普通卡")
                return BattleAction(None, picks, rationale_tag="easy_free:faces")
        return None

    def _faces(self, cards, state, policy):
        # Consecutive attacks by one servant can overkill a defeated target.
        # Break up the chain against groups, but retain native scoring on one enemy.
        def score(order):
            changes = sum(is_slot(a.owner_slot, 1, 3) and is_slot(b.owner_slot, 1, 3)
                          and a.owner_slot != b.owner_slot
                          for a, b in zip(order, order[1:]))
            picks = tuple(CardPick(PrimitiveKind.SELECT_CARD, c.ui_slot) for c in order)
            return min(changes, len(self.hp)-1), scoring.native_card_score(picks, state, policy)

        order = max(permutations(cards, 3), key=score)
        picks = tuple(CardPick(PrimitiveKind.SELECT_CARD, c.ui_slot) for c in order)
        return scoring.prefer_higher_crit(picks, tuple(cards))
