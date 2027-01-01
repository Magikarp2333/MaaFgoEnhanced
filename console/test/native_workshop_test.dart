import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart' hide matches;
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:maafgo_enhanced/workshop/catalog.dart';
import 'package:maafgo_enhanced/workshop/choices.dart';
import 'package:maafgo_enhanced/workshop/model.dart';
import 'package:maafgo_enhanced/workshop/sequence.dart';
import 'package:maafgo_enhanced/workshop/transfer.dart';
import 'package:maafgo_enhanced/workshop/rules.dart';
import 'package:maafgo_enhanced/workshop/plan.dart';
import 'package:maafgo_enhanced/workshop/tools.dart';

import 'console_test.dart' show start, click;
import 'workshop_test.dart' show Documents, example;

class NativeFixture extends Documents implements WorkshopGateway {
  @override
  Future<Json> catalog(Json device) async => {
    ...await super.catalog(device),
    'special': [
      {
        'id': 'color',
        'field': 'tdTypeChanges',
        'skillNumbers': [1],
        'servantIds': ['100100'],
        'defaultValue': 1,
        'options': [
          {'value': 1, 'label': 'Arts'},
          {'value': 2, 'label': 'Buster'},
        ],
      },
    ],
    'equips': [
      {'name': '测试礼装', 'id': 9, 'image': true, 'recognizable': true},
    ],
    'mysticCodes': [
      {'id': 210, 'name': '测试御主服'},
    ],
    'scopes': {'兽科': '来自NFF的爱'},
  };

  final calls = <String>[];
  bool registeredGrand = false;
  bool executableGrand = false;
  @override
  Future<Json> call(String name, Json args) async {
    if (name == 'projects' && executableGrand) {
      final result = await super.call(name, args);
      result['battles'].first['grandStage'] = {'ap': 40, 'stormPods': 1};
      return result;
    }
    if (name == 'read_project' && executableGrand) {
      final project = await super.call(name, args);
      project['hash'] = 'version';
      project['data']['_maaFarm'] = {
        'count': 2,
        'grandStage': {'ap': 40, 'stormPods': 1},
      };
      return project;
    }
    if (name == 'farm_prepare') {
      log.add((name, args));
      return {
        'request': {
          'kind': 'battle',
          'name': '甲.json',
          'hash': 'version',
          'options': {'count': 2, 'automatic': true, 'stopOnBondMax': true},
        },
      };
    }
    if (name != 'farm_search') return super.call(name, args);
    log.add((name, args));
    return {
      'searchId': 'mock',
      'status': 'ready',
      'result': {
        'data': example(),
        'stats': registeredGrand ? {'passed': 2} : {'candidates': 3},
        if (args['questId'] == 94145437) ...{
          'previewOnly': !executableGrand,
          if (executableGrand) ...{'ap': 40, 'stormPods': 1},
          'grand': {
            'verified': registeredGrand,
            if (registeredGrand) ...{
              'svtId': 100100,
              'slot': 1,
              'grandGraphId': 10001,
              'bondMode': 'np50',
              'switchRequired': !executableGrand,
              'equip1': {'id': 9, 'lv': 100, 'limitBreak': true},
              'equip2': {'id': 10, 'lv': 80, 'limitBreak': true},
              if (executableGrand)
                'equip3': {'id': 11, 'lv': 80, 'limitBreak': true},
              'baseSquares': 51,
              'grandSquares': 8,
            },
          },
          if (registeredGrand) ...{
            'turns': [
              {
                'turn': 1,
                'actions': [
                  {'kind': 'skill', 'actor': 3, 'skill': 1, 'target': 1},
                  {'kind': 'swap', 'out': 3, 'in': 4},
                  {'kind': 'master', 'skill': 1, 'target': null},
                  {'kind': 'skill', 'actor': 4, 'skill': 2, 'target': 1},
                  {'kind': 'np', 'actor': 1},
                ],
              },
            ],
            'replay': [
              {
                'wave': 1,
                'damage': [
                  {'damage': 135000, 'hp': 126000},
                ],
              },
            ],
          },
        },
      },
    };
  }

