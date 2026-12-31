import 'package:material_ui/material_ui.dart';

import '../session.dart';
import '../widgets.dart';
import 'fields.dart';
import 'model.dart';
import 'catalog.dart';
import 'panels.dart';

class PartyBoard extends StatelessWidget {
  const PartyBoard(this.model, this.apply, this.refresh, {super.key});
  final WorkshopModel model;
  final Apply apply;
  final VoidCallback refresh;
  Catalog get cat => model.catalog!;
  Json get doc => model.document;
  Gateway get api => model.workspace.api;

  Future<void> choose(BuildContext context, int slot) async {
    final item = await catalogPicker(context, model, EntryKind.servant);
    if (item == null || !context.mounted) return;
    final changed = changesServant(members(doc)[slot], item, cat);
    apply((d) {
      setMember(d, slot, replaceServant(members(d)[slot], item, cat));
      model.slot = slot;
    });
    if (changed && members(doc)[slot]?['svtId'] == item['id']) {
      toast(
        context,
        '已更换第 ${slot + 1} 位，原头像条件和冠位设置已清除。请核对等级、技能、宝具与冠位礼装。可撤销换人。',
      );
    }
  }

  Future<void> equip(
    BuildContext context,
    int slot, {
    bool support = false,
  }) async {
    if (members(doc)[slot] == null && !support) {
      await choose(context, slot);
      return;
    }
    final item = await catalogPicker(context, model, EntryKind.equip);
    if (item == null || !context.mounted) return;
    apply((d) {
      final m = members(d)[slot] ?? <String, dynamic>{'supportType': 'friend'};
      setEquip(m, 1, item['id']);
      setMember(d, slot, m);
      model.slot = slot;
    });
  }

  Iterable<Json> allActions(Json d) sync* {
    for (final a in rows(d['actions'])) {
      yield a;
      for (final extra in rows(a['maaExtraTurns'])) {
        yield* rows(extra['actions']);
      }
    }
  }

