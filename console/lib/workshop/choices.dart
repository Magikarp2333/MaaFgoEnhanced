import 'dart:convert';

import '../session.dart';
import 'model.dart';
import 'sequence.dart';

const answerFields = ['tdTypeChanges', 'skillActSelectSelections'];
typedef Choice = ({
  Json group,
  Json step,
  int index,
  int position,
  dynamic value,
});

/// Track answers by action identity during a single copy-on-write edit. Each
/// extra turn has a separate delegate, with the preceding roster replayed.
class Choices {
  final events = <Choice>[];
  final uncertain = <String>{};
  final queues = <String, List>{};
  final Json scope;
  late final String signature;
  Choices(this.scope, Catalog cat, {Json? root, int? end, int? extra}) {
    for (final key in answerFields) {
      final q = scope['delegate']?[key];
      if (q != null && q is! List) uncertain.add(key);
      queues[key] = q is List ? List.of(q) : [];
    }
    final doc = root == null
        ? scope
        : <String, dynamic>{...scope, 'team': root['team']};
    final roster = root == null
        ? actorsAt(doc, 0)
        : branchActors(root, end!, extra!, 0);
    final trace = <dynamic>[];
    for (final (i, a) in rows(doc['actions']).indexed) {
      final slot = a['svt'], index = a['skill'];
      if (a['type'] == 'skill' && slot != null) {
        final member = slot is int && slot >= 0 && slot < 3
            ? roster[slot]?.member
            : null;
        final s = cat.byId[member?['svtId']];
        trace.add([slot, index, member?['svtId'], member?['skillIds']]);
        if (!identified(member) || cat.special.isEmpty) {
          uncertain.addAll(answerFields);
          continue;
        }
        if (index is! int || index < 0 || index > 2) continue;
        final ids = {
          member!['svtId'],
          s?['id'],
          ...?s?['aliases'] as List?,
        }.map((v) => '$v').toSet();
        for (final group in cat.special) {
          if (!(group['skillNumbers'] as List).contains(index + 1) ||
              !(group['servantIds'] as List).any((v) => ids.contains('$v'))) {
            continue;
          }
          final key = group['field'] as String,
              versions = group['skillIds'] as List?;
          if (versions != null &&
              versions.isNotEmpty &&
              !versions.contains(cat.skill(member, index)?['id'])) {
            uncertain.add(key);
            break;
          }
          final position = events.where((e) => e.group['field'] == key).length;
          events.add((
            group: group,
            step: a,
            index: i,
            position: position,
            value:
                queues[key]!.elementAtOrNull(position) ?? group['defaultValue'],
          ));
          break;
        }
      } else if (swaps(doc, a) || a['type'] == 'retire') {
        if (swaps(doc, a) && swapAt(doc, i) == null) {
          uncertain.addAll(answerFields);
        }
        final next = root == null
            ? actorsAt(doc, i + 1)
            : branchActors(root, end!, extra!, i + 1);
        roster.setAll(0, next);
        trace.add(roster.map((e) => e?.id).toList());
      }
    }
    signature = jsonEncode(trace);
  }
  Choice? at(int index) => events.where((e) => e.index == index).firstOrNull;
  void choose(Json d, Choice event, Object value) {
    final field = event.group['field'];
    if (uncertain.contains(field)) {
      throw const FormatException('请先核对技能版本、执行者和换人配置');
    }
    final same = events.where((e) => e.group['field'] == field);
    (d['delegate'] ??= <String, dynamic>{})[field] = [
      for (final e in same) e.position == event.position ? value : e.value,
      ...queues[field]!.skip(same.length),
    ];
  }