  @override
  Future<Json> workshop(Json device, String method, Json args) async {
    calls.add(method);
    return switch (method) {
      'exportAndroidGrand' => {'payload': base64Encode(utf8.encode('{}'))},
      'box' when args['route'] == 'quest' => {
        'grandClass': 'saber',
        'previewOnly': !executableGrand,
        if (executableGrand) ...{
          'ap': 40,
          'stormPods': 1,
          'enemySource': 'JP',
          'enemyHash': 'sample',
        },
      },
      'box' => {
        'fields': {
          'servants': ['lv', 'skillLvs', 'appendLvs'],
        },
        'servants': [
          {
            'id': 100100,
            'name': '演练剑士',
            'values': {'lv': 90},
            'missing': [],
            'manual': [],
            'observed': {},
          },
        ],
        'dataImport': {
          'scopes': [
            {'key': 'basic', 'label': '基础信息'},
          ],
        },
        'warnings': [],
      },
      'grand' => {
        'classes': [
          {'id': 'saber', 'label': '剑'},
        ],
        'quests': [
          {'id': 'saber-1', 'label': '演练', 'classId': 'saber'},
        ],
      },
      'vision' => {
        'profiles': [],
        'revision': 'v1',
        'config': {
          'enabled': false,
          'endpoint': '',
          'provider': 'openai_compatible',
          'allow_remote': false,
          'use_env_key': false,
          'timeout_s': 12,
        },
      },
      'aiStatus' => {
        'model': {'configured': false, 'problem': '模型未配置'},
        'training': {'count': 0},
      },
      'inspect' => {'binding': 'none', 'policy': null},
      'audit' => {'templates': [], 'ready': true},
      'drafts' => {'drafts': []},
      'prefs' => {},
      _ => throw StateError(method),
    };
  }
}

