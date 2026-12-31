import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../session.dart';
import '../current_quest.dart';
import '../tasks.dart';
import '../widgets.dart';
import 'fields.dart';
import 'model.dart';
import 'panels.dart';
import 'sequence.dart';
import 'transfer.dart';
import 'plan.dart';

Future<void> training(BuildContext context, WorkshopModel m) async {
  var entries = rows((await m.tool('aiTraining'))['entries']);
  if (!context.mounted) return;
  var q = '';
  await panel<void>(context, '登记 AI 组队练度', (ctx, update, run) {
    Future<void> edit(int id) async {
      final row = entries.where((e) => e['svtId'] == id).firstOrNull;
      int? np = row?['np'];
      String levels = (row?['skills'] as List?)?.join(',') ?? '';
      final fields = await sheet<Json>(
        ctx,
        m.catalog!.member({'svtId': id}),
        (c, _) => stack([
          digits('宝具等级', np, (n) => np = n),
          line('三项技能等级，用逗号分隔', levels, (v) => levels = v),
          if (row?['scanned'] != null) reportView({'来自扫描': row!['scanned']}),
          Text('只修改本机登记信息，扫描数据仍会保留。', style: caption),
          footer(
            c,
            '保存',
            () =>
                Navigator.pop(c, <String, dynamic>{'np': np, 'skills': levels}),
            extra: row == null
                ? null
                : action('清除登记', () => Navigator.pop(c, <String, dynamic>{})),
          ),
        ]),
      );
      if (fields == null || !ctx.mounted) return;
      if (fields.isEmpty) {
        if (!await ask(ctx, '清除登记？', '将清除此从者的手动练度。', '清除')) return;
      } else {
        if (levels.trim().isEmpty) {
          fields.remove('skills');
        } else {
          fields['skills'] = numbers(levels);
        }
        if (np == null) fields.remove('np');
        if (fields.isEmpty) throw const FormatException('请填写练度');
      }
      await m.tool('setTraining', {'id': id, 'fields': fields});
      entries = rows((await m.tool('aiTraining'))['entries']);
    }

    final list = entries
        .where(
          (e) =>
              '${m.catalog!.member(e)} ${e['svtId']}'.toLowerCase().contains(q),
        )
        .toList();
    return stack([
      line('搜索已登记的从者', q, (v) => update(() => q = v.trim().toLowerCase())),
      action(
        '选择从者登记',
        () => run(() async {
          final s = await catalogPicker(ctx, m, EntryKind.servant);
          if (s != null && ctx.mounted) await edit(s['id']);
        }),
      ),
      SizedBox(
        height: 365,
        child: ListView.builder(
          itemCount: list.length,
          itemBuilder: (_, i) {
            final e = list[i];
            return ListTile(
              title: Text(m.catalog!.member(e)),
              leading: Portrait(m.workspace.api, e['svtId']),
              subtitle: Text(
                '宝具 ${e['np'] ?? '—'}   技能 ${e['skills']?.join(' / ') ?? '—'}',
              ),
              onTap: () => run(() => edit(e['svtId'])),
            );
          },
        ),
      ),
    ]);
  });
}

Widget sharedTeam(
  WorkshopModel m,
  Json item,
  VoidCallback open, {
  Json? fit,
  bool recommended = false,
  Json? substitution,
}) {
  final cat = m.catalog!;
  return group(
    '${recommended ? '推荐 · ' : ''}${item['name'] ?? '队伍 #${item['id']}'}',
    [
      flow([
        for (final (i, s) in (item['servants'] as List? ?? []).indexed)
          if (s != null)
            SizedBox(
              width: 105,
              child: stack([
                Portrait(m.workspace.api, s['svtId'], size: 52),
                Text(
                  '${i + 1} ${s['support'] == true ? '助战 ' : ''}${cat.member(s)}',
                  style: strong,
                ),
                if (s['equipId'] != null && s['equipId'] != 0)
                  Text(cat.equip(s['equipId']), style: caption),
                if (s['tdLv'] != null || s['skillLvs'] != null)
                  Text(
                    '宝 ${s['tdLv'] ?? '—'}  ${s['skillLvs']?.join('/') ?? ''}',
                    style: caption,
                  ),
              ]),
            ),
      ]),
      if (fit != null) reportView(fit),
      if (substitution != null)
        Text('建议第 ${substitution['slot'] + 1} 位改为 ${cat.member(substitution)}'),
      action('读取完整方案', open, icon: Icons.file_download_outlined),
    ],
    note:
        '${item['author'] ?? ''}   ·   ${item['turnCount'] ?? '—'} 回合   ·   赞 ${item['upvotes'] ?? 0}   ·   #${item['id']}${fit == null ? '' : '   ·   ${const {'usable': '全部持有', 'replace': '需替换', 'unknown': '持有未知'}[fit['status']] ?? '待核对'}'}',
    key: ValueKey(item['id']),
  );
}