  void reconcile(Choices old) {
    for (final key in answerFields) {
      final queue = old.queues[key]!;
      if (queue.isEmpty || jsonEncode(queues[key]) != jsonEncode(queue)) {
        continue;
      }
      final prior = old.events.where((e) => e.group['field'] == key).toList();
      final next = events.where((e) => e.group['field'] == key).toList();
      if (old.uncertain.contains(key) || uncertain.contains(key)) {
        if (signature != old.signature) {
          throw const FormatException('特殊技能无法可靠配对，请先核对技能版本和执行者');
        }
        continue;
      }
      final bound = {for (final e in prior) e.step: e};
      final added = next.any((e) => !bound.containsKey(e.step));
      if (added && queue.length < prior.length) {
        throw const FormatException('请先补齐特殊技能选项再新增步骤');
      }
      final values = <dynamic>[];
      for (final e in next) {
        final source = bound[e.step];
        if (source != null && source.group['id'] != e.group['id']) {
          throw const FormatException('特殊技能的执行者发生变化，请移除该步后重新添加');
        }
        if (!added && source != null && source.position >= queue.length) {
          continue;
        }
        if (values.length != e.position) {
          throw const FormatException('请先补齐特殊选项再移动步骤');
        }
        values.add(source?.value ?? e.group['defaultValue']);
      }
      values.addAll(queue.skip(prior.length));
      if (scope['delegate'] != null) scope['delegate'][key] = values;
    }
  }
}

Map<Json, Choices> captureChoices(Json root, Catalog cat) {
  final result = <Json, Choices>{};
  bool active(Json d) => answerFields.any((key) => d['delegate']?[key] != null);
  if (active(root)) result[root] = Choices(root, cat);
  for (final (end, a) in rows(root['actions']).indexed) {
    for (final (i, child) in rows(a['maaExtraTurns']).indexed) {
      if (active(child)) {
        result[child] = Choices(child, cat, root: root, end: end, extra: i);
      }
    }
  }
  return result;
}

void arrangeTurn(
  Json d,
  int index,
  int destination,
  Catalog cat, {
  bool duplicate = false,
}) {
  final spans = turns(d);
  if (spans.any((s) => !s.attack)) throw const FormatException('请先补全回合攻击');
  final selections = Choices(d, cat);
  final entries = rows(d['actions']);
  final blocks = [
    for (final span in spans) entries.sublist(span.start, span.end + 1),
  ];
  final pairs = d['delegate']?['replaceMemberIndexes'] as List? ?? [];
  final byStep = <Json, List>{};
  for (final (i, a) in entries.indexed) {
    if (!swaps(d, a)) continue;
    final pair = swapAt(d, i);
    if (pair == null) throw const FormatException('请补齐换人配置');
    byStep[a] = pair;
  }
  final original = blocks[index];
  final rules = d['delegate']?['maaTactics'];
  final perTurn = rules?['turns'] as List? ?? [];
  if (perTurn.length > spans.length) throw const FormatException('请先核对动态策略');
  if (duplicate) {
    final copies = original.map(copyJson).toList();
    for (final (i, copy) in copies.indexed) {
      if (byStep.containsKey(original[i])) {
        byStep[copy] = List.of(byStep[original[i]]!);
      }
    }
    blocks.insert(index + 1, copies);
    for (final key in answerFields) {
      final q = selections.queues[key]!,
          events = selections.events.where((e) => e.group['field'] == key);
      final chosen = events.where((e) => original.contains(e.step));
      if (q.isEmpty || chosen.isEmpty) continue;
      if (selections.uncertain.contains(key) || q.length < events.length) {
        throw const FormatException('复制前请补齐特殊技能选项');
      }
      final list = d['delegate'][key] as List;
      list.insertAll(chosen.last.position + 1, chosen.map((e) => e.value));
    }
    if (index < perTurn.length) {
      perTurn.insert(index + 1, copyJson(perTurn[index]));
    }
    final waves = rules?['waves'] as List? ?? [];
    if (waves.isNotEmpty) {
      int total = 0;
      final wave = waves.indexWhere((n) => (total += n as int) > index);
      if (wave < 0 || waves[wave] >= 100) {
        throw const FormatException('请核对波次分配');
      }
      waves[wave]++;
    }
  } else {
    blocks.insert(destination, blocks.removeAt(index));
    if (index < perTurn.length || destination < perTurn.length) {
      while (perTurn.length <= index || perTurn.length <= destination) {
        perTurn.add(<String, dynamic>{});
      }
      perTurn.insert(destination, perTurn.removeAt(index));
    }
  }
  d['actions'] = blocks.expand((e) => e).toList();
  if (byStep.isNotEmpty) {
    d['delegate']['replaceMemberIndexes'] = [
      for (final a in rows(d['actions']))
        if (byStep.containsKey(a)) byStep[a],
      ...pairs.skip(
        swapIndex({'actions': entries, 'team': d['team']}, entries.length),
      ),
    ];
  }
}
