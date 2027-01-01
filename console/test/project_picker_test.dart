import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/library.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:maafgo_enhanced/widgets.dart';

import 'console_test.dart' show Agent, click, start;

class _Projects extends Agent {
  int catalogReads = 0;
  bool offline = false;
  String version = 'a';

  @override
  Future<Json> catalog(Json device) async {
    catalogReads++;
    if (offline) throw StateError('no catalog');
    return {
      ...await super.catalog(device),
      'servants': [
        {'id': 1, 'name': '前排剑士'},
        {
          'id': 2,
          'name': '好友术士',
          'aliases': [21],
          'searchAliases': ['caster'],
        },
        {'id': 3, 'name': '后排弓手'},
      ],
      'equips': [
        {'id': 8, 'name': '助战礼装'},
        {'id': 9, 'name': '冠位礼装'},
      ],
    };
  }

  @override
  Future<Json> call(String name, Json args) async {
    if (name == 'projects') return {'battles': _library(this).projects};
    if (name != 'read_project') return super.call(name, args);
    log.add((name, args));
    return {
      'name': args['name'],
      'hash': version,
      'data': {
        'team': {
          'onFieldSvts': [
            {'svtId': 1},
            null,
            {'svtId': 21, 'supportType': 'friend', 'ceId': 8},
          ],
          'backupSvts': [
            {'svtId': 3},
          ],
          'mysticCode': {'mysticCodeId': 210},
        },
        'delegate': {
          'replaceMemberIndexes': [
            [0, 3],
          ],
        },
        'actions': [
          {'type': 'skill', 'skill': 2},
          {
            'type': 'attack',
            'attacks': [
              {'svt': 0, 'isTD': true},
            ],
          },
        ],
      },
    };
  }
}

Workspace _library(_Projects api) =>
    Workspace(api, true, {'instance': 'mumu0', 'layer': 'cn'})
      ..projects = [
        {
          'name': '换人.json',
          'hash': 'a',
          'title': '第一队',
          'favorite': true,
          'modifiedAt': '2027-01-01T00:00:00',
          'lineup': [
            {'svtId': 1},
            null,
            {
              'svtId': 21,
              'supportType': 'friend',
              'ceIds': [8, 9],
            },
            {'svtId': 3},
            null,
            null,
          ],
          'turnCount': 2,
          'skillCount': 3,
          'npCount': 2,
          'swapCount': 1,
          'turnPreview': [
            {
              'skills': 3,
              'nps': [3],
            },
            {
              'skills': 0,
              'nps': [null],
            },
          ],
        },
        {
          'name': '常规.json',
          'hash': 'b',
          'servants': [null, 1, null],
          'turnCount': 0,
        },
        {'name': '损坏.json', 'error': 'malformed'},
      ];

Future<void> _open(
  WidgetTester t,
  Workspace w,
  ValueChanged<Json?> result, {
  double width = 1100,
  Json? initial,
}) async {
  t.view.devicePixelRatio = 1;
  t.view.physicalSize = Size(width, 760);
  addTearDown(t.view.reset);
  await t.pumpWidget(
    MaterialApp(
      theme: consoleTheme(),
      home: Scaffold(
        body: Builder(
          builder: (ctx) => TextButton(
            onPressed: () async => result(
              await pickProject(ctx, w, purpose: '仅编队', initial: initial),
            ),
            child: const Text('打开'),
          ),
        ),
      ),
    ),
  );
  await click(t, '打开');
}

