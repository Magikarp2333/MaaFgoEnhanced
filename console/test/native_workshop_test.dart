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
  @override
  Future<Json> workshop(Json device, String method, Json args) async {
    calls.add(method);
    return switch (method) {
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
