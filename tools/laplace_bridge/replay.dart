// A narrow, deterministic client of Chaldea's public battle model. All
// protocol slot numbers describe the original six positions, even after swaps.
import 'package:chaldea/app/battle/interactions/_delegate.dart';
import 'package:chaldea/app/battle/models/battle.dart';
import 'package:chaldea/app/battle/utils/battle_logger.dart';
import 'package:chaldea/generated/l10n.dart';
import 'package:chaldea/models/models.dart';
import 'package:tuple/tuple.dart';

typedef _Row = Map<String, dynamic>;

int _number(_Row row, String key, int max, {int min = 1}) {
  final n = row[key];
  if (n is! int || n < min || n > max) throw FormatException('$key 超出范围');
  return n;
}

PlayerSvtData _member(_Row row) {
  if (row['grand_svt'] == true || row['is_npc'] == true || row['ce2'] != null || row['ce3'] != null) {
    throw const FormatException('普通回放不支持冠位、剧情 NPC 或多礼装');
  }
  final servant = db.gameData.servantsById[row['svt_id']];
  if (servant == null) throw FormatException('缺少从者资料 ${row['svt_id']}');
  final skills = (row['skill_ids'] as List).cast<int>();
  final append = (row['append_levels'] as List).cast<int>();
  if (skills.length != 3 || append.length != 5 || append.any((lv) => lv < 0 || lv > 10)) {
    throw const FormatException('需要三项主动技能和五项追加技能等级');
  }
  final actor = PlayerSvtData.svt(servant);
  actor.supportType = row['is_friend'] == true ? SupportSvtType.friend : SupportSvtType.none;
  actor.lv = _number(row, 'lv', 120);
  actor.tdLv = _number(row, 'np_lv', 5);
  actor.hpFou = _number(row, 'hp_fou', 3000, min: 0);
  actor.atkFou = _number(row, 'atk_fou', 3000, min: 0);
  actor.limitCount = _number(row, 'ascension', 4, min: 0);
  actor.appendLvs = append.toList();
  actor.td = servant.groupedNoblePhantasms[1]!.singleWhere((td) => td.id == row['np_id']);
  for (final (i, id) in skills.indexed) {
    final level = _number(row, 'skill_lv${i + 1}', 10, min: 0);
    if ((level == 0) != (id == 0)) throw const FormatException('技能等级与解锁状态不一致');
    actor.skillLvs[i] = level;
    actor.skills[i] = id == 0 ? null : servant.groupedActiveSkills[i + 1]!.singleWhere((s) => s.id == id);
  }
  final gear = row['ce'] as _Row?;
  if (gear != null) {
    final ce = db.gameData.craftEssencesById[gear['ce_id']];
    if (ce == null) throw FormatException('缺少礼装资料 ${gear['ce_id']}');
    actor.equip1 = SvtEquipData(ce: ce, lv: _number(gear, 'lv', 100), limitBreak: gear['is_mlb'] as bool);
  }
  return actor;
}

class _Replay {
  final battle = BattleData();
  final steps = <_Row>[];
  final delegate = BattleDelegate();

  _Replay() {
    battle.options
      ..simulateEnemy = false
      ..simulateAi = false
      ..threshold = 1000
      ..random = 900;
    battle.delegate = delegate;
    delegate.ptRandom = (_) => throw StateError('需要随机选择目标');
    delegate.actWeight = (_) => throw StateError('需要随机效果分支');
    delegate.skillActSelect = (_) => throw StateError('需要额外的技能选项');
    delegate.tdTypeChange = (_, _) => throw StateError('需要选择宝具类型');
  }

  int _front(int slot) {
    final i = battle.onFieldAllyServants.indexWhere((s) => s?.startingPosition == slot);
    if (i < 0) throw StateError('初始 $slot 号位不在前排');
    return i;
  }

  Future<void> _skill(_Row action) async {
    final n = _number(action, 'skill', 3) - 1;
    final master = action['kind'] == 'master';
    if (!master && action['kind'] != 'skill') throw const FormatException('只支持技能和宝具');
    final target = action['target'] as int?;
    battle.playerTargetIndex = target == null ? 0 : _front(target);
    final before = battle.recorder.records.length;
    if (master) {
      if (!battle.canUseMysticCodeSkillIgnoreCoolDown(n)) throw StateError('御主技能无法使用');
      final info = battle.masterSkillInfo[n];
      if (info.skill == null || info.chargeTurn > 0) throw StateError('御主技能缺失或冷却中');
      final swap = action['swap'] as List?;
      final changesParty = info.skill!.functions.any((f) => f.funcType == FuncType.replaceMember);
      if (changesParty != (swap != null)) throw StateError('御主技能与换人指令不匹配');
      if (swap != null) {
        if (swap.length != 2) throw const FormatException('需要指定换人双方');
        delegate.replaceMember = (front, reserves) async {
          final out = front[_front(swap[0] as int)]!;
          final incoming = reserves.singleWhere((s) => s?.startingPosition == swap[1])!;
          if (!out.canOrderChange() || !incoming.canOrderChange()) throw StateError('禁止换人');
          return Tuple2(out, incoming);
        };
      }
      await battle.activateMysticCodeSkill(n);
      delegate.replaceMember = null;
      if (swap != null) {
        final event = battle.recorder.records.skip(before).whereType<BattleOrderChangeRecord>().single;
        if (event.onField.startingPosition != swap[0] || event.backup.startingPosition != swap[1]) {
          throw StateError('实际换人结果与指定位置不符');
        }
      }
    } else {
      final slot = _number(action, 'actor', 6);
      final index = _front(slot);
      final actor = battle.onFieldAllyServants[index]!;
      final skill = actor.skillInfoList[n];
      if (skill.skill == null || skill.chargeTurn != 0 || !battle.canUseSvtSkillIgnoreCoolDown(index, n)) {
        throw StateError('$slot 号位技能 ${n + 1} 不可用');
      }
      await battle.activateSvtSkill(index, n);
    }
    if (!battle.recorder.records.skip(before).whereType<BattleSkillRecord>().any((s) => s.fromPlayer)) {
      throw StateError('引擎未确认技能生效');
    }
  }