void main() {
  testWidgets('Chosen team remains identifiable on a narrow task form', (
    t,
  ) async {
    final api = _Projects();
    await start(t, api, 360);
    await click(t, '选择方案');
    await click(t, '换人');
    await click(t, '确认选用');
    expect(find.text('换人'), findsOneWidget);
    expect(find.text('助战'), findsOneWidget);
    expect(find.byTooltip('4 号位  后排弓手'), findsOneWidget);
    expect(find.textContaining('1 次换人'), findsOneWidget);
    await click(t, '换人');
    expect(find.text('已选 · 换人'), findsOneWidget);
    await click(t, '取消');
    expect(api.catalogReads, 1);
    expect(api.log.where((call) => call.$1 == 'preview_job'), isEmpty);
    expect(t.takeException(), isNull);
  });

  for (final width in [320.0, 360.0, 1100.0]) {
    testWidgets('Visible party, filtered selection and cancel at $width', (
      t,
    ) async {
      final api = _Projects();
      final w = _library(api)..draft.project = '常规.json';
      final results = <Json?>[];
      await _open(t, w, results.add, width: width, initial: w.selected);
      expect(find.text('已选 · 常规'), findsOneWidget);
      expect(find.text('助战'), findsOneWidget);
      expect(find.text('好友术士'), findsOneWidget);
      expect(
        find.textContaining('宝具 后排弓手', findRichText: true),
        findsOneWidget,
      );
      expect(find.textContaining('宝具 待定', findRichText: true), findsOneWidget);
      expect(find.textContaining('1 次换人'), findsOneWidget);
      expect(find.byTooltip('3 号位  助战 · 好友术士\n助战礼装、冠位礼装'), findsOneWidget);
      expect(
        t
            .widgetList<Portrait>(find.byType(Portrait))
            .any((p) => p.equip && p.id == 8),
        isTrue,
      );
      final front = t.getCenter(find.text('前排').first);
      final back = t.getCenter(find.text('后排').first);
      if (width < 500) {
        expect(front.dy, lessThan(back.dy));
      } else {
        expect(front.dx, lessThan(back.dx));
        expect(front.dy, back.dy);
      }
      await click(t, '换人');
      expect(results, isEmpty);
      expect(find.text('已选 · 换人'), findsOneWidget);
      await click(t, '取消');
      expect(results, [null]);
      expect(w.draft.project, '常规.json');
      await click(t, '打开');
      for (final query in ['第一队', '换人.json', 'CASTER 冠位礼装', '后排弓手']) {
        await t.enterText(find.byType(TextField), query);
        await t.pumpAndSettle();
        expect(find.text('换人'), findsOneWidget);
        expect(find.text('常规'), findsNothing);
        expect(
          t.widget<FilledButton>(find.byType(FilledButton)).onPressed,
          isNull,
        );
      }
      await click(t, '好友术士');
      expect(results, [null]);
      await click(t, '确认选用');
      expect(results.last, w.projects.first);
      expect(api.catalogReads, 1);
      expect(api.log, isEmpty);
      expect(t.takeException(), isNull);
    });
  }

  testWidgets('Details read only one project and verify the version', (
    t,
  ) async {
    final api = _Projects();
    final w = _library(api);
    await _open(t, w, (_) => fail('opening details must not select'));
    await click(t, '出招详情');
    expect(find.text('换人 · 出招详情'), findsOneWidget);
    expect(find.textContaining('换人 1 ↔ 4'), findsOneWidget);
    expect(api.log.single.$2, {'name': '换人.json', 'instance': 'mumu0'});
    await t.tap(find.byType(CloseButton).last);
    await t.pumpAndSettle();
    api.version = 'changed';
    await click(t, '出招详情');
    expect(find.textContaining('请刷新方案库'), findsOneWidget);
    expect(find.text('换人 · 出招详情'), findsNothing);
    expect(t.widget<FilledButton>(find.byType(FilledButton)).onPressed, isNull);
  });

  testWidgets('Empty, invalid and filtered results have usable fallbacks', (
    t,
  ) async {
    final api = _Projects()..offline = true;
    final w = _library(api);
    final results = <Json?>[];
    await _open(t, w, results.add);
    expect(find.textContaining('图鉴读取失败'), findsOneWidget);
    expect(find.text('自动战斗'), findsOneWidget);
    expect(find.text('文件异常，请在工坊检查'), findsOneWidget);
    await click(t, '收藏');
    expect(find.text('换人'), findsOneWidget);
    expect(find.text('常规'), findsNothing);
    await t.enterText(find.byType(TextField), '不存在');
    await t.pumpAndSettle();
    expect(find.text('没有匹配的方案'), findsOneWidget);
    await click(t, '显示全部方案');
    await click(t, '损坏');
    expect(t.widget<FilledButton>(find.byType(FilledButton)).onPressed, isNull);
    await t.enterText(find.byType(TextField), '21');
    await t.pumpAndSettle();
    expect(find.text('换人'), findsOneWidget);
    await click(t, '取消');
    w.projects = [];
    await click(t, '打开');
    expect(find.textContaining('在编队工坊新建或导入'), findsOneWidget);
    await click(t, '取消');
    expect(results, [null, null]);
  });

  testWidgets('Stale version and changed account cannot be confirmed', (
    t,
  ) async {
    final w = _library(_Projects());
    final results = <Json?>[];
    await _open(t, w, results.add);
    await click(t, '换人');
    w.projects.first['hash'] = 'changed';
    await click(t, '确认选用');
    expect(results, isEmpty);
    expect(t.widget<FilledButton>(find.byType(FilledButton)).onPressed, isNull);
    await click(t, '常规');
    w.inventory = {
      'account': {'tag': 'different'},
    };
    await click(t, '确认选用');
    expect(results, [null]);
  });
}