void main() {
  late WorkshopModel m;
  late NativeFixture api;
  setUp(() async {
    api = NativeFixture();
    m = WorkshopModel(
      Workspace(api, true, {'instance': 'mumu0', 'layer': 'cn'}),
    );
    await m.loadCatalog();
    m.reset(example());
  });
  test('choice queues follow moves, duplicates and removal without dropping unused tail', () {
    final doc = copyJson(example());
    doc['delegate']['tdTypeChanges'] = [2, 1, 8];
    doc['actions'] = [
      for (int i = 0; i < 2; i++) ...[
        {'type': 'skill', 'svt': 0, 'skill': 0},
        automaticAttack(),
      ],
    ];
    doc['delegate']['maaTactics'] = {
      'turns': [
        {'mode': 'normal'},
        {},
      ],
      'waves': [1, 1],
    };
    m.reset(doc);
    m.edit((d) => arrangeTurn(d, 1, 0, m.catalog!));
    expect(m.document['delegate']['tdTypeChanges'], [1, 2, 8]);
    m.edit((d) => arrangeTurn(d, 1, 1, m.catalog!, duplicate: true));
    expect(m.document['delegate']['tdTypeChanges'], [1, 2, 2, 8]);
    expect(m.document['delegate']['maaTactics']['waves'], [1, 2]);
    m.edit((d) => deleteStep(d, 0));
    expect(m.document['delegate']['tdTypeChanges'], [2, 2, 8]);
    m.undo();
    expect(m.document['delegate']['tdTypeChanges'], [1, 2, 2, 8]);
  });
  test('filters match one NP variant and one shared ascension', () {
    final s = {
      'npFilter': {
        'variants': [
          {'type': '攻', 'card': 'Buster'},
          {'type': '辅', 'card': 'Arts'},
        ],
      },
      'hits': {
        '甲': ['灵基 1'],
        '乙': ['灵基 2'],
      },
    };
    expect(matches(s, {'type': '攻', 'card': 'Arts'}, false), isFalse);
    expect(
      matches(s, {
        'scopes': ['甲', '乙'],
      }, false),
      isFalse,
    );
    expect(
      matches(s, {
        'scopes': ['甲', '乙'],
        'any': true,
      }, false),
      isTrue,
    );
    expect(
      matches(
        {
          'filters': {
            'mlb': {
              'initialNp': 50,
              'tags': ['npStart'],
            },
          },
        },
        {
          'initialNp': 50,
          'effects': ['npStart'],
        },
        true,
      ),
      isTrue,
    );
  });
  test('screenshot corrections reject multiple supports or an orphan CE', () {
    final slots = List<Json>.generate(6, (_) => {});
    slots[1] = {'equipId': 9};
    expect(
      () => screenshotTeam(m.catalog!, slots, null),
      throwsFormatException,
    );
    slots[1]['support'] = true;
    slots[2] = {'servantId': 100100, 'support': true};
    expect(() => screenshotTeam(m.catalog!, slots, 210), throwsFormatException);
    slots[2]['support'] = false;
    final plan = screenshotTeam(m.catalog!, slots, 210);
    expect(ceOf(members(plan)[1]), 9);
    expect(masterId(plan), 210);
  });
  test(
    'incremental AI action preserves original and appends by initial slot',
    () {
      final result = patchPlan(m, {
        'team': [],
        'turns': [
          {
            'turn': 1,
            'mode': 'append',
            'actions': [
              {'kind': 'skill', 'skill': 1, 'actor': 1, 'choice': 2},
              {'kind': 'np', 'actor': 1},
            ],
          },
        ],
      });
      expect(result['actions'][1]['attacks'][0]['isTD'], true);
      expect(result['delegate']['tdTypeChanges'], [2]);
      expect(result['custom'], m.document['custom']);
      expect(m.document['actions'].length, 1);
      m.applyDocument(result);
      m.undo();
      expect(m.document, example());
      expect(
        () => patchPlan(m, {
          'turns': [
            {
              'turn': 2,
              'mode': 'replace',
              'actions': [
                {'kind': 'skill', 'skill': 1, 'actor': 6},
              ],
            },
          ],
        }),
        throwsFormatException,
      );
      expect(m.document, example());
    },
  );
  test('candidate list and equip drag retain identity', () {
    expect(rotationIds('[１００１００, 100100]', m.catalog!), [100100]);
    expect(
      () => rotationIds('100100,unknown', m.catalog!),
      throwsFormatException,
    );
    m.edit((d) => exchangeEquip(d, 0, 3));
    expect(ceOf(members(m.document)[3]), 9);
    expect(members(m.document)[0]?['other'], 42);
    expect(members(m.document)[3]?['supportType'], 'friend');
  });
  test('offline export restores unknown values and complete team', () {
    final raw = offlinePlan(m.document);
    expect(raw, startsWith('data=G'));
    expect(
      jsonDecode(
        utf8.decode(
          gzip.decode(base64Url.decode(base64Url.normalize(raw.substring(6)))),
        ),
      ),
      m.document,
    );
  });
  testWidgets('Export of a fixed Android party is an explicit library action', (
    t,
  ) async {
    api.executableGrand = true;
    await start(t, api);
    await click(t, '方案库');
    await t.tap(find.byTooltip('管理方案'));
    await t.pumpAndSettle();
    await click(t, '导出安卓冠位方案');
    expect(find.textContaining('账号核验标识'), findsOneWidget);
    expect(api.calls, isNot(contains('exportAndroidGrand')));
    await click(t, '选择保存位置');
    expect(api.calls.where((op) => op == 'exportAndroidGrand'), hasLength(1));
    expect(find.text('保存文件'), findsOneWidget);
    await click(t, '取消');
    expect(api.log.map((e) => e.$1), isNot(contains('start_job')));
  });

  for (final width in [360.0, 1230.0]) {
    testWidgets('native tools open in the same window at $width', (t) async {
      await start(t, api, width);
      if (width < 600) {
        await t.tap(find.byTooltip('打开菜单'));
        await t.pumpAndSettle();
      }
      await click(t, '方案库');
      await t.tap(find.byTooltip('在工坊编辑').first);
      await t.pumpAndSettle();
      for (final (title, label, contents) in [
        ('组队助手', 'BOX 管理', '账号快照'),
        ('组队助手', '常用队伍', '活动 Free 本'),
        ('组队助手', 'AI 组队助手', '练度管理'),
        ('羁绊规划', '羁绊户口速查表', '满足任一'),
        ('工坊工具', '工坊偏好', '保存偏好'),
        ('组队助手', '周常路线', '计算路线'),
        ('工坊工具', '作战总览', '演练'),
        ('工坊工具', 'AI 视觉兜底', '测试连接'),
        ('工坊工具', '本机资源额度', '检查并预览'),
        ('工坊工具', '识别模板检查', '识别模板检查'),
      ]) {
        await click(t, title);
        await click(t, label);
        expect(find.text(contents), findsWidgets, reason: label);
        expect(t.takeException(), isNull, reason: label);
        await t.tap(find.byType(CloseButton).last);
        await t.pumpAndSettle();
      }
      expect(api.calls, isNot(contains('confirmPolicy')));
      expect(api.log.map((e) => e.$1), isNot(contains('start_job')));
    });
  }

  testWidgets(
    'Dismissed farm constraints survive without restoring online permission or recognition',
    (t) async {
      await start(t, api);
      await click(t, '编队工坊');
      Future<void> showFarm() async {
        await click(t, '组队助手');
        await click(t, '自动配队');
      }

      String value(int i) =>
          t.widget<TextField>(find.byType(TextField).at(i)).controller!.text;
      await showFarm();
      await t.enterText(find.byType(TextField).first, '94145437');
      await t.enterText(find.byType(TextField).at(3), '4');
      await click(t, '仅用本地资料');
      await click(t, '关卡资料');
      expect(find.text('关卡限定职阶 · 剑阶'), findsOneWidget);
      await t.tap(find.byType(CloseButton).last);
      await t.pumpAndSettle();
      await showFarm();
      expect(value(0), '94145437');
      expect(value(3), '4');
      expect(find.text('关卡限定职阶 · 剑阶'), findsNothing);
      expect(find.textContaining('联网查询 Atlas'), findsNothing);
      await click(t, '取消');
      await showFarm();
      expect(value(0), isEmpty);
      expect(value(3), '1');
      expect(api.log.any((e) => e.$1 == 'farm_search'), isFalse);
    },
  );

  testWidgets('Grand quest auto-detection and manual class restrict farming', (
    t,
  ) async {
    await start(t, api);
    await click(t, '编队工坊');
    await click(t, '组队助手');
    await click(t, '自动配队');
    await t.enterText(find.byType(TextField).first, '94145437');
    await click(t, '关卡资料');
    expect(find.text('关卡限定职阶 · 剑阶'), findsOneWidget);
    expect(find.text('周常与轮换'), findsNothing);
    await click(t, '搜索队伍');
    expect(api.log.last.$2['options'], isNot(contains('grandClass')));
    expect(api.log.last.$2['options']['grandBondMode'], 'preset');
    expect(find.textContaining('仅按职阶试算'), findsOneWidget);
    expect(find.textContaining('按初始站位'), findsNothing);
    expect(find.textContaining('候选 3 组'), findsOneWidget);
    expect(find.text('另存并打开'), findsNothing);
    expect(find.text('冠位满绊轮换'), findsNothing);
    await click(t, '关闭');
    expect(api.log.map((e) => e.$1), isNot(contains('farm_prepare')));

    await click(t, '组队助手');
    await click(t, '自动配队');
    expect(find.text('周常与轮换'), findsOneWidget);
    await t.enterText(find.byType(TextField).first, '93000003');
    await click(t, '按关卡自动识别');
    await click(t, '剑阶');
    expect(find.text('周常与轮换'), findsNothing);
    await click(t, '搜索队伍');
    expect(api.log.last.$2['options']['grandClass'], 'saber');
    expect(api.log.last.$2['options'], isNot(contains('grandBondMode')));
    expect(find.text('另存并打开'), findsOneWidget);
    expect(find.text('冠位满绊轮换'), findsNothing);
    await click(t, '关闭');
  });

  testWidgets(
    'Grand replay presents the selected effect, CEs and damage without save',
    (t) async {
      api.registeredGrand = true;
      await start(t, api);
      await click(t, '编队工坊');
      await click(t, '组队助手');
      await click(t, '自动配队');
      await t.enterText(find.byType(TextField).first, '94145437');
      await click(t, '关卡资料');
      await click(t, '按本人预设');
      await click(t, '比较两种效果');
      await click(t, '搜索队伍');
      expect(api.log.last.$2['options']['grandBondMode'], 'auto');
      for (final text in [
        '通过 2 组',
        '本人冠位 · 1 号位　测试剑士',
        '羁绊礼装效果 · 初始 NP 50%（请在游戏内核对）',
        '职阶刻痕 51 格　冠位刻痕 8 格',
        '普通礼装　测试礼装 · Lv.100 · 满破',
        '羁绊礼装　礼装 #10 · Lv.80 · 满破',
        '报酬礼装　未装备',
        '第 1 回合（按初始站位）',
        '3 号位技能 1 给 1 号位 → 换人 3 ↔ 4 → 御主技能 1 → 4 号位技能 2 给 1 号位 → 1 号位宝具',
        '135000 / 126000',
        '不能另存作业',
      ]) {
        expect(find.textContaining(text), findsOneWidget, reason: text);
      }
      expect(find.textContaining('未验证伤害'), findsNothing);
      expect(find.text('另存并打开'), findsNothing);
      expect(find.text('冠位满绊轮换'), findsNothing);
      await click(t, '关闭');
      expect(api.log.map((e) => e.$1), isNot(contains('farm_prepare')));
    },
  );

  for (final rotate in [false, true]) {
    testWidgets(
      'Grand replay prepares ${rotate ? "rotation" : "fixed battle"} without starting',
      (t) async {
        api.registeredGrand = api.executableGrand = true;
        Json? request;
        t.view.devicePixelRatio = 1;
        t.view.physicalSize = const Size(1200, 850);
        addTearDown(t.view.reset);
        await t.pumpWidget(
          MaterialApp(
            home: Scaffold(
              body: Builder(
                builder: (ctx) => TextButton(
                  onPressed: () async {
                    request = await farmTeam(
                      ctx,
                      m,
                      step: {'runs': 2, 'questId': 94145437, 'phase': 1},
                    );
                  },
                  child: const Text('打开'),
                ),
              ),
            ),
          ),
        );
        await click(t, '打开');
        await click(t, '关卡资料');
        expect(find.text('按本人预设'), findsOneWidget);
        expect(find.text('周常与轮换'), findsNothing);
        expect(find.textContaining('已自动匹配日服'), findsOneWidget);
        await click(t, '搜索队伍');
        expect(api.log.last.$2['options']['grandBondMode'], 'preset');
        expect(find.text('冠位满绊轮换'), findsOneWidget);
        expect(find.text('另存并打开'), findsOneWidget);
        if (rotate) {
          await click(t, '冠位满绊轮换');
          expect(find.text('自动周常'), findsNothing);
          expect(find.textContaining('共需 80 AP 和 2 个风暴罐'), findsOneWidget);
          expect(
            t.widget<TextField>(find.byType(TextField).last).controller!.text,
            '0',
          );
          await click(t, '带入任务中心');
          expect(find.textContaining('上限不足'), findsOneWidget);
          expect(request, isNull);
          await t.enterText(find.byType(TextField).last, '2');
          await click(t, '带入任务中心');
          expect(request?['kind'], 'farm_rotate');
          final options = request!['options'];
          expect(options['count'], 2);
          expect(options['questId'], 94145437);
          expect(options['maxAP'], 80);
          expect(options['maxStormPods'], 2);
          expect(options['rotation'], 'reserve');
          expect(options, isNot(contains('jpEnemyHashes')));
          expect(options, isNot(contains('costLimit')));
          expect(options, isNot(contains('grandClass')));
          expect(options, isNot(contains('grandBondMode')));
          expect(api.log.map((e) => e.$1), isNot(contains('farm_prepare')));
        } else {
          await click(t, '另存并打开');
          expect(request?['kind'], 'battle');
          expect(request?['hash'], 'version');
          expect(request?['options']['stopOnBondMax'], true);
          expect(request?['options'], isNot(contains('maxStormPods')));
          expect(
            api.log.singleWhere((e) => e.$1 == 'farm_prepare').$2['searchId'],
            'mock',
          );
        }
        expect(api.log.map((e) => e.$1), isNot(contains('start_job')));
      },
    );
  }

  testWidgets(
    'Using a saved Grand project keeps its verified count and automatic formation',
    (t) async {
      api.executableGrand = true;
      await start(t, api);
      await click(t, '方案库');
      await t.tap(find.byTooltip('在工坊编辑'));
      await t.pumpAndSettle();
      await click(t, '检查方案');
      await click(t, '用于周回');
      await click(t, '预检任务');
      final request = api.log.singleWhere((e) => e.$1 == 'preview_job').$2;
      expect(request['options']['count'], 2);
      expect(request['options']['automatic'], true);
      expect(request['options']['stopOnBondMax'], true);
      expect(request['options'], isNot(contains('maxStormPods')));
      await click(t, '返回修改');
      expect(api.log.map((e) => e.$1), isNot(contains('start_job')));
    },
  );

  testWidgets('nested dynamic rule editor retains action data and conditions', (
    t,
  ) async {
    Json? value;
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: Builder(
            builder: (ctx) => TextButton(
              onPressed: () async {
                value = await ruleEditor(ctx, '编辑', 'turn', {
                  'blocks': [
                    {
                      'when': {
                        'ready': [
                          [1, 'number', true],
                        ],
                      },
                      'steps': [
                        {'skill': 1},
                      ],
                    },
                  ],
                });
              },
              child: const Text('开始'),
            ),
          ),
        ),
      ),
    );
    await click(t, '开始');
    await click(t, '添加出卡方案');
    await click(t, '添加必含卡');
    for (int i = 0; i < 3; i++) {
      final ok = find.text('确定').last;
      await t.ensureVisible(ok);
      await t.tap(ok);
      await t.pumpAndSettle();
    }
    expect(value?['cards'][0]['include'], [{}]);
    expect(value?['blocks'][0]['steps'][0]['skill'], 1);
  });
}