Future<Json?> readShare(
  BuildContext context,
  WorkshopModel m,
  int id, {
  Json? substitute,
}) async {
  final r = await m.tool('importSource', {
    'source': 'https://link.chaldea.center/laplace/share?id=$id',
  });
  if (!context.mounted) return null;
  if (r['teamId'] != id) throw const FormatException('读取的队伍编号不一致');
  final doc = r['data'] as Json;
  if (substitute != null &&
      await ask(
        context,
        '使用替换建议？',
        '第 ${substitute['slot'] + 1} 位改为 ${m.catalog!.member(substitute)}。取消将保留原队伍。',
        '替换',
      )) {
    final i = substitute['slot'];
    setMember(
      doc,
      i,
      replaceServant(
        members(doc)[i],
        m.catalog!.byId[substitute['svtId']]!,
        m.catalog!,
      ),
    );
  }
  if (!context.mounted) return null;
  return reviewPlan(context, m, doc, title: '核对常用队伍 #$id');
}

Future<Json?> commonTeams(BuildContext context, WorkshopModel m) async {
  final grand = await m.tool('grand');
  if (!context.mounted) return null;
  final scan = canReadQuest(m.workspace);
  Json? detected;
  String tab = scan ? 'current' : 'grand',
      job = grand['classes'][0]['id'],
      sort = 'upvotes',
      region =
          m.preferences['eventRegion'] ??
          (m.workspace.device['layer'] == 'jp' ? 'JP' : 'CN'),
      scope = 'active',
      q = '';
  String? quest, event;
  List<Json> events = [], quests = [], items = [];
  Json? result;
  void reset() {
    items = [];
    result = null;
  }

  void resetEvent() {
    reset();
    event = null;
    quest = null;
    quests = [];
    events = [];
  }

  return panel<Json>(context, '常用队伍', (ctx, update, run) {
    final options = tab == 'grand'
        ? rows(grand['quests']).where((v) => v['classId'] == job)
        : tab == 'finale'
        ? rows(grand['finale'])
        : quests;
    Future<void> search([int offset = 0]) async {
      result = await m.tool(tab == 'current' ? 'currentQuestTeams' : 'teams', {
        if (tab == 'current') ...{
          'questId': detected!['questId'],
          'phase': detected!['phase'],
        } else
          'quest': quest,
        if (tab == 'event') ...{'eventId': event, 'region': region},
        'sort': sort,
        'offset': offset,
      });
      items = [if (offset > 0) ...items, ...rows(result!['teams'])];
    }

    return stack([
      flow([
        for (final entry in {
          if (scan) 'current': '当前关卡',
          'grand': '冠位认定战',
          'finale': '终章',
          'event': '活动 Free 本',
        }.entries)
          ChoiceChip(
            label: Text(entry.value),
            selected: tab == entry.key,
            onSelected: (_) => update(() {
              if (tab == entry.key) return;
              tab = entry.key;
              detected = null;
              quest = null;
              reset();
            }),
          ),
      ]),
      if (tab == 'current')
        CurrentQuest(
          m.workspace,
          onMatch: (row) => update(() {
            detected = row;
            quest = row?['questId']?.toString();
            reset();
          }),
        ),
      if (tab == 'grand')
        chooseField(
          '职阶',
          job,
          {
            for (final e in rows(grand['classes']))
              e['id'] as String: e['label'],
          },
          (v) => update(() {
            job = v;
            quest = null;
            reset();
          }),
        ),
      if (tab == 'event') ...[
        flow([
          for (final k in ['CN', 'JP'])
            ChoiceChip(
              label: Text(k == 'CN' ? '国服' : '日服'),
              selected: k == region,
              onSelected: (_) => update(() {
                m.preferences['eventRegion'] = region = k;
                resetEvent();
              }),
            ),
          FilterChip(
            label: const Text('仅进行中'),
            selected: scope == 'active',
            onSelected: (b) => update(() {
              scope = b ? 'active' : 'all';
              resetEvent();
            }),
          ),
          action(
            '联网获取活动',
            () => run(() async {
              resetEvent();
              events = rows(
                (await m.tool('events', {
                  'region': region,
                  'scope': scope,
                }))['events'],
              );
            }),
          ),
        ]),
        if (events.isNotEmpty) ...[
          line('按活动名筛选', q, (v) => update(() => q = v.trim().toLowerCase())),
          chooseField<String>(
            '活动名',
            event ?? '',
            {
              for (final e in events)
                if (e['name'].toString().toLowerCase().contains(q))
                  '${e['id']}': e['name'],
            },
            (v) => run(() async {
              reset();
              quests = [];
              event = v;
              quest = null;
              quests = rows(
                (await m.tool('eventQuests', {
                  'region': region,
                  'eventId': v,
                }))['quests'],
              );
            }),
          ),
        ],
      ],
      if (tab != 'current')
        chooseField<String>(
          '关卡',
          quest ?? '',
          {
            for (final e in options)
              '${e['id']}':
                  '${e['spot'] ?? e['level'] ?? ''} ${e['label'] ?? e['name']} ${e['difficulty'] ?? ''}',
          },
          (v) => update(() {
            quest = v;
            reset();
          }),
        ),
      chooseField(
        '排序',
        sort,
        const {'upvotes': '高赞优先', 'created': '最新发布'},
        (v) => update(() {
          sort = v;
          reset();
        }),
      ),
      action(
        '查询 Chaldea 分享',
        quest == null ? null : () => run(search),
        icon: Icons.search,
      ),
      if (result != null)
        Text('已加载 ${items.length} / ${result!['total']}', style: caption),
      for (final item in items)
        sharedTeam(
          m,
          item,
          () => run(() async {
            final doc = await readShare(ctx, m, item['id']);
            if (doc != null && ctx.mounted) Navigator.pop(ctx, doc);
          }),
        ),
      if (result?['nextOffset'] != null)
        action('加载更多', () => run(() => search(result!['nextOffset']))),
    ]);
  }, width: 840);
}

