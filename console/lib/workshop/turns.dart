import 'package:material_ui/material_ui.dart';

import '../session.dart';
import '../widgets.dart';
import 'fields.dart';
import 'model.dart';
import 'choices.dart';
import 'panels.dart';
import 'catalog.dart';
import 'sequence.dart';
import 'turn_controls.dart';

const enemies = {
  -1: '自动选择',
  5: '第一排左',
  4: '第一排中',
  3: '第一排右',
  2: '第二排左',
  1: '第二排中',
  0: '第二排右',
  8: '奥尔加玛丽本体',
  6: '奥尔加玛丽角 L',
  7: '奥尔加玛丽角 R',
};

Widget _enemyField(String label, int value, ValueChanged<int> change) {
  return Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Row(
        children: [
          Expanded(child: Text(label, style: strong)),
          TextButton(
            onPressed: () => change(-1),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                if (value == -1)
                  Icon(Icons.check_rounded, size: 15, color: sea),
                const Text('自动选择'),
              ],
            ),
          ),
        ],
      ),
      for (final row in [
        [5, 4, 3],
        [2, 1, 0],
      ]) ...[
        Row(
          children: [
            for (final n in row) ...[
              if (n != row.first) const SizedBox(width: 5),
              Expanded(
                child: Tile(
                  key: ValueKey('enemy-$n'),
                  tap: () => change(n),
                  border: true,
                  selected: value == n,
                  padding: 8,
                  child: Text(
                    enemies[n]!,
                    textAlign: TextAlign.center,
                    style: caption.copyWith(color: value == n ? sea : ink),
                  ),
                ),
              ),
            ],
          ],
        ),
        const SizedBox(height: 6),
      ],
      Align(
        alignment: Alignment.centerLeft,
        child: PopupMenuButton<int>(
          tooltip: '特殊目标',
          onSelected: change,
          itemBuilder: (_) => [
            for (final i in [8, 6, 7])
              PopupMenuItem(value: i, child: Text(enemies[i]!)),
          ],
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 6),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  value >= 6 ? (enemies[value] ?? '未知目标') : '特殊目标',
                  style: caption.copyWith(color: value >= 6 ? sea : muted),
                ),
                const Icon(Icons.arrow_drop_down, size: 18),
              ],
            ),
          ),
        ),
      ),
    ],
  );
}

bool _changedActor(Json? action, List<Actor?> actors) {
  final binding = action?['actor'], slot = action?['svt'];
  if (binding is! Json || slot is! int) return false;
  final current = slot < 0 ? null : actors.elementAtOrNull(slot);
  return current == null ||
      current.id != binding['svtId'] ||
      current.slot != binding['initialSlot'];
}

class TurnBoard extends StatefulWidget {
  const TurnBoard(this.model, this.apply, {super.key});
  final WorkshopModel model;
  final Apply apply;
  @override
  State<TurnBoard> createState() => _TurnBoardState();
}

class _TurnBoardState extends State<TurnBoard> {
  int current = 0;
  int extra = -1;
  Json get root => widget.model.document;
  int get end => turns(root)[current].end;
  Json get doc => extra < 0
      ? root
      : {
          ...root['actions'][end]['maaExtraTurns'][extra] as Json,
          'team': root['team'],
        };
  List<Actor?> lineupAt(int index) =>
      extra < 0 ? actorsAt(root, index) : branchActors(root, end, extra, index);
  void updateActions(void Function(Json) fn) {
    if (extra < 0) {
      widget.apply(fn);
      return;
    }
    widget.apply((d) {
      final child = d['actions'][end]['maaExtraTurns'][extra] as Json;
      final scoped = <String, dynamic>{...child, 'team': d['team']};
      fn(scoped);
      child['actions'] = scoped['actions'];
      if (scoped.containsKey('delegate')) {
        child['delegate'] = scoped['delegate'];
      }
    });
  }

