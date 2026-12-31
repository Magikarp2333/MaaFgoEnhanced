import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/library.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:maafgo_enhanced/widgets.dart';

import 'native_workshop_test.dart' show NativeFixture;

class _Growth extends NativeFixture {
  final args = <Json>[];
  bool canApply = true;
  String? fail;
  int accounts = 1;
  @override
  Future<Json> call(String name, Json args) async {
    if (name == 'inventory') return {'items': [], 'total': 0};
    return super.call(name, args);
  }

  @override
  Future<Json> workshop(Json device, String method, Json params) async {
    if (method != 'growth') return super.workshop(device, method, params);
    args.add(params);
    if (params['action'] == fail) throw const FormatException('库存已变化，请重新读取');
    if (params['action'] == 'preview') {
      return {
        'previewId': 'temp',
        'canApply': canApply,
        'users': [
          for (int i = 0; i <= accounts; i++)
            {
              'index': i,
              'region': i == 0 ? 'JP' : 'CN',
              'label': '账号 $i',
              'canApply': true,
              'servants': 2,
              'equips': 1,
              'items': 2,
              'plans': 1,
              'warnings': ['请核对练度'],
            },
        ],
      };
    }
    final Json current = {
      'ascension': 1,
      'skills': [1, 2, 3],
      'appendSkills': [0, 0, 0, 0, 0],
      'fouHp': 0,
      'dress1': 0,
      'grail': 0,
    };
    return {
      'revision': 'v${args.length}',
      'profile':
          params['profile'] ??
          (params['action'] == 'import' ? 'imported' : 'box'),
      'profiles': [
        {'id': 'box', 'name': '本机 BOX'},
        {'id': 'imported', 'name': '导入的国服账号'},
      ],
      'plan': params['plan'] ?? 'a',
      'plans': [
        {'id': 'a', 'name': '方案 A'},
        {'id': 'b', 'name': '方案 B'},
      ],
      'servants': [
        for (int i = 0; i < 2; i++)
          {
            'id': 100100 + i,
            'baseId': 100100,
            'no': 2,
            'name': i == 0 ? '演练剑士' : '候补武者',
            'lv': 23,
            'tdLv': 1,
            'owned': i == 0,
            'planned': i == 0,
            'rarity': 5,
            'current': current,
            'target': {...current, 'ascension': 2},
            'extras': [
              {'key': 'fouHp', 'label': '生命芙芙', 'min': 0, 'max': 2000},
              {'key': 'dress1', 'label': '训练灵衣', 'min': 0, 'max': 1},
              {'key': 'grail', 'label': '圣杯', 'min': 0, 'max': 11},
            ],
          },
      ],
      'items': [
        {
          'id': 3,
          'name': '英雄之证',
          'need': 20,
          'have': 8,
          'missing': 12,
          'sources': [
            {'name': '演练剑士', 'need': 20},
          ],
        },
        {
          'id': 1,
          'name': 'QP',
          'need': 21000000,
          'have': 51000000,
          'missing': 0,
        },
      ],
      'routes': [
        {
          'name': '演练场',
          'questId': 1234,
          'itemId': 3,
          'itemName': '英雄之证',
          'runs': 32,
          'ap': 11,
        },
        {
          'name': '第一章 · 第二节 · 演练场综合训练演练场综合训练演练场',
          'questId': 2345,
          'itemName': '英雄之证、虚影之尘、龙之牙',
          'runs': 100,
          'ap': 15,
        },
      ],
      'equips': [
        {'id': 9, 'name': '导入概念礼装', 'lv': 90, 'limitBreak': true},
      ],
      'mysticCodes': [
        {'id': 210, 'name': '导入御主礼装', 'lv': 10},
      ],
    };
  }
}

Future<_Growth> _start(WidgetTester t, {double width = 1080}) async {
  t.view.devicePixelRatio = 1;
  t.view.physicalSize = Size(width, 780);
  addTearDown(t.view.reset);
  final api = _Growth();
  final w = Workspace(api, true, {'instance': 'demo', 'layer': 'cn'});
  final messenger = t.binding.defaultBinaryMessenger;
  messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
    if (call.method == 'Clipboard.getData') return {'text': '{"users":[]}'};
    return null;
  });
  addTearDown(
    () => messenger.setMockMethodCallHandler(SystemChannels.platform, null),
  );
  await t.pumpWidget(
    MaterialApp(
      theme: consoleTheme(),
      home: Scaffold(body: BoxBrowser(w, () {})),
    ),
  );
  await t.pumpAndSettle();
  return api;
}