Future<Json?> aiTeams(BuildContext context, WorkshopModel m) async {
  final status = await m.tool('aiStatus');
  if (!context.mounted) return null;
  final model = status['model'];
  String query = '',
      thinking = m.preferences['thinking'] ?? model['thinking'] ?? 'disabled';
  final constraints = <String, dynamic>{
    'require': <int>[],
    'exclude': <int>[],
    'costLimit': m.limit,
  };
  final history = <Json>[];
  List<Json> quests = [], items = [];
  Json? page, reply;
  String? conversation;
  bool streaming = false, stopped = false, resume = false;
  String partial = '', error = '';
  final input = TextEditingController();
  try {
    return await panel<Json>(context, 'AI 组队助手', (ctx, update, run) {
      void refresh() {
        if (ctx.mounted) update(() {});
      }

      void accept(Json? doc) {
        if (doc != null && ctx.mounted) Navigator.pop(ctx, doc);
      }

      Future<void> search(String key, [int offset = 0, Json? previous]) async {
        page = await m.tool('aiTeams', {
          'questKey': key,
          'constraints': previous ?? constraints,
          'offset': offset,
        });
        items = [if (offset > 0) ...items, ...rows(page!['teams'])];
        reply = null;
      }

      Future<void> send(String text) async {
        if (streaming || text.trim().isEmpty) return;
        streaming = true;
        stopped = false;
        partial = '';
        error = '';
        input.clear();
        history.add({
          'event': 'user',
          'data': {'text': text},
        });
        refresh();
        try {
          final doc = m.document;
          await m.tool('chat', {
            'conversationId': conversation,
            'message': text,
            'costLimit': m.limit,
            'thinking': thinking,
            'resumePreview': resume,
            'stream': true,
            'plan': {
              'team': [
                for (final (i, s) in members(doc).indexed)
                  if (identified(s))
                    {
                      'slot': i + 1,
                      'svtId': s!['svtId'],
                      'support': isSupport(s),
                    }
                  else
                    null,
              ],
              'turns': turns(doc).length,
              'mysticCodeId': masterId(doc),
            },
            'bondTeam': {
              for (final k in [front, back]) k: doc['team']?[k] ?? [],
            },
          });
          while (ctx.mounted && !stopped) {
            final batch = await m.tool('chatPoll');
            for (final e in rows(batch['events'])) {
              final data = e['data'];
              switch (e['event']) {
                case 'finished':
                  return;
                case 'done':
                  partial = '';
                case 'conversation':
                  conversation = data['conversationId'];
                case 'delta':
                  partial += data['text'] ?? '';
                case 'error':
                  error = data['message'];
                  partial = '';
                case 'quests':
                  quests = rows(data['quests']);
                case 'teams':
                  page = data;
                  items = rows(data['teams']);
                  reply = null;
                case 'reply':
                  reply = data;
                  partial = '';
                  history.add(e);
                case 'plan':
                  resume = true;
                  history.add(e);
                default:
                  history.add(e);
              }
            }
            refresh();
            await Future<void>.delayed(const Duration(milliseconds: 180));
          }
        } catch (e) {
          error = message(e);
        } finally {
          streaming = false;
          refresh();
        }
      }

      return stack([
        flow([
          Pill(
            model['configured'] == true ? '${model['model']}' : '未配置模型',
            color: model['configured'] == true ? sea : amber,
          ),
          Text(
            '练度 ${status['training']['count']} 骑  ·  COST ${m.limit}',
            style: caption,
          ),
          action(
            '练度管理',
            streaming
                ? null
                : () => run(() async {
                    await training(ctx, m);
                    status.addAll(await m.tool('aiStatus'));
                    if (page != null) {
                      await search(page!['questKey'], 0, page!['constraints']);
                    }
                  }),
          ),
        ]),
        if (model['configured'] != true)
          Text(model['problem'] ?? '可用关卡搜索进行匹配。', style: caption),
        group('查找关卡与匹配队伍', [
          line('关卡名、幕间或活动', query, (v) => query = v),
          flow([
            digits(
              'COST 上限',
              constraints['costLimit'],
              (n) => constraints['costLimit'] = n,
            ),
            digits('最多回合', null, (n) => optional(constraints, 'maxTurns', n)),
          ]),
          for (final key in ['require', 'exclude'])
            flow([
              action(key == 'require' ? '必选从者' : '排除从者', () async {
                final s = await catalogPicker(ctx, m, EntryKind.servant);
                if (s != null &&
                    ctx.mounted &&
                    !constraints[key].contains(s['id'])) {
                  update(() => constraints[key].add(s['id']));
                }
              }),
              for (final id in constraints[key])
                InputChip(
                  label: Text(m.catalog!.byId[id]!['name']),
                  onDeleted: () => update(() => constraints[key].remove(id)),
                ),
            ]),
          action(
            '联网查询关卡',
            streaming
                ? null
                : () => run(() async {
                    quests = rows(
                      (await m.tool('aiQuests', {
                        'query': query.trim(),
                      }))['quests'],
                    );
                    if (quests.isEmpty) throw const FormatException('没有找到相关关卡');
                  }),
          ),
        ], open: model['configured'] != true),
        for (final e in history)
          Builder(
            builder: (_) {
              final data = e['data'] as Json;
              switch (e['event']) {
                case 'step':
                  return Text(data['text'], style: caption);
                case 'user':
                  return Text('我   ·   ${data['text']}', style: strong);
                case 'reply':
                  return SelectableText(
                    [data['text'], ?data['mxuGuide']].join('\n'),
                  );
                case 'choice':
                  return stack([
                    Text(data['question'], style: strong),
                    for (final (i, o) in rows(data['options']).indexed)
                      ListTile(
                        title: Text(
                          '${o['label']} ${data['recommended'] == i + 1 ? '· 推荐' : ''}',
                        ),
                        subtitle: Text(o['detail'] ?? ''),
                        enabled:
                            !streaming &&
                            !history
                                .skip(history.indexOf(e) + 1)
                                .any((x) => x['event'] == 'user'),
                        onTap: () => send('选择：${'ABCD'[i]}. ${o['label']}'),
                      ),
                  ]);
                case 'mxuTasks':
                  return group(data['title'] ?? 'MXU 任务建议', [
                    reportView(data['tasks']),
                    reportView(data['notes']),
                    SelectableText(data['guide'] ?? ''),
                    action('复制任务配置', () => copyText(ctx, data['text'])),
                  ], open: true);
                case 'plan':
                  return group('助手方案预览', [
                    reportView(data),
                    action(
                      '预览并应用到当前方案',
                      streaming
                          ? null
                          : () => run(() async {
                              final draft = patchPlan(m, data);
                              final result = await reviewPlan(
                                ctx,
                                m,
                                draft,
                                title: '核对当前方案的改动',
                                notes: data['warnings'],
                                merge: true,
                              );
                              if (ctx.mounted && result != null) {
                                m.applyDocument(result);
                                Navigator.pop(ctx);
                              }
                            }),
                    ),
                    action(
                      '另建独立方案',
                      streaming
                          ? null
                          : () => run(() async {
                              final compiled = await m.tool('aiCompile', {
                                'plan': data,
                              });
                              if (ctx.mounted) {
                                accept(
                                  await reviewPlan(
                                    ctx,
                                    m,
                                    compiled['data'],
                                    notes: compiled['warnings'],
                                  ),
                                );
                              }
                            }),
                    ),
                  ], open: true);
                default:
                  return group(e['event'] == 'sent' ? '已发送摘要' : '工具记录', [
                    reportView(data),
                  ]);
              }
            },
          ),
        if (error.isNotEmpty) Text(error, style: TextStyle(color: bad)),
        if (partial.isNotEmpty) Text(partial),
        if (quests.isNotEmpty)
          group('关卡候选 · ${quests.length}', [
            for (final e in quests)
              ListTile(
                title: Text(e['name']),
                subtitle: Text(e['detail'] ?? ''),
                onTap: streaming ? null : () => run(() => search(e['key'])),
              ),
          ], open: page == null),
        if (page != null) Text('队伍匹配 · ${items.length} 条符合条件', style: strong),
        for (final item in items)
          Builder(
            builder: (_) {
              final team = item['team'] as Json;
              final sub = rows(reply?['substitutions'])
                  .where((s) => s['teamId'] == team['id'])
                  .firstOrNull;
              return sharedTeam(
                m,
                team,
                () => run(() async {
                  accept(await readShare(ctx, m, team['id'], substitute: sub));
                }),
                fit: item['fit'],
                recommended: reply?['recommend']?.contains(team['id']) == true,
                substitution: sub,
              );
            },
          ),
        if (page?['nextOffset'] != null)
          action(
            '继续加载',
            streaming
                ? null
                : () => run(
                    () => search(
                      page!['questKey'],
                      page!['nextOffset'],
                      page!['constraints'],
                    ),
                  ),
          ),
        if (model['configured'] == true) ...[
          chooseField<String>('思考强度', thinking, const {
            'disabled': '关闭',
            'low': '低',
            'high': '高',
            'max': '最高',
          }, (v) => update(() => m.preferences['thinking'] = thinking = v)),
          Text(
            '发送后将由 MXU 配置的模型处理消息、队伍摘要和工具结果，可能产生费用。对话中登记的练度可写入本地。',
            style: caption,
          ),
          TextField(
            controller: input,
            minLines: 2,
            maxLines: 5,
            decoration: const InputDecoration(hintText: '描述关卡和配队要求…'),
          ),
          flow([
            if (streaming) ...[
              const SizedBox(width: 120, child: LinearProgressIndicator()),
              action(
                '停止',
                () => run(() async {
                  stopped = true;
                  await m.tool('chatCancel');
                }),
              ),
            ] else ...[
              FilledButton(
                onPressed: () => send(input.text),
                child: const Text('发送'),
              ),
              action(
                '新对话',
                () => update(() {
                  conversation = null;
                  history.clear();
                  resume = false;
                  page = null;
                  items = [];
                  quests = [];
                  error = '';
                }),
              ),
            ],
          ]),
        ],
      ]);
    }, width: 840);
  } finally {
    if (streaming) {
      stopped = true;
      await m.tool('chatCancel');
    }
    // Let the dialog finish its exit animation before releasing the text field.
    Future<void>.delayed(const Duration(milliseconds: 400), input.dispose);
  }
}