  Future<void> configureMaster(BuildContext context, Json? code) async {
    if (code == null) {
      await master(context);
      return;
    }
    final selection = await sheet<int>(
      context,
      '御主礼装',
      (ctx, _) => Column(
        children: [
          ListTile(
            leading: const Icon(Icons.checkroom_rounded),
            title: const Text('更换御主礼装'),
            onTap: () => Navigator.pop(ctx, -1),
          ),
          ListTile(
            leading: const Icon(Icons.close_rounded),
            title: const Text('取消礼装要求'),
            onTap: () => Navigator.pop(ctx, -2),
          ),
          const Divider(),
          Text('礼装等级', style: strong),
          gap,
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              for (int n = 1; n <= 10; n++)
                ChoiceChip(
                  label: Text('Lv. $n'),
                  selected: n == code['level'],
                  onSelected: (_) => Navigator.pop(ctx, n),
                ),
            ],
          ),
        ],
      ),
    );
    if (selection == null || !context.mounted) return;
    if (selection == -1) {
      await master(context);
      return;
    }
    if (selection == -2 &&
        allActions(doc).any((a) => a['type'] == 'skill' && a['svt'] == null)) {
      toast(context, '请先移除已安排的御主技能。');
      return;
    }
    apply((d) {
      if (selection == -2) {
        d['team'].remove('mysticCode');
      } else {
        d['team']['mysticCode']['level'] = selection;
      }
    });
  }

  Future<void> master(BuildContext context) async {
    final item = await catalogPicker(context, model, EntryKind.master);
    if (item == null || !context.mounted) return;
    final old = doc['team']?['mysticCode']?['mysticCodeId'];
    final switching = swapCodes.contains(old) != swapCodes.contains(item['id']);
    if (switching &&
        allActions(doc).any(
          (a) => a['type'] == 'skill' && a['svt'] == null && a['skill'] == 2,
        )) {
      toast(context, '原方案用到了御主技能 3，请先在回合中调整该技能，避免改变换人含义。');
      return;
    }
    apply((d) {
      final team = d['team'] ??= <String, dynamic>{};
      (team['mysticCode'] ??= <String, dynamic>{'level': 10})['mysticCodeId'] =
          item['id'];
    });
  }

  Widget equipDrop(int slot, int? id, Widget child) {
    return DragTarget<({int slot, int equip})>(
      onWillAcceptWithDetails: (d) => d.data.slot != slot,
      onAcceptWithDetails: (d) => apply((doc) {
        exchangeEquip(doc, d.data.slot, slot);
        model.slot = slot;
      }),
      builder: (_, active, _) {
        final tile = ColoredBox(
          color: active.isNotEmpty ? foam : Colors.transparent,
          child: child,
        );
        if (id == null) return tile;
        return Draggable<({int slot, int equip})>(
          data: (slot: slot, equip: id),
          feedback: Material(
            color: Colors.transparent,
            child: Portrait(api, id, size: 54, equip: true),
          ),
          child: tile,
        );
      },
    );
  }

  Widget card(BuildContext context, int i, Json? m) {
    final selected = model.slot == i;
    final ce = ceOf(m), support = isSupport(m);
    final servant = cat.byId[m?['svtId']];
    final stats = [
      if (servant != null) classOf(servant),
      if (m?['lv'] != null) 'Lv.${m!['lv']}',
      if (m?['tdLv'] != null) '宝具 ${m!['tdLv']}',
    ];
    final bg = selected ? foam : surface;
    return DragTarget<int>(
      onWillAcceptWithDetails: (d) => d.data != i,
      onAcceptWithDetails: (d) => apply((doc) {
        exchange(doc, d.data, i);
        model.slot = i;
      }),
      builder: (context, candidates, _) {
        final content = Tile(
          padding: 9,
          border: true,
          color: candidates.isNotEmpty ? foam : bg,
          selected: selected || candidates.isNotEmpty,
          tap: () {
            model.slot = i;
            refresh();
          },
          child: Column(
            children: [
              Row(
                children: [
                  Text(
                    '0${i + 1}',
                    style: strong.copyWith(
                      color: selected ? sea : muted,
                      fontSize: 13,
                    ),
                  ),
                  const Spacer(),
                  if (support)
                    Flexible(
                      child: FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Pill('助战', color: sea),
                      ),
                    )
                  else if (m?['grandSvt'] == true)
                    Flexible(
                      child: FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Pill('冠位', color: amber),
                      ),
                    ),
                  if (m != null)
                    const Icon(Icons.drag_indicator_rounded, size: 16),
                ],
              ),
              Expanded(
                child: Tooltip(
                  message: m == null ? '选择从者' : '更换从者',
                  child: InkWell(
                    borderRadius: small,
                    onTap: () => choose(context, i),
                    child: SizedBox(
                      width: double.infinity,
                      child: Column(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          if (m == null) ...[
                            Container(
                              width: 60,
                              height: 60,
                              decoration: BoxDecoration(
                                shape: BoxShape.circle,
                                color: sky,
                              ),
                              child: Icon(
                                Icons.add_rounded,
                                size: 28,
                                color: sea,
                              ),
                            ),
                            const SizedBox(height: 10),
                            Text('添加从者', style: strong),
                          ] else ...[
                            Portrait(api, m['svtId'], size: 68),
                            const SizedBox(height: 6),
                            Text(
                              cat.member(m),
                              style: strong,
                              textAlign: TextAlign.center,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                            Text(
                              stats.join('  '),
                              style: caption.copyWith(fontSize: 12),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ],
                        ],
                      ),
                    ),
                  ),
                ),
              ),
              const Divider(height: 12),
              if (m != null)
                equipDrop(
                  i,
                  ce,
                  InkWell(
                    onTap: () => equip(context, i),
                    child: SizedBox(
                      height: 38,
                      child: Row(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          if (ce != null)
                            Portrait(api, ce, size: 29, equip: true)
                          else
                            Icon(
                              Icons.add_photo_alternate_outlined,
                              size: 17,
                              color: sea,
                            ),
                          const SizedBox(width: 4),
                          Flexible(
                            child: Text(
                              ce == null ? '添加礼装' : cat.equip(ce),
                              style: caption.copyWith(fontSize: 12),
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                )
              else if (!members(doc).any(isSupport))
                InkWell(
                  onTap: () => equip(context, i, support: true),
                  child: SizedBox(
                    height: 38,
                    child: Center(child: Text('礼装助战', style: caption)),
                  ),
                )
              else
                SizedBox(
                  height: 38,
                  child: Center(child: Text('待配置', style: caption)),
                ),
            ],
          ),
        );
        if (m == null) return content;
        return Draggable<int>(
          data: i,
          feedback: Material(
            color: Colors.transparent,
            child: Portrait(api, m['svtId'], size: 72),
          ),
          childWhenDragging: Opacity(opacity: .42, child: content),
          child: content,
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final party = members(doc), index = model.slot, m = party[index];
    final cost = cat.cost(doc);
    final code = doc['team']?['mysticCode'],
        mc = cat.byMaster[code?['mysticCodeId']];
    final skills = (m?['skillLvs'] as List?)?.join(' / ');
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Panel(
          Column(
            children: [
              SizedBox(
                width: double.infinity,
                child: Wrap(
                  alignment: WrapAlignment.spaceBetween,
                  spacing: 12,
                  runSpacing: 8,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    Tile(
                      tap: () => configureMaster(context, code),
                      padding: 4,
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          mysticImage(mc, size: 40),
                          space,
                          Flexible(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  code?['level'] == null
                                      ? '御主礼装'
                                      : '御主礼装  Lv. ${code['level']}',
                                  style: caption,
                                ),
                                Text(
                                  mc?['name'] ?? '选择御主礼装',
                                  style: strong,
                                  overflow: TextOverflow.ellipsis,
                                ),
                              ],
                            ),
                          ),
                          const Icon(Icons.expand_more_rounded, size: 18),
                        ],
                      ),
                    ),
                    Tile(
                      tap: () async {
                        final text = await prompt(
                          context,
                          '队伍 COST 上限',
                          '${model.limit}',
                          note: '仅用于费用提醒和羁绊补位，范围为 1 到 300。',
                        );
                        if (text == null || !context.mounted) return;
                        final n = int.tryParse(text);
                        if (n == null || n < 1 || n > 300) {
                          toast(context, '请输入 1 到 300 之间的整数');
                          return;
                        }
                        model.limit = n;
                        refresh();
                        try {
                          await model.persistPreferences();
                        } catch (e) {
                          if (context.mounted) toast(context, '未能保存费用偏好');
                        }
                      },
                      padding: 8,
                      color: cost.value > model.limit
                          ? bad.withValues(alpha: .1)
                          : sky,
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Text(
                            'COST   ${cost.complete ? '' : '≥'}${cost.value} / ${model.limit}',
                            style: strong.copyWith(
                              color: cost.value > model.limit ? bad : sea,
                            ),
                          ),
                          space,
                          const Icon(Icons.tune_rounded, size: 16),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
              gap,
              LayoutBuilder(
                builder: (context, b) {
                  final count = b.maxWidth < 305
                      ? 2
                      : b.maxWidth < 746
                      ? 3
                      : 6;
                  final width = (b.maxWidth - (count - 1) * 8) / count;
                  Widget group(int first, String label) => SizedBox(
                    width: count == 6 ? width * 3 + 16 : b.maxWidth,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Container(
                              height: 14,
                              width: 3,
                              color: first == 0 ? sea : muted,
                            ),
                            const SizedBox(width: 6),
                            Text(label, style: strong),
                            space,
                            Text(
                              first == 0 ? '01 – 03' : '04 – 06',
                              style: caption,
                            ),
                          ],
                        ),
                        const SizedBox(height: 9),
                        Wrap(
                          spacing: 8,
                          runSpacing: 8,
                          children: [
                            for (int i = first; i < first + 3; i++)
                              SizedBox(
                                width: count == 2
                                    ? (b.maxWidth - 8) / 2
                                    : width - .1,
                                height: 221,
                                child: card(context, i, party[i]),
                              ),
                          ],
                        ),
                      ],
                    ),
                  );
                  return Wrap(
                    spacing: 8,
                    runSpacing: 18,
                    children: [group(0, '前排成员'), group(3, '候补成员')],
                  );
                },
              ),
            ],
          ),
          padding: 14,
        ),
        gap,
        Panel(
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      '${index + 1} 号位   ${cat.member(m)}',
                      style: heading,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  if (m != null)
                    IconButton(
                      tooltip: '清空此位',
                      icon: const Icon(Icons.delete_outline_rounded),
                      onPressed: () async {
                        if (await ask(
                          context,
                          '清空站位',
                          '移除这个位置的从者与礼装。已有回合会保留，保存前请重新检查。',
                          '清空',
                        )) {
                          apply((d) => setMember(d, index, null));
                        }
                      },
                    ),
                ],
              ),
              if (m != null)
                Text(
                  '主动技能  ${skills ?? '未指定'}    ·    ${cat.equip(ceOf(m))}',
                  style: caption,
                )
              else
                Text('点击卡片添加从者。拖动成员卡可交换整组从者与礼装。', style: caption),
              const SizedBox(height: 8),
              Wrap(
                spacing: 8,
                runSpacing: 4,
                children: [
                  if (m == null && !party.any(isSupport))
                    TextButton.icon(
                      icon: const Icon(Icons.auto_awesome_outlined),
                      label: const Text('星图助战'),
                      onPressed: () async {
                        final value = await prompt(
                          context,
                          '助战最低星图等级',
                          '',
                          note: '按星图筛选助战，不限定从者。',
                        );
                        if (value == null || !context.mounted) return;
                        final n = int.tryParse(value);
                        if (n == null || n < 0 || n > 9999) {
                          toast(context, '请输入 0 到 9999 之间的等级');
                          return;
                        }
                        apply(
                          (d) => setMember(d, index, {
                            'supportType': 'friend',
                            'starMapLevel': n,
                          }),
                        );
                      },
                    ),
                  if (m == null)
                    TextButton.icon(
                      onPressed: () => choose(context, index),
                      icon: const Icon(Icons.person_add_alt_outlined),
                      label: const Text('选择从者'),
                    )
                  else ...[
                    TextButton.icon(
                      onPressed: () =>
                          memberSettings(context, model, index, apply),
                      icon: const Icon(Icons.tune_rounded),
                      label: const Text('练度与礼装'),
                    ),
                    TextButton.icon(
                      onPressed: () => choose(context, index),
                      icon: const Icon(Icons.refresh_rounded),
                      label: const Text('更换从者'),
                    ),
                    TextButton.icon(
                      onPressed: () => equip(context, index),
                      icon: const Icon(Icons.photo_outlined),
                      label: const Text('更换礼装'),
                    ),
                    PopupMenuButton<int>(
                      tooltip: '交换站位',
                      onSelected: (v) => apply((d) {
                        exchange(d, index, v);
                        model.slot = v;
                      }),
                      itemBuilder: (_) => [
                        for (int j = 0; j < 6; j++)
                          if (j != index)
                            PopupMenuItem(
                              value: j,
                              child: Text(
                                '${j + 1} 号位   ${cat.member(party[j])}',
                              ),
                            ),
                      ],
                      child: Padding(
                        padding: EdgeInsets.all(10),
                        child: Text('交换站位', style: TextStyle(color: sea)),
                      ),
                    ),
                    if (identified(m) &&
                        (!members(doc).any(isSupport) || isSupport(m)))
                      TextButton(
                        onPressed: () => apply((d) {
                          final row = members(d)[index]!;
                          if (isSupport(row)) {
                            row['supportType'] = 'none';
                            for (final key in [
                              'maaFriendOnly',
                              'maaTags',
                              'maaSwapCE',
                              'supportClassFilter',
                              'starMapLevel',
                              'grandStarMapLevel',
                            ]) {
                              row.remove(key);
                            }
                          } else {
                            row['supportType'] = 'friend';
                            row.remove('maaEmptyEquip');
                            row.remove('maaVerifyGrand');
                            row.remove('maaCopyFace');
                          }
                        }),
                        child: Text(isSupport(m) ? '取消助战' : '设为助战'),
                      ),
                  ],
                ],
              ),
            ],
          ),
          padding: 16,
        ),
      ],
    );
  }
}