  Catalog get cat => widget.model.catalog!;
  String who(List<Actor?> actors, int i) =>
      '${i + 1} · ${cat.member(actors[i]?.member)}';
  void addTurn() {
    widget.apply((d) {
      final list = d['actions'] ??= <dynamic>[];
      if (list.isNotEmpty && list.last['type'] != 'attack') {
        list.add(automaticAttack());
      }
      resizeTactics(d, turns(d).length);
      list.add(automaticAttack());
      extra = -1;
      current = turns(d).length - 1;
    });
  }

  Set<(int, int)> usedSkills(Span turn) {
    final result = <(int, int)>{};
    for (int i = turn.start; i < turn.end; i++) {
      final a = doc['actions'][i];
      if (a['type'] != 'skill' || a['skill'] is! int) continue;
      final pos = a['svt'];
      final slot = pos == null
          ? -1
          : pos is int && pos >= 0
          ? lineupAt(i).elementAtOrNull(pos)?.slot
          : null;
      if (slot != null) result.add((slot, a['skill'] as int));
    }
    return result;
  }

  void appendNp(Span turn, int owner) {
    final cards = rows(doc['actions'][turn.end]['attacks']);
    final index = cards.indexWhere((c) => c['isAuto'] == true);
    if (index < 0 && cards.length >= 3) {
      toast(context, '三张卡都已指定，请点要替换的卡位。');
      return;
    }
    try {
      final card = cardFor(cat, lineupAt(turn.end), owner, 0, cards);
      updateActions(
        (d) => setCard(
          d['actions'][turn.end],
          index < 0 ? cards.length : index,
          card,
        ),
      );
    } on FormatException catch (e) {
      toast(context, e.message);
    }
  }