  Future<void> turn(_Row turn, int wave) async {
    if (battle.waveCount != wave || battle.totalTurnCount != wave || battle.isBattleFinished) {
      throw StateError('实际波次或回合不符');
    }
    final attacks = <CombatAction>[];
    final selected = <int>{};
    for (final action in (turn['actions'] as List).cast<_Row>()) {
      if (action['choice'] != null) throw const FormatException('不支持额外技能选项');
      if (action['enemy'] != null) {
        final index = _number(action, 'enemy', battle.onFieldEnemies.length) - 1;
        if (battle.onFieldEnemies[index] == null || attacks.isNotEmpty) throw StateError('无法指定敌方目标');
        battle.enemyTargetIndex = index;
      }
      if (action['kind'] != 'np') {
        if (attacks.isNotEmpty) throw StateError('选择宝具后不能再使用技能');
        await _skill(action);
        continue;
      }
      final slot = _number(action, 'actor', 6);
      if (!selected.add(slot) || selected.length > 3) throw StateError('宝具重复或超过三个');
      final actor = battle.onFieldAllyServants[_front(slot)]!;
      if (actor.np < 10000 || !actor.canSelectNP(battle)) throw StateError('$slot 号位 NP 不足或宝具无法使用');
      attacks.add(CombatAction(actor, actor.getNPCard()!));
    }
    if (attacks.isEmpty) throw const FormatException('每波至少需要一个宝具');
    final gauges = [
      for (final action in attacks) {'slot': action.actor.startingPosition, 'np': action.actor.np / 100},
    ];
    final cursor = battle.recorder.records.length;
    await battle.playerTurn(attacks);
    final hits = <_Row>[];
    final executed = <int>{};
    for (final record in battle.recorder.records.skip(cursor).whereType<BattleAttackRecord>()) {
      if (record.card?.isTD != true || !record.attacker.isPlayer) continue;
      executed.add(record.attacker.startingPosition);
      for (final impact in record.targets) {
        hits.add({
          'actor_slot': record.attacker.startingPosition,
          'target': impact.targetBefore.lBattleName,
          'hp': impact.targetBefore.hp,
          'damage': impact.result.totalDamage,
          'remaining_hp': impact.target.hp < 0 ? 0 : impact.target.hp,
        });
      }
    }
    if (selected.difference(executed).isNotEmpty) throw StateError('宝具未全部执行');
    final cleared = battle.isBattleWin || battle.waveCount == wave + 1;
    steps.add({
      'turn': wave,
      'wave': wave,
      'np_before': gauges,
      'damage': hits,
      'cleared': cleared,
      'after': [
        for (final s in battle.nonnullPlayers)
          {'slot': s.startingPosition, 'name': s.lBattleName, 'hp': s.hp, 'np': s.np / 100},
      ],
    });
    if (!cleared || hits.isEmpty) throw StateError('第 $wave 波未能用宝具清场');
  }
}

Future<_Row> replay(_Row request, QuestPhase quest) async {
  final turns = (request['manual_turns'] as List).cast<_Row>();
  final party = (request['team'] as List).cast<_Row>();
  if (quest.id != request['quest_id'] ||
      quest.phase != request['phase'] ||
      turns.isEmpty ||
      turns.length > 3 ||
      turns.length != quest.stages.length ||
      quest.stages.any((s) => s.enemies.isEmpty) ||
      party.length != 6) {
    throw const FormatException('请核对关卡、阶段、六人编队和逐波指令');
  }
  final code = MysticCodeData()
    ..mysticCode = db.gameData.mysticCodes[request['mystic_code_id']]
    ..level = _number(request, 'mystic_code_lv', 10);
  if (!code.enabled) throw const FormatException('缺少御主礼装资料');
  final session = _Replay();
  final battle = session.battle;
  String? failure;
  try {
    await battle.init(quest, party.map(_member).toList(), code);
    for (final (index, turn) in turns.indexed) {
      await session.turn(turn, index + 1);
    }
    if (!battle.isBattleWin) throw StateError('没有确认通关');
    for (final event in battle.recorder.records.whereType<BattleInstantDeathRecord>()) {
      if (event.targets.any((t) => t.params.activateRate > 0 && t.params.activateRate < 1000)) {
        throw StateError('不能确认随机即死的稳定性');
      }
    }
  } catch (error) {
    failure = error.toString();
  }
  final errors = [
    for (final log in battle.battleLogger.logs)
      if (log.type == BattleLogType.error || log.log.startsWith('${S.current.not_implemented}:')) log.log,
  ];
  return {
    'passed': failure == null && errors.isEmpty,
    'failure': failure,
    'message': failure ?? errors.firstOrNull ?? '逐波验证通过',
    'battle_errors': errors,
    'remaining_enemies': [
      for (final s in [...battle.nonnullEnemies, ...battle.nonnullBackupEnemies])
        {'name': s.lBattleName, 'hp': s.hp},
    ],
    'steps': session.steps,
  };
}