Future<void> _tap(WidgetTester t, Object target) async {
  final f = (target is String ? find.text(target) : target as Finder).last;
  await t.ensureVisible(f);
  await t.pumpAndSettle();
  await t.tap(f);
  await t.pumpAndSettle();
}

void main() {
  testWidgets(
    'Chaldea import previews CN, writes an independent profile by default and opens it',
    (t) async {
      final api = await _start(t, width: 360);
      expect(find.text('扫描 BOX'), findsOneWidget);
      await _tap(t, '导入 Chaldea BOX');
      expect(find.text('选择 ZIP'), findsOneWidget);
      expect(find.text('选择 JSON'), findsOneWidget);
      await _tap(t, '粘贴 JSON');
      expect(api.args.single, {
        'action': 'preview',
        'bytes': base64Encode(utf8.encode('{"users":[]}')),
      });
      expect(find.text('将导入 账号 1 的规划数据'), findsOneWidget);
      expect(
        t.widget<CheckboxListTile>(find.byType(CheckboxListTile).last).value,
        isFalse,
      );
      await _tap(t, '确认导入并查看规划');
      expect(api.args.last, {
        'action': 'import',
        'previewId': 'temp',
        'applyBox': false,
        'user': 1,
      });
      expect(find.text('导入的国服账号'), findsOneWidget);
      await _tap(t, '已持有礼装 · 2');
      expect(find.text('导入概念礼装'), findsOneWidget);
      expect(find.text('导入御主礼装'), findsOneWidget);
      expect(t.takeException(), isNull);
    },
  );

  testWidgets(
    'BOX manager keeps old import and requires explicit confirmation to apply selected account',
    (t) async {
      final api = await _start(t);
      api.accounts = 2;
      await _tap(t, 'BOX 管理');
      expect(find.text('导入数据'), findsOneWidget);
      await _tap(t, '导入 Chaldea BOX');
      await _tap(t, '粘贴 JSON');
      expect(find.text('确认导入并查看规划'), findsNothing);
      await _tap(t, '国服账号');
      expect(find.textContaining('账号 0'), findsNothing);
      await _tap(t, '账号 2 · 2 名从者 · 1 种礼装');
      await _tap(t, '同时更新自动配队 BOX');
      await _tap(t, '确认导入并查看规划');
      expect(api.args.length, 1);
      await _tap(t, '备份并更新');
      expect(api.args.last, {
        'action': 'import',
        'previewId': 'temp',
        'applyBox': true,
        'user': 2,
      });
      expect(t.takeException(), isNull);
    },
  );
  testWidgets('bound account only offers a planning copy', (t) async {
    final api = await _start(t);
    api.canApply = false;
    await _tap(t, '导入 Chaldea BOX');
    await _tap(t, '粘贴 JSON');
    expect(find.text('同时更新自动配队 BOX'), findsNothing);
    await _tap(t, '确认导入并查看规划');
    expect(api.args.last['applyBox'], isFalse);
  });

  testWidgets('failed import drops expired preview and opt-in before retry', (
    t,
  ) async {
    final api = await _start(t);
    api.fail = 'import';
    await _tap(t, '导入 Chaldea BOX');
    await _tap(t, '粘贴 JSON');
    await _tap(t, '同时更新自动配队 BOX');
    await _tap(t, '确认导入并查看规划');
    await _tap(t, '备份并更新');
    expect(find.textContaining('库存已变化'), findsOneWidget);
    expect(find.text('确认导入并查看规划'), findsNothing);
    api.fail = null;
    await _tap(t, '粘贴 JSON');
    await _tap(t, '确认导入并查看规划');
    expect(api.args.last['applyBox'], isFalse);
  });

  testWidgets(
    'search for an unowned servant and recover from a stale revision',
    (t) async {
      final api = await _start(t);
      await _tap(t, '养成规划');
      await t.enterText(find.byType(TextField).last, '候补');
      await t.pumpAndSettle();
      expect(find.text('演练剑士'), findsNothing);
      await _tap(t, '候补武者');
      await _tap(t, '满破');
      api.fail = 'saveServant';
      await _tap(t, '保存规划');
      expect(api.args.last['id'], 100101);
      expect(find.textContaining('库存已变化'), findsOneWidget);
      await _tap(t, '重新读取');
      expect(api.args.last, {'action': 'read'});
      expect(find.textContaining('库存已变化'), findsNothing);
      expect(t.takeException(), isNull);
    },
  );

  for (final width in [360.0, 1080.0]) {
    testWidgets(
      'set current, target, extras and reset planned growth at $width',
      (t) async {
        final api = await _start(t, width: width);
        await _tap(t, '养成规划');
        await _tap(t, '已持有');
        expect(find.text('候补武者'), findsNothing);
        await _tap(t, '演练剑士');
        await _tap(t, '修正当前');
        await _tap(t, '技能 9/9/9');
        await _tap(t, '设置目标');
        await _tap(t, '技能 10/10/10');
        await _tap(t, '追加全满');
        await _tap(t, '满破');
        await _tap(t, '圣杯、羁绊、芙芙与灵衣');
        await _tap(t, '训练灵衣');
        await t.enterText(find.byType(TextField).last, '2000');
        await t.pumpAndSettle();
        await _tap(t, '保存规划');
        final saved = api.args.last;
        expect(saved['action'], 'saveServant');
        expect(saved['id'], 100100);
        expect(saved['plan'], 'a');
        expect(saved['profile'], 'box');
        expect(saved['revision'], 'v1');
        expect(saved['current']['skills'], [9, 9, 9]);
        expect(saved['target'], {
          'ascension': 4,
          'skills': [10, 10, 10],
          'appendSkills': [10, 10, 10, 10, 10],
          'fouHp': 2000,
          'dress1': 1,
          'grail': 0,
        });
        await _tap(t, '演练剑士');
        await _tap(t, '重置目标');
        await _tap(t, '确认重置');
        expect(api.args.last, {
          'action': 'resetServant',
          'id': 100100,
          'plan': 'a',
          'profile': 'box',
          'revision': 'v2',
        });
        expect(t.takeException(), isNull);
      },
    );
  }
  testWidgets('material costs, QP, stock and estimated runs', (t) async {
    final api = await _start(t, width: 360);
    await _tap(t, '养成规划');
    await _tap(t, '素材缺口 · 1');
    expect(find.text('缺口 12'), findsOneWidget);
    expect(find.text('QP'), findsNothing);
    await _tap(t, '规划所需');
    expect(find.text('需求 21,000,000'), findsOneWidget);
    await _tap(t, '英雄之证');
    expect(find.text('方案消耗明细'), findsOneWidget);
    expect(find.text('演练剑士'), findsOneWidget);
    await t.enterText(find.byType(TextField).last, '9000000000000');
    await t.pumpAndSettle();
    expect(
      t
          .widget<FilledButton>(find.widgetWithText(FilledButton, '保存库存'))
          .onPressed,
      isNull,
    );
    await t.enterText(find.byType(TextField).last, '25');
    await t.pumpAndSettle();
    await _tap(t, '保存库存');
    expect(api.args.last, {
      'action': 'stock',
      'count': 25,
      'id': 3,
      'profile': 'box',
      'plan': 'a',
      'revision': 'v1',
    });
    await _tap(t, '刷本建议');
    expect(find.textContaining('11 AP / 次'), findsOneWidget);
    expect(find.textContaining('约 32 次'), findsOneWidget);
    expect(find.text('合计约 132 次 · 1,852 AP'), findsOneWidget);
    expect(find.textContaining('英雄之证、虚影之尘、龙之牙'), findsOneWidget);
    expect(t.takeException(), isNull);
  });

  testWidgets(
    'switch profiles and plans, create and delete with correct revisions',
    (t) async {
      final api = await _start(t);
      await _tap(t, '养成规划');
      await _tap(t, '本机 BOX');
      await _tap(t, '导入的国服账号');
      expect(api.args.last, {'action': 'read', 'profile': 'imported'});
      await _tap(t, '方案 A');
      await _tap(t, '方案 B');
      expect(api.args.last, {
        'action': 'read',
        'profile': 'imported',
        'plan': 'b',
      });
      await _tap(t, find.byTooltip('新建方案'));
      await t.enterText(find.byType(TextField).last, '挑战');
      await t.pumpAndSettle();
      await _tap(t, '保存');
      expect(api.args.last, {
        'action': 'createPlan',
        'profile': 'imported',
        'plan': 'b',
        'revision': 'v3',
        'name': '挑战',
      });
      await _tap(t, find.byTooltip('管理规划'));
      await _tap(t, '删除方案');
      await _tap(t, '删除方案');
      expect(api.args.last, {
        'action': 'deletePlan',
        'profile': 'imported',
        'plan': 'b',
        'revision': 'v4',
      });
      expect(t.takeException(), isNull);
    },
  );
}