  Future<void> skill(
    Span turn, {
    int? editing,
    int? quickOwner,
    int? quickNumber,
  }) async {
    final index = editing ?? turn.end;
    final actors = lineupAt(index);
    final old = editing == null ? null : doc['actions'][index] as Json;
    final owners = {
      for (int i = 0; i < 3; i++)
        if (actors[i]?.id != null) i: who(actors, i),
      if (masterId(doc) != null) -1: '御主',
    };
    if (owners.isEmpty) {
      toast(context, '请先在编队页选择从者或御主礼装');
      return;
    }
    final quick = quickOwner != null;
    int owner =
            quickOwner ??
            (old == null ? owners.keys.first : (old['svt'] ?? -1)),
        number = quickNumber ?? old?['skill'] ?? 0;
    int ally = old?['options']?['playerTarget'] ?? -1,
        enemy = old?['options']?['enemyTarget'] ?? -1;
    final existing = old != null && swaps(doc, old) ? swapAt(doc, index) : null;
    final front = {
      for (int i = 0; i < 3; i++)
        if (actors[i] != null) i: who(actors, i),
    };
    final bench = {
      for (int i = 3; i < 6; i++)
        if (actors[i] != null) i: who(actors, i),
    };
    int out = existing?[0] ?? -1,
        into = existing == null ? -1 : existing[1] % 3 + 3;
    bool retire = old?['type'] == 'retire';
    Json? info(int i) => owner < 0
        ? cat.skill(null, i, master: masterId(doc))
        : cat.skill(actors.elementAtOrNull(owner)?.member, i);
    bool isSwap() =>
        owner == -1 && number == 2 && swapCodes.contains(masterId(doc));
    bool targetsEnemy() =>
        (info(number)?['targets'] as List?)?.contains('enemy') == true;
    if (quick &&
        usedSkills(turn)
            .contains((owner < 0 ? -1 : actors[owner]!.slot, number))) {
      final again = await ask(
        context,
        '再次使用技能',
        '${owners[owner]} 的技能 ${number + 1} 已在本回合编排过。确认技能能再次使用后再添加。',
        '再次添加',
      );
      if (!mounted || !again) return;
    }
    final instant =
        quick &&
        !isSwap() &&
        info(number)?['target'] == 'none' &&
        !targetsEnemy();
    final title = !quick
        ? (old == null ? '添加动作' : '修改动作')
        : isSwap()
        ? '换人'
        : '${owners[owner]} · ${info(number)?['name'] ?? '技能 ${number + 1}'}';
    final ok =
        instant ||
        await sheet<bool>(context, title, (ctx, update) {
              final swap = isSwap();
              final needsTarget = info(number)?['target'] == 'ally';
              final ready =
                  owners.containsKey(owner) &&
                  (retire
                      ? owner >= 0 && bench.isNotEmpty
                      : swap
                      ? front.containsKey(out) && bench.containsKey(into)
                      : !needsTarget || front.containsKey(ally));
              return Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  if (!quick) ...[
                    chooseField(
                      '执行者',
                      owner,
                      owners,
                      (v) => update(() {
                        owner = v;
                        number = 0;
                        ally = -1;
                        enemy = -1;
                        retire = false;
                      }),
                    ),
                    gap,
                  ],
                  if (!retire) ...[
                    if (!quick) ...[
                      chooseField(
                        '技能',
                        number,
                        {
                          for (int i = 0; i < 3; i++)
                            i: '技能 ${i + 1}   ${info(i)?['name'] ?? ''}',
                        },
                        (v) => update(() {
                          number = v;
                          ally = -1;
                          enemy = -1;
                        }),
                      ),
                      gap,
                    ],
                    if (swap) ...[
                      if (front.isEmpty || bench.isEmpty)
                        Text('请先配置前排和候补从者。', style: caption)
                      else ...[
                        Text('换出前排', style: strong),
                        gap,
                        actorChoices(
                          widget.model,
                          actors,
                          front.keys,
                          out,
                          (v) => update(() => out = v),
                          'swap-out',
                        ),
                        gap,
                        Text('换入候补', style: strong),
                        gap,
                        actorChoices(
                          widget.model,
                          actors,
                          bench.keys,
                          into,
                          (v) => update(() => into = v),
                          'swap-in',
                        ),
                      ],
                    ] else ...[
                      if (!quick || targetsEnemy()) ...[
                        _enemyField(
                          '敌方目标',
                          enemy,
                          (v) => update(() => enemy = v),
                        ),
                        gap,
                      ],
                      if (!quick || info(number)?['target'] != 'none') ...[
                        Text(
                          needsTarget ? '选择我方目标' : '我方目标（可选）',
                          style: strong,
                        ),
                        gap,
                        actorChoices(widget.model, actors, front.keys, ally, (
                          v,
                        ) {
                          if (quick) {
                            ally = v;
                            Navigator.pop(ctx, true);
                          } else {
                            update(() => ally = v);
                          }
                        }, 'ally'),
                        if (!needsTarget && !quick)
                          TextButton(
                            onPressed: () => update(() => ally = -1),
                            child: const Text('不指定我方目标'),
                          ),
                        if (quick) Text('点击头像即可添加动作', style: caption),
                      ],
                    ],
                  ],
                  if (!quick && owner >= 0)
                    toggle('标记此处已退场', retire, (v) => update(() => retire = v)),
                  if (retire)
                    Text(
                      bench.isEmpty
                          ? '没有可递补的候补成员'
                          : '由 ${bench.values.first} 递补。此标记不主动触发退场。',
                      style: caption,
                    ),
                  if (!(quick && needsTarget && !swap))
                    Align(
                      alignment: Alignment.centerRight,
                      child: footer(
                        ctx,
                        quick && swap
                            ? '确认换人'
                            : old == null
                            ? '添加'
                            : '应用',
                        ready ? () => Navigator.pop(ctx, true) : null,
                      ),
                    ),
                ],
              );
            }) ==
            true;
    if (!ok || !mounted) return;
    final action = copyJson(old ?? {});
    action['type'] = retire ? 'retire' : 'skill';
    optional(action, 'svt', owner < 0 ? null : owner);
    optional(action, 'actor', owner < 0 ? null : actors[owner]!.binding);
    optional(action, 'skill', retire ? null : number);
    final swap = swaps(doc, action);
    if (retire) {
      action.remove('options');
    } else {
      final opts = action['options'] ??= <String, dynamic>{};
      optional(opts, 'playerTarget', ally < 0 || swap ? null : ally);
      optional(opts, 'enemyTarget', enemy < 0 || swap ? null : enemy);
      if (opts.isEmpty) action.remove('options');
    }
    updateActions((d) {
      if (old != null) {
        final original = d['actions'][index] as Json;
        deleteStep(d, index);
        if (old['svt'] == action['svt'] && old['skill'] == action['skill']) {
          original
            ..clear()
            ..addAll(action);
          insertStep(
            d,
            index,
            original,
            replacement: swap ? [out, into - 3] : null,
          );
          return;
        }
      }
      insertStep(d, index, action, replacement: swap ? [out, into - 3] : null);
    });
  }

  Future<void> pickCard(Span turn, int i) async {
    final actors = lineupAt(turn.end);
    final cards = rows(doc['actions'][turn.end]['attacks']);
    final used = [
      for (final (j, c) in cards.indexed)
        if (j != i) c,
    ];
    final old = cards.elementAtOrNull(i);
    final slots = [
      for (int s = 0; s < 3; s++)
        if (actors[s]?.id != null) s,
    ];
    int owner = slots.contains(old?['svt'])
        ? old!['svt']
        : slots.firstOrNull ?? -1;
    int forced = -1;
    final result = await sheet<Json>(context, '第 ${i + 1} 张指令卡', (ctx, update) {
      final deck = owner < 0
          ? []
          : (cat.byId[actors[owner]!.id]?['cards'] as List?) ?? [];
      Widget option(int pos, int color) {
        Json? card;
        String? reason;
        try {
          if (forced >= 0 && owner == pos && color > 0) {
            if (used.any((c) => c['svt'] == pos && c['card'] == forced)) {
              throw const FormatException('已选择该牌组位置');
            }
            card = {
              'svt': pos,
              'isTD': false,
              'cardType': color,
              'card': forced,
              'actor': actors[pos]!.binding,
            };
          } else {
            card = cardFor(cat, actors, pos, color, used);
          }
        } on FormatException catch (e) {
          reason = e.message;
        }
        final tint = cardInk[color]!;
        final selected =
            old != null && cardColor(old) == color && (old['svt'] ?? -1) == pos;
        return Expanded(
          child: Tooltip(
            message:
                reason ??
                '${pos < 0 ? '任意从者' : who(actors, pos)} · ${cardLabels[color]}',
            child: Tile(
              key: ValueKey('turn-pick-$pos-$color'),
              tap: card == null ? null : () => Navigator.pop(ctx, card),
              border: true,
              selected: selected,
              color: card == null
                  ? sky
                  : tint.withValues(alpha: selected ? .23 : .09),
              padding: 4,
              child: SizedBox(
                height: 37,
                child: Center(
                  child: Text(
                    cardLabels[color]!,
                    style: strong.copyWith(
                      color: card == null ? muted : tint,
                      decoration: card == null
                          ? TextDecoration.lineThrough
                          : null,
                    ),
                  ),
                ),
              ),
            ),
          ),
        );
      }

      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text('点击即选用。划线表示本回合没有剩余的这张卡。', style: caption),
          for (final pos in [...slots, -1]) ...[
            gap,
            Row(
              children: [
                if (pos < 0)
                  Icon(Icons.groups_outlined, color: muted, size: 30)
                else
                  Portrait(
                    widget.model.workspace.api,
                    actors[pos]!.id,
                    size: 30,
                  ),
                space,
                Expanded(
                  child: Text(
                    pos < 0 ? '任意从者' : actorLabel(cat, actors[pos]!, pos),
                    style: strong,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                if (forced >= 0 && pos == owner)
                  Text(
                    '改色 · 第 ${forced + 1} 张',
                    style: caption.copyWith(color: sea),
                  ),
              ],
            ),
            const SizedBox(height: 5),
            Row(
              children: [
                for (final color in [0, 2, 1, 3]) ...[
                  if (color != 0) const SizedBox(width: 6),
                  option(pos, color),
                ],
              ],
            ),
          ],
          gap,
          if (slots.isNotEmpty)
            ExpansionTile(
              tilePadding: EdgeInsets.zero,
              title: Text('技能改色 · 指定牌组位置', style: strong),
              onExpansionChanged: (open) {
                if (!open) update(() => forced = -1);
              },
              children: [
                chooseField<int>(
                  '出卡从者',
                  owner,
                  {for (final s in slots) s: who(actors, s)},
                  (v) => update(() {
                    owner = v;
                    forced = -1;
                  }),
                ),
                gap,
                if (deck.length == 5)
                  chooseField<int>('改色前的位置', forced, {
                    -1: '自动匹配颜色',
                    for (final (j, c) in deck.indexed)
                      j: '第 ${j + 1} 张 · ${cardLabels[colorIndex(c)]}',
                  }, (v) => update(() => forced = v))
                else
                  Text('本机没有该从者的完整牌组。', style: caption),
                gap,
                Text('指定位置后，点击上方对应从者改色后的颜色。', style: caption),
              ],
            ),
          flow([
            OutlinedButton(
              onPressed: () =>
                  Navigator.pop(ctx, <String, dynamic>{'isAuto': true}),
              child: const Text('自动补牌'),
            ),
            if (old != null)
              TextButton.icon(
                icon: const Icon(Icons.clear_rounded),
                label: const Text('移除这张卡，后续前移'),
                onPressed: () => Navigator.pop(ctx, <String, dynamic>{}),
              ),
          ]),
        ],
      );
    }, width: 510);
    if (result != null && mounted) {
      updateActions(
        (d) =>
            setCard(d['actions'][turn.end], i, result.isEmpty ? null : result),
      );
    }
  }

  Choices get choices => extra < 0
      ? Choices(root, cat)
      : Choices(doc, cat, root: root, end: end, extra: extra);

  Widget step(int index, Span turn) {
    final choice = choices.at(index);
    final action = doc['actions'][index] as Json;
    final actors = lineupAt(index);
    final pos = action['svt'], target = action['options']?['playerTarget'];
    final enemy = action['options']?['enemyTarget'];
    final member = pos is int && pos >= 0
        ? actors.elementAtOrNull(pos)?.member
        : null;
    final pair = swaps(doc, action) ? swapAt(doc, index) : null;
    final retirement = action['type'] == 'retire';
    final actor = pos is int
        ? '${pos + 1} 号位 · ${cat.member(member)}${isSupport(member) ? '（助战）' : ''}'
        : '御主';
    final label = retirement
        ? '退场'
        : pair != null
        ? '换人   ${pair[0] + 1} 号位 → ${cat.member(actors.elementAtOrNull(pair[1] % 3 + 3)?.member)}'
        : action['skill'] is int
        ? '技能 ${action['skill'] + 1}  ${cat.skill(member, action['skill'], master: pos == null ? masterId(doc) : null)?['name'] ?? ''}'
        : '保留动作';
    return Row(
      children: [
        Text('${index - turn.start + 1}', style: caption),
        space,
        if (pos == null)
          mysticImage(cat.byMaster[masterId(doc)], size: 34)
        else
          Portrait(widget.model.workspace.api, member?['svtId'], size: 34),
        space,
        Expanded(
          child: Tile(
            padding: 4,
            tap: retirement || action['type'] == 'skill'
                ? () => skill(turn, editing: index)
                : null,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (_changedActor(action, actors))
                  Text('站位已变化，请点此重新核对执行者', style: caption.copyWith(color: bad)),
                Text(
                  actor,
                  style: strong,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
                Text(
                  [
                    label,
                    if (target is int && target >= 0 && target < 3)
                      who(actors, target),
                    if (enemy is int && enemies.containsKey(enemy))
                      '敌方 · ${enemies[enemy]}',
                  ].join(' → '),
                  style: caption,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
                if (choice != null)
                  TextButton.icon(
                    icon: const Icon(Icons.tune, size: 16),
                    label: Text(
                      rows(choice.group['options'])
                              .where((o) => o['value'] == choice.value)
                              .firstOrNull?['label'] ??
                          '选择效果',
                    ),
                    onPressed: () async {
                      final value = await sheet<Object>(
                        context,
                        '特殊技能选项',
                        (ctx, _) => stack([
                          for (final o in rows(choice.group['options']))
                            ListTile(
                              title: Text(o['label']),
                              selected: o['value'] == choice.value,
                              onTap: () => Navigator.pop(ctx, o['value']),
                            ),
                          Text('其他未指定的同类技能会按默认效果补齐。', style: caption),
                        ]),
                      );
                      if (value != null && mounted) {
                        updateActions((d) => choices.choose(d, choice, value));
                      }
                    },
                  ),
              ],
            ),
          ),
        ),
        IconButton(
          tooltip: '移除第 ${index - turn.start + 1} 个动作',
          onPressed: () => updateActions((d) => deleteStep(d, index)),
          icon: const Icon(Icons.remove_circle_outline, size: 18),
        ),
        PopupMenuButton<String>(
          tooltip: '调整动作',
          onSelected: (op) {
            if (op == 'raw') {
              reportDialog(context, '动作原始字段', action);
              return;
            }
            if (op == 'copy') {
              final pair = swaps(doc, action)
                  ? swapAt(doc, index)?.cast<int>()
                  : null;
              updateActions((d) {
                insertStep(
                  d,
                  index + 1,
                  copyJson(action),
                  replacement: pair == null ? null : List<int>.of(pair),
                );
                if (choice != null) {
                  final field = choice.group['field'],
                      queue = d['delegate']?[field] as List?;
                  if (queue != null && choice.position < queue.length) {
                    queue.insert(choice.position, choice.value);
                  }
                }
              });
              return;
            }
            if (op == 'edit') {
              skill(turn, editing: index);
              return;
            }
            updateActions((d) {
              if (op == 'del') {
                deleteStep(d, index);
              } else {
                moveStep(d, index, op == 'up' ? index - 1 : index + 1);
              }
            });
          },
          itemBuilder: (_) => [
            if (retirement || action['type'] == 'skill')
              const PopupMenuItem(value: 'edit', child: Text('修改动作')),
            const PopupMenuItem(value: 'copy', child: Text('复制动作')),
            const PopupMenuItem(value: 'raw', child: Text('查看字段')),
            if (index > turn.start)
              const PopupMenuItem(value: 'up', child: Text('上移')),
            if (index < turn.end - 1)
              const PopupMenuItem(value: 'down', child: Text('下移')),
            PopupMenuItem(
              value: 'del',
              child: Text('删除动作', style: TextStyle(color: bad)),
            ),
          ],
        ),
      ],
    );
  }

  Widget attacks(Span turn) {
    final actors = lineupAt(turn.end);
    final attack = doc['actions'][turn.end] as Json;
    final cards = rows(attack['attacks']);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        flow([
          Text('出卡顺序', style: heading),
          if (cards.length >= 2)
            for (int i = 1; i < cards.length; i++)
              action(
                '交换 $i / ${i + 1}',
                () => updateActions((d) {
                  final a = d['actions'][turn.end]['attacks'] as List;
                  a.insert(i - 1, a.removeAt(i));
                }),
              ),
          if (widget.model.native)
            action(
              '卡面预览',
              () => previewCards(
                context,
                widget.model,
                actors,
                cards,
                choices,
                turn.end,
              ),
            ),
        ]),
        gap,
        Row(
          children: [
            for (int i = 0; i < 3; i++) ...[
              if (i != 0) const SizedBox(width: 6),
              Expanded(
                child: Builder(
                  builder: (_) {
                    final card = cards.elementAtOrNull(i);
                    final c = cardColor(card), v = card?['svt'];
                    final owner = v is int && v >= 0
                        ? actors.elementAtOrNull(v)?.member
                        : null;
                    final changed = _changedActor(card, actors);
                    final color = changed ? bad : cardInk[c] ?? muted;
                    return Tile(
                      key: ValueKey('turn-slot-$i'),
                      tap: () => pickCard(turn, i),
                      border: true,
                      padding: 8,
                      color: color.withValues(alpha: .06),
                      child: Column(
                        children: [
                          Text('0${i + 1}', style: caption),
                          const SizedBox(height: 8),
                          if (changed)
                            Icon(
                              Icons.warning_amber_rounded,
                              color: bad,
                              size: 38,
                            )
                          else if (owner != null)
                            Portrait(
                              widget.model.workspace.api,
                              owner['svtId'],
                              size: 38,
                            )
                          else
                            SizedBox(
                              height: 38,
                              child: Icon(
                                c == -1
                                    ? Icons.add_rounded
                                    : Icons.groups_outlined,
                                color: color,
                              ),
                            ),
                          const SizedBox(height: 8),
                          Text(
                            cardLabels[c] ?? '未知',
                            style: strong.copyWith(color: color),
                            textAlign: TextAlign.center,
                          ),
                          Text(
                            changed
                                ? '请重选'
                                : c == -1
                                ? '默认'
                                : v == null
                                ? '任意从者'
                                : '${v + 1} 号位',
                            style: caption,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ],
                      ),
                    );
                  },
                ),
              ),
            ],
          ],
        ),
        gap,
        _enemyField(
          '攻击目标',
          attack['options']?['enemyTarget'] ?? -1,
          (v) => updateActions((d) {
            final action = d['actions'][turn.end];
            final opts = action['options'] ??= <String, dynamic>{};
            optional(opts, 'enemyTarget', v == -1 ? null : v);
            if (opts.isEmpty) action.remove('options');
          }),
        ),
        gap,
        Text('留空时按补牌策略选卡，点击卡位可指定宝具或普通卡。', style: caption),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final list = turns(root);
    current = current.clamp(0, list.isEmpty ? 0 : list.length - 1);
    if (list.isEmpty) {
      return Panel(
        Column(
          children: [
            const Blank('尚未编排回合，当前使用通用自动战斗。', icon: Icons.layers_outlined),
            FilledButton.icon(
              onPressed: addTurn,
              icon: const Icon(Icons.add_rounded),
              label: const Text('添加第 1 回合'),
            ),
            gap,
          ],
        ),
      );
    }
    final main = list[current];
    final children = main.attack
        ? rows(root['actions'][main.end]['maaExtraTurns'])
        : <Json>[];
    if (extra >= children.length) extra = -1;
    final turn = extra < 0 ? main : turns(doc).single;
    final actors = lineupAt(turn.end);
    final skills = Panel(
      Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(child: Text('动作顺序', style: heading)),
              TextButton.icon(
                onPressed: () => skill(turn),
                icon: const Icon(Icons.add_rounded),
                label: const Text('添加动作'),
              ),
            ],
          ),
          if (turn.start == turn.end) Text('还没有技能，本回合直接出卡。', style: caption),
          for (int i = turn.start; i < turn.end; i++) ...[
            step(i, turn),
            const Divider(height: 15),
          ],
        ],
      ),
    );
    final cards = Panel(
      turn.attack
          ? attacks(turn)
          : TextButton(
              onPressed: () =>
                  widget.apply((d) => d['actions'].add(automaticAttack())),
              child: const Text('补充回合结束攻击'),
            ),
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Wrap(
          spacing: 8,
          runSpacing: 6,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            for (int i = 0; i < list.length; i++)
              ChoiceChip(
                showCheckmark: false,
                label: Text('第 ${i + 1} 回合'),
                selected: current == i && extra < 0,
                onSelected: (_) => setState(() {
                  current = i;
                  extra = -1;
                }),
              ),
            TextButton.icon(
              onPressed: addTurn,
              icon: const Icon(Icons.add_rounded),
              label: const Text('新增回合'),
            ),
            if (extra >= 0)
              PopupMenuButton<int>(
                tooltip: '复制或移动补刀',
                icon: const Icon(Icons.more_horiz),
                onSelected: (n) => widget.apply((d) {
                  final items = d['actions'][end]['maaExtraTurns'] as List;
                  if (n < 0) {
                    items.insert(extra + 1, copyJson(items[extra]));
                  } else {
                    items.insert(n, items.removeAt(extra));
                  }
                }),
                itemBuilder: (_) => [
                  const PopupMenuItem(value: -1, child: Text('复制补刀')),
                  if (extra > 0)
                    PopupMenuItem(value: extra - 1, child: const Text('补刀前移')),
                  if (extra + 1 < children.length)
                    PopupMenuItem(value: extra + 1, child: const Text('补刀后移')),
                ],
              ),
            if (extra < 0 && main.attack)
              PopupMenuButton<int>(
                tooltip: '复制或移动回合',
                icon: const Icon(Icons.more_horiz),
                onSelected: (n) {
                  widget.apply((d) {
                    arrangeTurn(d, current, n, cat, duplicate: n < 0);
                  });
                },
                itemBuilder: (_) => [
                  const PopupMenuItem(value: -1, child: Text('复制回合')),
                  if (current > 0)
                    PopupMenuItem(
                      value: current - 1,
                      child: const Text('回合前移'),
                    ),
                  if (current + 1 < turns(root).length)
                    PopupMenuItem(
                      value: current + 1,
                      child: const Text('回合后移'),
                    ),
                ],
              ),
            if (main.attack && root['delegate']?['maaTactics'] == null)
              TextButton.icon(
                onPressed: () => widget.apply((d) {
                  final list = d['actions'][end]['maaExtraTurns'] ??=
                      <dynamic>[];
                  list.add(<String, dynamic>{
                    'actions': [automaticAttack()],
                  });
                  extra = list.length - 1;
                }),
                icon: const Icon(Icons.add_rounded),
                label: const Text('额外回合'),
              ),
            IconButton(
              tooltip: extra < 0 ? '删除本回合' : '删除额外回合',
              onPressed: () async {
                if (await ask(
                      context,
                      '删除回合',
                      extra < 0 ? '将移除本回合的全部动作、出卡和关联的额外回合。' : '仅删除选中的额外回合。',
                      '删除',
                    ) &&
                    mounted) {
                  widget.apply((d) {
                    if (extra >= 0) {
                      final attack = d['actions'][end];
                      final list = attack['maaExtraTurns'] as List;
                      list.removeAt(extra);
                      if (list.isEmpty) attack.remove('maaExtraTurns');
                      extra = -1;
                      return;
                    }
                    if (turn.attack) {
                      resizeTactics(d, list.length, remove: current);
                    }
                    for (
                      int i = turn.attack ? turn.end : turn.end - 1;
                      i >= turn.start;
                      i--
                    ) {
                      deleteStep(d, i);
                    }
                  });
                }
              },
              icon: const Icon(Icons.delete_outline_rounded),
            ),
          ],
        ),
        if (children.isNotEmpty) ...[
          Wrap(
            spacing: 8,
            children: [
              for (int j = 0; j < children.length; j++)
                ChoiceChip(
                  label: Text('第 ${current + 1} 回合 · 补刀 ${j + 1}'),
                  selected: extra == j,
                  onSelected: (_) => setState(() => extra = j),
                ),
            ],
          ),
          Text('仅在主回合未清场时使用。后续主回合按跳过补刀时的队伍预览。', style: caption),
        ],
        gap,
        Panel(
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                '第 ${current + 1} 回合${extra < 0 ? '' : ' · 补刀 ${extra + 1}'} · 当前前排',
                style: heading,
              ),
              const SizedBox(height: 4),
              Text('点技能按顺序加入，点宝具填入第一个空卡位。已添加的技能会打勾。', style: caption),
              gap,
              TurnPad(
                widget.model,
                actors,
                masterId(doc),
                usedSkills(turn),
                (s, n) => skill(turn, quickOwner: s, quickNumber: n),
                turn.attack ? (s) => appendNp(turn, s) : null,
              ),
            ],
          ),
          padding: 14,
        ),
        gap,
        LayoutBuilder(
          builder: (context, b) => b.maxWidth < 735
              ? Column(children: [skills, gap, cards])
              : Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(child: skills),
                    const SizedBox(width: 16),
                    Expanded(child: cards),
                  ],
                ),
        ),
      ],
    );
  }
}
