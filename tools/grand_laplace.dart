// Inserted as a part of the pinned protocol-4 simulator by build_grand_laplace.py.
// Parsing lives here. Chaldea still applies stats, CE skills, boards and AI.
part of 'simulator.dart';

Map<int, GrandGraph> grandGraphsFromJob() {
  final graphs = <int, GrandGraph>{};
  // Both EXTRA groups include the same ten class mappings in Atlas.
  final classes = <int, int>{};
  for (final raw in inputData['grand_graph_details'] as List? ?? const []) {
    final detail = GrandGraphDetail.fromJson(Map<String, dynamic>.from(raw));
    if (detail.grandGraphId <= 0 || detail.baseClassId <= 0 || detail.grandClassId <= 0 ||
        classes.putIfAbsent(detail.baseClassId, () => detail.grandClassId) != detail.grandClassId) {
      throw StateError('冠位职阶映射缺失或冲突');
    }
    final id = detail.grandGraphId;
    graphs.putIfAbsent(id, () => GrandGraph(id: id, details: [])).details.add(detail);
  }
  return graphs;
}

Map<int, ClassBoard> classBoardsFromJob() => {
  for (final raw in inputData['class_boards'] as List? ?? const [])
    raw['id'] as int: ClassBoard.fromJson(Map<String, dynamic>.from(raw)),
};

Map<int, NiceAiCollection> aiFromJob(String key) {
  final map = inputData[key] as Map? ?? const {};
  return {
    for (final item in map.entries)
      int.parse(item.key): NiceAiCollection.fromJson(Map<String, dynamic>.from(item.value)),
  };
}

void configureGrandPlayer(PlayerSvtData p, Map item, QuestPhase quest) {
  p.grandSvt = item['grand_svt'] as bool? ?? false;
  p.classBoardData = ClassBoardStatisticsData.fromJson(
    Map<String, dynamic>.from(item['class_board_data'] as Map? ?? const {}),
  );
  final stats = p.classBoardData;
  final id = p.svt!.classId;
  if (p.grandSvt && !db.gameData.grandGraphDetails.containsKey(id)) {
    throw StateError('缺少职阶 $id 的冠位映射');
  }
  if ((!p.grandSvt || quest.extraDetail?.isUseGrandBoard != 1) &&
      (item['ce2'] != null || item['ce3'] != null ||
       stats.grandBondEquipSkillChange || stats.grandClassBoardSquares.isNotEmpty)) {
    throw StateError('额外礼装和冠位刻痕需要冠位从者及对应的关卡规则');
  }
  void checkBoard(ClassBoard? board, List<int> selected) {
    if (selected.isEmpty) return;
    final allowed = board?.squares.map((s) => s.id).toSet() ?? <int>{};
    if (!allowed.containsAll(selected) || selected.toSet().length != selected.length) {
      throw StateError('职阶 $id 的刻痕数据缺失、重复或与职阶不符');
    }
  }
  checkBoard(ClassBoard.getClassBoard(id), stats.classBoardSquares);
  checkBoard(ClassBoard.getGrandClassBoard(id), stats.grandClassBoardSquares);
  SvtEquipData equipment(Map raw) {
    final ce = db.gameData.craftEssencesById[raw['ce_id']];
    if (ce == null) throw StateError('缺少冠位礼装 ${raw['ce_id']}');
    final level = raw['lv'] as int;
    if (level < 1 || level > ce.lvMax) throw StateError('冠位礼装等级无效');
    return SvtEquipData(ce: ce, lv: level, limitBreak: raw['is_mlb'] as bool);
  }
  if (item['ce2'] != null) {
    p.equip2 = equipment(item['ce2'] as Map);
    final ce = p.equip2.ce!;
    if (!ce.flags.contains(SvtFlag.svtEquipFriendShip) || ce.bondEquipOwner != p.svt!.id) {
      throw StateError('第二礼装须为当前从者的羁绊礼装');
    }
  } else if (stats.grandBondEquipSkillChange) {
    throw StateError('切换初始 NP 效果需要装备羁绊礼装');
  }
  if (item['ce3'] != null) {
    p.equip3 = equipment(item['ce3'] as Map);
    if (!p.equip3.ce!.canBeGrandSvtRewardEquip) {
      throw StateError('第三礼装须为符合冠位规则的奖励礼装');
    }
  }
}

// Capture actual entities immediately after initialization, before the first action.
Map<String, dynamic> grandEvidence(BattleData battle) {
  final players = [...battle.nonnullPlayers, ...battle.nonnullBackupPlayers]
    ..sort((a, b) => a.startingPosition.compareTo(b.startingPosition));
  for (final actor in players) {
    final p = actor.playerSvtData!;
    if (p.grandSvt != actor.isGrandSvt ||
        p.equip2.ce?.id != actor.equip2?.craftEssence.id ||
        p.equip3.ce?.id != actor.equip3?.craftEssence.id) {
      throw StateError('冠位或礼装在战斗初始化时未生效');
    }
  }
  for (final enemy in [...battle.nonnullEnemies, ...battle.nonnullBackupEnemies]) {
    if (enemy.niceEnemy?.enemyScript.isGrandSvt == 1 && !enemy.isGrandSvt) {
      throw StateError('敌方冠位职阶映射缺失');
    }
  }
  return {
    'is_use_grand_board': battle.isUseGrandBoard,
    'players': [for (final actor in players) {
      'slot': actor.startingPosition,
      'svt_id': actor.svtId,
      'is_friend': actor.playerSvtData!.supportType == SupportSvtType.friend,
      'grand_svt': actor.isGrandSvt,
      'base_class_id': actor.originalClassId,
      'battle_class_id': actor.baseClassId,
      'base_atk': actor.baseAtk,
      'atk': actor.atk,
      'hp': actor.hp,
      'np': actor.np / 100,
      'ce_id': actor.equip1?.craftEssence.id,
      'ce2_id': actor.equip2?.craftEssence.id,
      'ce3_id': actor.equip3?.craftEssence.id,
      'grand_bond_equip_skill_change': actor.playerSvtData!.classBoardData.grandBondEquipSkillChange,
      'class_board_data': actor.playerSvtData!.classBoardData.toJson(),
    }],
    'enemies': [for (final enemy in battle.nonnullEnemies) {
      'svt_id': enemy.svtId,
      'grand_svt': enemy.isGrandSvt,
      'base_class_id': enemy.originalClassId,
      'battle_class_id': enemy.baseClassId,
    }],
    'field_skills': [for (final row in battle.recorder.records.whereType<BattleSkillRecord>())
      if (row.prefix == 'FieldAI: ') row.skill.skill?.id],
    'svt_ai_skills': [for (final row in battle.recorder.records.whereType<BattleSkillRecord>())
      if (row.prefix == 'SvtAI: ') row.skill.skill?.id],
  };
}
