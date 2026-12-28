"""Per-battle state. Only the MaaFgo runtime performs skills, swaps and card clicks."""
from .progress import publish, update_cards
from ..core.enums import Scene
from ..core.grand import class_rows, outgoing_slot
from ..core.models import (BattleAction, MasterSkillAction, OrderChangeAction,
                           RetireAction, ServantSkillAction, TurnPlan)
from ..core.tactics import WaveCursor, candidates, check_condition, choose, require
from ..core.validator import skip_unusable_servant_skills, validate_main_action
from ..perception import perception, tactical as vision


class TacticalRun:
    def __init__(self, runtime, data):
        self.runtime = runtime
        self.data = data
        self.grand = data.get("grand") or {}
        self.cursor = WaveCursor()
        self.directive = {}
        self.waits = 0
        self.waiting = self.overflow = self.prepared = False
        self.index = None
        self.executing_steps = False

    @property
    def order(self):
        self.runtime._ensure_member_tracking()
        return tuple(i+1 for i in self.runtime._member_order)

    @property
    def override(self):
        return self.waiting or self.overflow

    def resolve(self, index, scene):
        if self.prepared:
            require(scene is Scene.COMMAND_SELECTION, "已释放技能，不能重新进入本回合")
            return self.index
        r = self.runtime
        if self.data.get("waves"):
            previous = self.cursor.wave
            planned = index
            index = self.cursor.locate(self.data, r._confirm_wave(scene))
            if index is not None and index > planned:
                skipped = r.decider.plan.turns[planned:index]
                require(not any(t.order_change or any(isinstance(step, RetireAction) for step in t.skill_sequence)
                                for t in skipped), "跳过的回合包含换人或退场，后续成员身份无法确认")
                choices = r.decider.plan.special_choices
                if choices.configured:
                    for turn in skipped:
                        r._choice_dispatcher(choices).check_skipped(turn, BattleAction(None, ()), r._semantic_roster())
            if self.cursor.wave != previous:
                self.waits = 0
        turns = self.data.get("turns", [])
        self.overflow = index is None or index >= len(r.decider.plan.turns)
        if self.overflow:
            extras = self.data.get("extra", [])
            wave = self.cursor.wave
            if 1 <= wave <= len(extras):
                self.directive = extras[wave-1]
            elif turns and not wave:
                self.directive = {k: v for k, v in turns[-1].items() if k in ("cards", "mode", "relaxCrit")}
            else:
                self.directive = {}
            index = len(r.decider.plan.turns)
        else:
            self.directive = turns[index] if index < len(turns) else {}
        if scene is Scene.COMMAND_SELECTION:
            require(not any(self.directive.get(k) for k in ("blocks", "wait", "autoSwap")),
                    "条件策略必须从战斗主界面启动")
        self.index = index
        publish(wave=self.cursor.wave or None, planIndex=index, waitingTurns=self.waits)
        return index

    def settled(self):
        self.prepared = False
        if self.waiting:
            self.waiting = False
            self.waits += 1
            return self.index
        self.waits = 0
        self.cursor.played += 1
        return self.index + 1

    def _main(self):
        r = self.runtime
        require(not r.ctx.tasker.stopping, "stopped")
        state = r._observe(settle_main=True)
        require(state.scene is Scene.MAIN_BATTLE, "未确认战斗主界面")
        return state

    def _preview(self, rows, gauges=()):
        r = self.runtime
        require(r._open_command_cards(r._skill_frontline_observation[1]) and
                r._wait_until((Scene.COMMAND_SELECTION,), 8.), "无法打开选卡页")
        state = r._observe(settle_main=True)
        require(state.scene is Scene.COMMAND_SELECTION and len(state.cards) == 5, "未确认完整手牌")
        state = vision.enrich(r, state, rows)
        ready = vision.gauge_evidence(r, gauges) if gauges else {}
        for slot in range(1, 4):
            if any(s.startswith(f"np[{slot}]") for s in state.unknown_fields):
                ready[slot, "card"] = None
            else:
                ready[slot, "card"] = any(c.servant_slot == slot and c.available and c.confidence.passes(.8)
                                          for c in state.np_cards)
        require(not r.ctx.tasker.stopping, "stopped")
        back = r.ctx.run_task("战斗_选卡返回主界面")
        require(back and back.status.succeeded and r._wait_until((Scene.MAIN_BATTLE,), 8.), "选卡返回失败")
        if rows:
            require(all(not c.can_attack or c.confidence.passes(.80) for c in state.cards),
                    "部分手牌无法识别，不能推断条件不成立")
        return tuple(candidates(state, self.order)), ready, self._main()

    def _test(self, state, cond):
        numbers, statuses = vision.main_evidence(self.runtime, cond)
        rows, pool, ready = cond.get("cards", []), (), {}
        gauges = [slot for slot, mode, _ in cond.get("ready", ()) if mode == "gauge"]
        if rows or gauges or any(mode == "card" for _, mode, _ in cond.get("ready", ())):
            pool, ready, state = self._preview(rows, gauges)
        ready.update({(slot, "number"): None if num is None else num >= 100 for slot, num in numbers.items()})
        publish(npPercent=numbers, readiness={f"{i}.{mode}": v for (i, mode), v in ready.items()},
                statuses={f"{i}.{k}": v for (i, k), v in statuses.items()})
        ok = check_condition(cond, numbers=numbers, statuses=statuses, pool=pool, ready=ready,
                             grand=self.grand, order=self.order if rows else None)
        require(ok is not None, "条件读数不确定")
        return ok, state

    def _front(self, member):
        r = self.runtime
        position = self.order.index(member) + 1
        if position > 3 or member-1 in r._retired_instances:
            return None
        require(r._initial_servant_ids[member-1] and
                r._initial_servant_ids[member-1] == r.roster_servant_ids[position-1], "成员身份冲突")
        return position

    def _steps(self, state, steps):
        r = self.runtime
        for step in steps:
            require(not r.ctx.tasker.stopping, "stopped")
            if "when" in step:
                hit, state = self._test(state, step["when"])
                if hit:
                    state = self._steps(state, step["steps"])
                continue
            target = step.get("target")
            if "targetMember" in step:
                target = self._front(step["targetMember"])
                if not target:
                    continue
            if "enemy" in step:
                require(r._ensure_enemy_target(step["enemy"]), "选敌失败")
            elif "spell" in step:
                from ..execution.command_spell import cast
                cast(r, step["spell"], target, state)
            else:
                if "skill" in step:
                    slot, key = divmod(step["skill"]-1, 3)
                    slot = self._front(step["member"]) if "member" in step else slot+1
                    if not slot:
                        continue
                    skill = ServantSkillAction(slot, key+1, target)
                    action = BattleAction(None, (), servant_skills=(skill,), skill_sequence=(skill,))
                else:
                    skill = MasterSkillAction(step.get("master", 3), target)
                    swap = OrderChangeAction(*step["swap"]) if "swap" in step else None
                    if swap:
                        require(r.roster_servant_ids[swap.sub_member_idx-1], "未确认候补身份")
                    action = BattleAction(None, (), master_skills=(skill,), order_change=swap,
                                          skill_sequence=(skill, swap) if swap else (skill,))
                live = perception.read_skill_cooldowns(r.ctx, r._observation_image, state)
                action, skipped = skip_unusable_servant_skills(action, live, r.profile)
                if skipped and all(reason.endswith(":cooldown") for reason in skipped):
                    continue
                verdict = validate_main_action(action, live, r.profile)
                require(not skipped and verdict.ok, f"条件技能校验失败 {verdict.reason}")
                self.executing_steps = True
                try:
                    require(r._execute_skills(action), "条件技能执行失败")
                finally:
                    self.executing_steps = False
            state = self._main()
        return state

    def prepare(self, state):
        self.prepared = True
        turn = self.directive
        wait = turn.get("wait")
        if wait:
            hit, state = self._test(state, wait["when"])
            if not hit:
                require(self.waits < wait["limit"], "等待启动条件超限")
                self.waiting = True
                controls = wait.get("controls", [])
                return self._steps(state, controls[self.waits]) if self.waits < len(controls) else state
        if turn.get("autoSwap"):
            back = self.order.index(self.grand["main"]) + 1
            if back > 3:
                pool, _, state = self._preview([])
                slot = outgoing_slot(pool, self.grand, self.order)
                state = self._steps(state, [{"swap": [slot, back]}])
        for block in turn.get("blocks", ()):
            if "when" in block:
                hit, state = self._test(state, block["when"])
                if not hit:
                    continue
            state = self._steps(state, block["steps"])
        return state

    def decide(self, state):
        r = self.runtime
        if state.scene is Scene.COMMAND_SELECTION and not self.waiting:
            rows = self.directive.get("cards", [])
            if self.directive.get("mode") == "grand":
                rows = rows + class_rows(self.grand)
            if rows:
                state = vision.enrich(r, state, rows)
                update_cards(state)
                pool = tuple(candidates(state, self.order))
                picks = choose(pool, rows, self.grand)
                if not picks and self.directive.get("relaxCrit"):
                    picks = choose(pool, rows, self.grand, relax=True)
                if picks:
                    return BattleAction(None, picks, rationale_tag="maaTactics")
                require(not any(row.get("exclude") for row in rows), "无法核实符合排除条件的三张卡，停止出卡")
                # A failed row may keep available NPs but may never click a missing one.
                np_slots = tuple(choice[0]["slot"] for choice in rows[-1]["slots"]
                                 if len(choice) == 1 and choice[0].get("kind") == "np" and "slot" in choice[0])
                return r.decider.decide_turn(state, self.index, TurnPlan(np_order=np_slots))
        if self.override:
            return r.decider.decide_turn(state, self.index, TurnPlan())
        return r.decider.decide(state, turn_index=self.index)