Future<void> memberSettings(
  BuildContext context,
  WorkshopModel model,
  int slot,
  Apply apply,
) async {
  final original = members(model.document)[slot]!;
  final m = copyJson(original), cat = model.catalog!;
  final training = cat.byId[m['svtId']]?['training'] as Json? ?? {};
  var version = 0;
  String? error;
  final ok = await sheet<bool>(context, '${slot + 1} 号位 · ${cat.member(m)}', (
    ctx,
    update,
  ) {
    Widget levels(String key, String title, int count) {
      final array = (m[key] as List?) ?? [];
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title, style: strong),
          const SizedBox(height: 12),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (int i = 0; i < count; i++)
                digits(
                  '${i + 1} 技能',
                  array.elementAtOrNull(i),
                  (n) {
                    final a = m[key] ??= List<dynamic>.filled(
                      count,
                      0,
                      growable: true,
                    );
                    while (a.length < count) {
                      a.add(0);
                    }
                    a[i] = n ?? 0;
                  },
                  width: 84,
                  length: 2,
                  key: ValueKey((version, key, i)),
                ),
            ],
          ),
        ],
      );
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (identified(m)) ...[
          Row(
            children: [
              Expanded(child: Text('以下数值是编队要求，不会更改游戏练度。', style: caption)),
              if (training.isNotEmpty && !isSupport(m))
                TextButton(
                  onPressed: () => update(() {
                    for (final e in training.entries) {
                      m[e.key == 'level' ? 'lv' : e.key] = e.value is List
                          ? List.of(e.value)
                          : e.value;
                    }
                    version++;
                  }),
                  child: const Text('填入 BOX 练度'),
                ),
            ],
          ),
          gap,
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final (key, label) in [
                ('lv', '等级'),
                ('tdLv', '宝具等级'),
                ('atkFou', '攻击芙芙'),
                ('hpFou', '生命芙芙'),
                ('transformVal', '变身值'),
              ])
                digits(
                  label,
                  m[key],
                  (n) => optional(m, key, n),
                  width: 105,
                  length: 4,
                  key: ValueKey((key, version)),
                ),
            ],
          ),
          gap,
          chooseField<String>(
            '成员类型',
            m['supportType'] ?? '',
            {
              '': '未指定',
              'none': '自有从者',
              'friend': '好友助战',
              'npc': 'NPC 助战',
              if (m['supportType'] == 'fixed') 'fixed': '固定助战',
            },
            (v) => update(() {
              optional(m, 'supportType', v == '' ? null : v);
              if (v != 'friend') {
                for (final k in [
                  'maaFriendOnly',
                  'maaTags',
                  'maaSwapCE',
                  'starMapLevel',
                  'grandStarMapLevel',
                ]) {
                  m.remove(k);
                }
              }
              if (!isSupport(m)) {
                m.remove('supportClassFilter');
              } else {
                for (final k in [
                  'maaCopyFace',
                  'maaVerifyGrand',
                  'maaEmptyEquip',
                ]) {
                  m.remove(k);
                }
              }
            }),
          ),
          if (isSupport(m)) ...[
            gap,
            chooseField<String>(
              '助战职阶筛选',
              m['supportClassFilter'] ?? 'def',
              const {'def': '所属职阶', 'all': '只在 ALL 栏查找'},
              (v) => update(
                () => optional(m, 'supportClassFilter', v == 'all' ? v : null),
              ),
            ),
          ],
          if (cat.byId[m['svtId']] != null)
            variants(m, cat.byId[m['svtId']]!, update, () {
              version++;
            }),
          levels('skillLvs', '主动技能', 3),
          gap,
          levels('appendLvs', '追加技能', 5),
        ],
        if (m['supportType'] == 'friend')
          toggle(
            '仅限好友',
            m['maaFriendOnly'] == true,
            (v) => update(() => m['maaFriendOnly'] = v),
          ),
        toggle(
          '冠位从者',
          m['grandSvt'] == true,
          (v) => update(() {
            m['grandSvt'] = v;
            if (v) {
              m.remove('maaEmptyEquip');
            } else {
              m.remove('maaVerifyGrand');
            }
          }),
        ),
        if (m['supportType'] == 'friend')
          group('助战标签与礼装匹配', [
            toggle(
              '允许候选礼装互换',
              m['maaSwapCE'] == true,
              (v) => update(() => optional(m, 'maaSwapCE', v ? true : null)),
            ),
            Text('选择本机助战标签模板，预检会检查文件能否使用。', style: caption),
            flow([
              for (final tag in m['maaTags'] ?? [])
                InputChip(
                  label: Text(tag),
                  onDeleted: () => update(() => m['maaTags'].remove(tag)),
                ),
              if ((m['maaTags'] as List? ?? []).length < 12)
                action('添加标签', () async {
                  try {
                    final choices = model.native
                        ? (await model.tool('supportTags'))['names'] as List
                        : [];
                    if (!ctx.mounted) return;
                    final selected = await sheet<String>(
                      ctx,
                      '选择助战标签',
                      (c, _) => stack([
                        for (final name in choices)
                          ListTile(
                            title: Text(name),
                            onTap: () => Navigator.pop(c, name),
                          ),
                        if (choices.isEmpty)
                          const Text('当前实例暂无标签模板，可填入将要使用的 PNG 文件名。'),
                        action('填写文件名', () async {
                          final tag = await prompt(
                            c,
                            '助战标签文件名',
                            '',
                            note: '例如 support.png，最多可设置 12 项。',
                          );
                          if (c.mounted && tag != null) Navigator.pop(c, tag);
                        }),
                      ]),
                    );
                    if (selected == null || !ctx.mounted) return;
                    if (selected.contains('/') ||
                        selected.contains('\\') ||
                        !selected.endsWith('.png') ||
                        selected.length > 200) {
                      throw const FormatException('请填写有效的本地 PNG 文件名');
                    }
                    update(() {
                      final tags = m['maaTags'] ??= <String>[];
                      if (!tags.contains(selected)) tags.add(selected);
                    });
                  } catch (e) {
                    if (ctx.mounted) {
                      await reportDialog(ctx, '标签不可用', e.toString());
                    }
                  }
                }),
            ]),
          ]),
        if (m['grandSvt'] == true && !isSupport(m))
          toggle(
            '核验自有冠位礼装',
            m['maaVerifyGrand'] == true,
            (v) => update(() => optional(m, 'maaVerifyGrand', v ? true : null)),
          ),
        if (identified(m))
          group('同名识别与指令卡强化', [
            if (!isSupport(m))
              line(
                '同名副本头像文件（需填写等级）',
                m['maaCopyFace'],
                (v) => optional(
                  m,
                  'maaCopyFace',
                  v.trim().isEmpty ? null : v.trim(),
                ),
              ),
            flow([
              for (final k in ['fixedAtk', 'fixedHp'])
                digits(
                  k == 'fixedAtk' ? '固定攻击' : '固定生命',
                  m[k],
                  (v) => optional(m, k, v),
                  length: 7,
                ),
            ]),
            for (final k in ['cardStrengthens', 'commandCodeIds']) ...[
              Text(
                k == 'cardStrengthens' ? '五张指令卡强化值' : '五张指令纹章 ID',
                style: strong,
              ),
              flow([
                for (int i = 0; i < 5; i++)
                  digits(
                    '第 ${i + 1} 张',
                    (m[k] as List?)?.elementAtOrNull(i),
                    (v) {
                      final list = m[k] ??= List<dynamic>.filled(
                        5,
                        k == 'cardStrengthens' ? 0 : null,
                      );
                      while (list.length < 5) {
                        list.add(k == 'cardStrengthens' ? 0 : null);
                      }
                      list[i] = v ?? (k == 'cardStrengthens' ? 0 : null);
                      if (list.every((n) => n == null || n == 0)) m.remove(k);
                    },
                    width: 88,
                    length: 9,
                  ),
              ]),
            ],
          ]),
        if (m['grandSvt'] == true)
          toggle(
            '启用冠位羁绊礼装效果',
            m['classBoardData']?['grandBondEquipSkillChange'] == true,
            (v) => update(() {
              (m['classBoardData'] ??=
                      <String, dynamic>{})['grandBondEquipSkillChange'] =
                  v;
            }),
          ),
        if (m['supportType'] == 'friend')
          Wrap(
            spacing: 10,
            runSpacing: 10,
            children: [
              digits(
                '星图最低等级',
                m['starMapLevel'],
                (n) => optional(m, 'starMapLevel', n),
                width: 134,
                length: 4,
              ),
              if (m['grandSvt'] == true)
                digits(
                  '冠位星图最低等级',
                  m['grandStarMapLevel'],
                  (n) => optional(m, 'grandStarMapLevel', n),
                  width: 156,
                  length: 4,
                ),
            ],
          ),
        if (!isSupport(m) &&
            m['grandSvt'] != true &&
            [1, 2, 3].every((n) => ceOf(m, n) == null))
          toggle(
            '要求空礼装槽',
            m['maaEmptyEquip'] == true,
            (b) => update(() => optional(m, 'maaEmptyEquip', b ? true : null)),
          ),
        for (int i = 1; i <= 3; i++)
          if (i == 1 || m['grandSvt'] == true || ceOf(m, i) != null) ...[
            const Divider(),
            Row(
              children: [
                Expanded(
                  child: Text(
                    '${['', '主礼装', '羁绊礼装', '报酬礼装'][i]}   ${cat.equip(ceOf(m, i))}',
                    style: strong,
                  ),
                ),
                TextButton(
                  onPressed: () async {
                    final e = await catalogPicker(ctx, model, EntryKind.equip);
                    if (e != null && ctx.mounted) {
                      update(() => setEquip(m, i, e['id']));
                    }
                  },
                  child: const Text('选择'),
                ),
                if (ceOf(m, i) != null)
                  IconButton(
                    tooltip: '移除礼装',
                    onPressed: () => update(() => setEquip(m, i, null)),
                    icon: const Icon(Icons.close_rounded),
                  ),
              ],
            ),
            if (ceOf(m, i) != null)
              Row(
                children: [
                  digits(
                    '礼装等级',
                    m['equip$i']?['lv'] ?? (i == 1 ? m['ceLv'] : null),
                    (n) {
                      final row = m['equip$i'] ??= <String, dynamic>{
                        'id': ceOf(m, i),
                      };
                      optional(row, 'lv', n);
                      if (i == 1) m.remove('ceLv');
                    },
                    key: ValueKey((i, ceOf(m, i))),
                  ),
                  space,
                  Expanded(
                    child: chooseField<int>(
                      '满破要求',
                      switch (m['equip$i']?['limitBreak'] ??
                          (i == 1 ? m['ceLimitBreak'] : null)) {
                        true => 1,
                        false => 0,
                        _ => -1,
                      },
                      const {-1: '不限', 0: '非满破', 1: '满破'},
                      (v) => update(() {
                        final row = m['equip$i'] ??= <String, dynamic>{
                          'id': ceOf(m, i),
                        };
                        optional(row, 'limitBreak', v < 0 ? null : v == 1);
                        if (i == 1) m.remove('ceLimitBreak');
                      }),
                    ),
                  ),
                ],
              ),
            if (isSupport(m) &&
                ceOf(m, i) != null &&
                (i == 1 || i == 3 && m['grandSvt'] == true))
              Wrap(
                spacing: 6,
                runSpacing: 4,
                children: [
                  for (final (index, candidate) in rows(
                    m['equip$i']?['candidates'],
                  ).indexed)
                    InputChip(
                      label: Text(
                        '${cat.equip(candidate['id'])}${candidate['limitBreak'] == true ? ' · 满破' : ''}',
                      ),
                      onPressed: () async {
                        final list = m['equip$i']['candidates'] as List;
                        await sheet<void>(
                          ctx,
                          '候选礼装 · ${cat.equip(candidate['id'])}',
                          (c, u) => stack([
                            digits(
                              '礼装等级',
                              candidate['lv'],
                              (v) => optional(candidate, 'lv', v),
                            ),
                            chooseField<int>(
                              '满破要求',
                              switch (candidate['limitBreak']) {
                                true => 1,
                                false => 0,
                                _ => -1,
                              },
                              const {-1: '不限', 0: '非满破', 1: '满破'},
                              (v) => u(
                                () => optional(
                                  candidate,
                                  'limitBreak',
                                  v < 0 ? null : v == 1,
                                ),
                              ),
                            ),
                            action('更换候选礼装', () async {
                              final ce = await catalogPicker(
                                c,
                                model,
                                EntryKind.equip,
                              );
                              if (ce == null || !c.mounted) return;
                              if (ce['id'] == ceOf(m, i) ||
                                  list.any((e) => e['id'] == ce['id'])) {
                                await reportDialog(c, '未更换', '这件礼装已在候选中');
                                return;
                              }
                              candidate['id'] = ce['id'];
                              if (c.mounted) Navigator.pop(c);
                            }),
                            flow([
                              for (final diff in [-1, 1])
                                if (index + diff >= 0 &&
                                    index + diff < list.length)
                                  action(diff < 0 ? '提高优先级' : '降低优先级', () {
                                    list.insert(
                                      index + diff,
                                      list.removeAt(index),
                                    );
                                    Navigator.pop(c);
                                  }),
                            ]),
                          ]),
                        );
                        if (ctx.mounted) update(() {});
                      },
                      onDeleted: () => update(
                        () => m['equip$i']['candidates'].removeAt(index),
                      ),
                    ),
                  ActionChip(
                    label: const Text('添加候选礼装'),
                    onPressed: () async {
                      final ce = await catalogPicker(
                        ctx,
                        model,
                        EntryKind.equip,
                      );
                      if (ce == null || !ctx.mounted) return;
                      update(() {
                        final equip = m['equip$i'] ??= <String, dynamic>{
                          'id': ceOf(m, i),
                        };
                        final list = equip['candidates'] ??= <dynamic>[];
                        if (ce['id'] != ceOf(m, i) &&
                            !list.any((e) => e['id'] == ce['id']) &&
                            list.length < 31) {
                          list.add(<String, dynamic>{'id': ce['id']});
                        }
                      });
                    },
                  ),
                ],
              ),
          ],
        if (error != null) Text(error!, style: TextStyle(color: bad)),
        Align(
          alignment: Alignment.centerRight,
          child: footer(ctx, '应用', () {
            if (m['maaCopyFace'] != null &&
                (m['lv'] == null ||
                    !RegExp(r'^f_[0-9]+d?\.png$').hasMatch(m['maaCopyFace']))) {
              update(() => error = '请填写等级与头像文件名，例如 f_1001000.png');
              return;
            }
            if (m['maaVerifyGrand'] == true &&
                [1, 2, 3].every((i) => ceOf(m, i) == null)) {
              update(() => error = '核验冠位礼装前请先指定至少一件礼装');
              return;
            }
            if ((m['lv'] != null && (m['lv'] < 1 || m['lv'] > 120)) ||
                (m['tdLv'] != null && (m['tdLv'] < 1 || m['tdLv'] > 5)) ||
                [
                  ...?m['skillLvs'] as List?,
                  ...?m['appendLvs'] as List?,
                ].any((v) => v is! int || v < 0 || v > 10)) {
              update(() => error = '请核对等级 1–120、宝具 1–5 和技能 0–10。');
              return;
            }
            Navigator.pop(ctx, true);
          }),
        ),
      ],
    );
  });
  if (ok == true && context.mounted) apply((d) => setMember(d, slot, m));
}
