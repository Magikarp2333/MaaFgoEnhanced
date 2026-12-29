import '../session.dart';
import 'choices.dart';
import 'model.dart';
import 'sequence.dart';

/// Compile a chat patch against an isolated copy. A failed step must never
/// leave a half-applied plan, changed swap indexes, or shifted answer queues.
Json patchPlan(WorkshopModel model, Json input) {
  final plan = copyJson(input), cat = model.catalog!;
  final temp = WorkshopModel(model.workspace)
    ..catalog = cat
    ..reset(model.document);
  if ((plan['unresolved'] as List? ?? []).isNotEmpty) {
    throw const FormatException('方案中仍有待确认的项目，请先与助手核对。');
  }
  temp.edit((d) {
    for (final patch in rows(
      plan['bond']?['patch'],
    ).where((p) => p['added'] == true)) {
      final i = patch['slot'] - 1;
      if (members(d)[i] != null) {
        throw FormatException('第 ${i + 1} 位已被占用，请重新补位。');
      }
      setMember(d, i, copyJson(patch['member']));
    }
    for (final row in rows(plan['team'])) {
      final i = row['slot'] - 1,
          old = members(d)[i],
          s = cat.byId[row['svtId']];
      if (s == null) throw FormatException('第 ${i + 1} 位的从者不在当前图鉴中');
      final same = cat.byId[old?['svtId']] == s;
      final member = same ? copyJson(old!) : replaceServant(old, s, cat);
      if (!same || isSupport(member) != row['support']) {
        member['supportType'] = row['support'] == true ? 'friend' : 'none';
      }
      for (final key in [
        'lv',
        'tdLv',
        'limitCount',
        'skillLvs',
        'appendLvs',
        'grandSvt',
      ]) {
        if (row[key] != null) member[key] = row[key];
      }
      if (row['equips'] != null) {
        final list = rows(row['equips']);
        setEquip(member, 1, null);
        if (list.isNotEmpty) {
          member['equip1'] = list.first;
          if (list.length > 1) {
            member['equip1']['candidates'] = list.skip(1).toList();
          }
        }
      } else if (row['equipId'] != null) {
        setEquip(member, 1, row['equipId']);
      }
      setMember(d, i, member);
    }
    for (final patch in rows(
      plan['bond']?['patch'],
    ).where((p) => p['added'] != true)) {
      final i = patch['slot'] - 1, member = members(d)[i];
      if (member == null || member['svtId'] != patch['svtId']) {
        throw FormatException('第 ${i + 1} 位已经改变，请重新规划羁绊。');
      }
      for (final e in (patch['equips'] as Json).entries) {
        if (e.key == 'equip1') setEquip(member, 1, null);
        optionalKey(member, e.key, e.value);
      }
    }
    if (plan['mysticCodeId'] != null) {
      final team = d['team'] ??= <String, dynamic>{};
      (team['mysticCode'] ??= <String, dynamic>{})['mysticCodeId'] =
          plan['mysticCodeId'];
    }
  });
  final changes = rows(plan['turns']).toList()
    ..sort((a, b) => a['turn'].compareTo(b['turn']));
  for (final change in changes) {
    final int n = change['turn'] - 1;
    if (n < 0 || n >= 100) throw const FormatException('回合编号须在 1–100 之间');
    temp.edit((d) {
      final list = d['actions'] ??= <dynamic>[];
      if (list.isNotEmpty && list.last['type'] != 'attack') {
        list.add(automaticAttack());
      }
      while (turns(d).length <= n) {
        resizeTactics(d, turns(d).length);
        list.add(automaticAttack());
      }
      final span = turns(d)[n];
      if (change['mode'] != 'append') {
        final extras = list[span.end]['maaExtraTurns'];
        list[span.end] = {...automaticAttack(), 'maaExtraTurns': ?extras};
        for (int i = span.end - 1; i >= span.start; i--) {
          deleteStep(d, i);
        }
      }
    });
    var attacking = false;
    for (final a in rows(change['actions'])) {
      final end = turns(temp.document)[n].end,
          actors = actorsAt(temp.document, end);
      int pos(int ref, {bool back = false}) {
        final candidates = [
          for (final (i, actor) in actors.indexed)
            if ((i >= 3) == back &&
                actor != null &&
                (change['mode'] == null
                    ? actor.id == ref
                    : actor.slot == ref - 1))
              i,
        ];
        if (candidates.length != 1) {
          throw FormatException('第 ${n + 1} 回合无法确定成员 $ref 的位置');
        }
        return candidates.single;
      }

      final kind = a['kind'];
      if (['np', 'card', 'auto'].contains(kind)) {
        attacking = true;
        temp.edit((d) {
          final attack = d['actions'][end] as Json,
              cards = rows(attack['attacks']);
          if (cards.length >= 3) throw FormatException('第 ${n + 1} 回合已有三张卡');
          final color = kind == 'auto'
              ? -1
              : kind == 'np'
              ? 0
              : colorIndex(a['color']);
          setCard(
            attack,
            cards.length,
            cardFor(
              cat,
              actors,
              a['actor'] == null ? -1 : pos(a['actor']),
              color,
              cards,
            ),
          );
        });
        continue;
      }
      if (attacking) throw const FormatException('请把技能和换人排在出卡之前');
      final owner = ['skill', 'retire'].contains(kind) ? pos(a['actor']) : null;
      if (!['swap', 'retire', 'master', 'skill'].contains(kind)) {
        throw FormatException('无法识别的步骤 $kind');
      }
      final Json step = {
        'type': kind == 'retire' ? 'retire' : 'skill',
        if (owner != null) ...{'svt': owner, 'actor': actors[owner]!.binding},
        if (kind != 'retire') 'skill': kind == 'swap' ? 2 : a['skill'] - 1,
        if (a['target'] != null || a['enemy'] != null)
          'options': <String, dynamic>{
            if (a['target'] != null) 'playerTarget': pos(a['target']),
            if (a['enemy'] != null) 'enemyTarget': a['enemy'] - 1,
          },
      };
      if (kind == 'swap' && !swaps(temp.document, step)) {
        throw const FormatException('当前御主服不能换人');
      }
      temp.edit(
        (d) => insertStep(
          d,
          end,
          step,
          replacement: kind == 'swap'
              ? [pos(a['out']), pos(a['in'], back: true) - 3]
              : null,
        ),
      );
      if (a['choice'] != null) {
        final choices = Choices(temp.document, cat), event = choices.at(end);
        if (event == null) throw const FormatException('请核对特殊技能的版本和选项');
        final option = rows(event.group['options'])
            .elementAtOrNull(a['choice'] - 1);
        if (option == null) throw const FormatException('技能选项超出范围');
        temp.edit((d) => choices.choose(d, event, option['value']));
      }
    }
  }
  return temp.document;
}
