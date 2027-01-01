import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/main.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';

class Agent implements Gateway {
  final log = <(String, Json)>[];
  bool blocked = false;
  bool busy = false;
  @override
  Future<Json> call(String name, Json args) async {
    log.add((name, args));
    final first = args['instance'] == 'mumu0';
    return switch (name) {
      'capabilities' || 'instances' => {
        'instances': [
          {
            'instance': 'mumu0',
            'layer': 'cn',
            'status': busy ? 'running' : 'idle',
            if (busy) 'runId': 'active',
          },
          {'instance': 'mumu1', 'layer': 'cn', 'status': 'idle'},
        ],
      },
      'status' => {
        'kind': 'battle',
        'status': 'running',
        'runId': 'active',
        'requested': 3,
        'progress': {'completed': 1},
      },
      'job_history' => {
        'runs': [
          {
            'kind': 'story',
            'status': 'completed',
            'requested': 1,
            'completed': 1,
            'startedAt': 1700000000,
          },
        ],
      },
      'projects' => {
        'battles': [
          {
            'name': first ? '甲.json' : '乙.json',
            'hash': 'version',
            'turnCount': 1,
            'title': '测试',
          },
        ],
      },
      'inventory' => {
        'servants': {'count': 24},
        'equips': {'count': 12},
        'total': 1,
        'items': [
          {'id': 1, 'name': first ? '剑士' : '骑士'},
        ],
      },
      'preview_job' => {
        'instance': args['instance'],
        'kind': args['kind'],
        'count': args['options']['count'],
        if (args['kind'] == 'battle') ...{
          'risks': [
            {'code': 'ap', 'label': '将消耗 AP'},
          ],
          'riskLabels': ['将消耗 AP'],
        },
        'blockers': [if (blocked) '无设备'],
        'canStart': !blocked,
        'planId': 'single-use',
      },
      'start_job' || 'enqueue_job' => {'status': 'running'},
      'pause' || 'stop' || 'resume' => {},
      _ => throw StateError(name),
    };
  }

  @override
  Future<void> close() async {}
  @override
  Future<Json> catalog(Json device) async => {
    'defaults': {
      'newBattle': {
        'team': {
          'name': '未命名方案',
          'onFieldSvts': [null, null, null],
          'backupSvts': [null, null, null],
        },
        'actions': [],
      },
      'servant': {'supportType': 'none'},
    },
    'servants': [
      {
        'id': 100100,
        'name': '测试剑士',
        'className': '剑',
        'cost': 16,
        'cards': [1, 1, 2, 2, 3],
        'owned': true,
      },
    ],
    'equips': [],
    'mysticCodes': [],
  };
  @override
  String? portrait(int id, bool equip) => null;
}

Future<void> start(WidgetTester t, Agent a, [double width = 1200]) async {
  t.view.devicePixelRatio = 1;
  t.view.physicalSize = Size(width, 850);
  addTearDown(t.view.reset);
  await t.pumpWidget(ConsoleApp(() async => a));
  await t.pumpAndSettle();
}

Future<void> click(WidgetTester t, String text) async {
  final f = find.text(text).first;
  await t.ensureVisible(f);
  await t.tap(f);
  await t.pumpAndSettle();
}

void main() {
  test('Restrict resource use and validate task fields', () {
    final d = Draft();
    expect(() => d.request(null), throwsFormatException);
    final req = d.request({'name': 'a.json', 'hash': 'v1'});
    expect(req['options']['limits'], {
      'refills': {},
      'seals': 0,
      'flameLimits': {},
      'disableRecovery': true,
    });
    expect(req['options']['stopOnBondMax'], true);
    d.task = Task.rotate;
    expect(() => d.request(null), throwsFormatException);
    d.quest = '1001';
    expect(d.request(null)['options'], isNot(contains('maxAP')));
    d.task = Task.scan;
    expect(d.request(null)['options'], {'importScope': 'main'});
  });

  test('Reject stale or cross-instance preview without sending', () async {
    final a = Agent();
    final w = Workspace(a, true, {'instance': 'mumu1'});
    await expectLater(
      w.submit({
        'canStart': true,
        'blockers': [],
        'planId': 'id',
        'instance': 'mumu0',
      }, false),
      throwsFormatException,
    );
    await expectLater(
      w.submit({
        'canStart': true,
        'blockers': ['blocked'],
        'planId': 'id',
        'instance': 'mumu1',
      }, true),
      throwsFormatException,
    );
    expect(a.log, isEmpty);
  });

  for (final formation in [true, false]) {
    testWidgets('Library uses the explicit purpose, formation=$formation', (
      t,
    ) async {
      final a = Agent();
      await start(t, a);
      await t.enterText(find.byType(TextField).first, '17');
      if (!formation) await click(t, '仅编队');
      await click(t, '方案库');
      await click(t, formation ? '仅编队' : '用于周回');
      expect(a.log.where((e) => e.$1 == 'preview_job'), isEmpty);
      await click(t, '预检任务');
      final request = a.log.singleWhere((e) => e.$1 == 'preview_job').$2;
      expect(request['name'], '甲.json');
      expect(request['kind'], formation ? 'formation' : 'battle');
      expect(request['options']['count'], formation ? null : 17);
      expect(a.log.where((e) => e.$1 == 'start_job'), isEmpty);
    });
  }

  testWidgets('Choose project, type a count and explicitly confirm once', (
    t,
  ) async {
    final a = Agent();
    await start(t, a);
    await click(t, '选择方案');
    expect(find.textContaining('选择方案  ·  同关周回'), findsOneWidget);
    await click(t, '甲');
    await click(t, '确认选用');
    await t.enterText(find.byType(TextField).first, '17');
    await click(t, '预检任务');
    expect(a.log.last.$1, 'preview_job');
    expect(a.log.last.$2['options']['count'], 17);
    expect(a.log.last.$2['hash'], 'version');
    expect(find.text('确认任务'), findsOneWidget);
    expect(find.textContaining('个人空间 → 游戏设置'), findsOneWidget);
    expect(find.textContaining('战斗中宝具语音字幕显示'), findsOneWidget);
    expect(find.textContaining('战斗中语音字幕显示'), findsOneWidget);
    expect(find.textContaining('缩短敌人消失时间'), findsOneWidget);
    expect(find.textContaining('技能使用确认'), findsOneWidget);
    await click(t, '确认启动');
    final sent = a.log.where((e) => e.$1 == 'start_job').single.$2;
    expect(sent['instance'], 'mumu0');
    expect(sent['planId'], 'single-use');
    expect(sent['request_id'], matches(RegExp(r'^[0-9a-f]{32}$')));
  });

  testWidgets('Blocked preview cannot launch. Instance drafts stay isolated', (
    t,
  ) async {
    final a = Agent()..blocked = true;
    await start(t, a);
    await click(t, '推进主线');
    await click(t, '预检任务');
    expect(find.text('无设备'), findsOneWidget);
    expect(find.text('确认启动'), findsNothing);
    expect(find.text('确认排队'), findsNothing);
    await click(t, '返回修改');
    await click(t, 'MuMu-1');
    expect(find.text('选择方案'), findsOneWidget);
    await click(t, '方案库');
    expect(find.text('乙'), findsOneWidget);
    expect(find.text('甲'), findsNothing);
    await click(t, '个人 BOX');
    await t.pump(const Duration(milliseconds: 300));
    expect(find.text('骑士'), findsOneWidget);
  });

  testWidgets('Control only a specific owned run', (t) async {
    final a = Agent()..busy = true;
    await start(t, a);
    await t.pump(const Duration(seconds: 4));
    await t.pump();
    await click(t, '暂停');
    expect(a.log.where((e) => e.$1 == 'pause').single.$2, {
      'instance': 'mumu0',
      'runId': 'active',
    });
    await click(t, '停止任务');
    await click(t, '取消');
    expect(a.log.any((e) => e.$1 == 'stop'), false);
  });

  testWidgets(
    'Compact navigation retains instance and opens equipment directly',
    (t) async {
      final a = Agent();
      await start(t, a, 360);
      await click(t, '礼装 ');
      expect(find.text('MuMu-0'), findsOneWidget);
      expect(a.log.where((e) => e.$1 == 'inventory').last.$2['kind'], 'equips');
      await t.tap(find.byTooltip('打开菜单'));
      await t.pumpAndSettle();
      await click(t, '运行记录');
      expect(find.text('MuMu-0'), findsOneWidget);
      expect(t.takeException(), isNull);
    },
  );
  for (final width in [360.0, 768.0, 992.0, 1366.0]) {
    testWidgets('Task configuration fits $width px', (t) async {
      final a = Agent();
      await start(t, a, width);
      for (final task in Task.values.take(6)) {
        await click(t, task.label);
        expect(t.takeException(), isNull);
      }
      await click(t, '预检任务');
      expect(find.textContaining('战斗中语音字幕显示'), findsNothing);
      await click(t, '确认排队');
      expect(a.log.where((e) => e.$1 == 'enqueue_job').length, 1);
      expect(a.log.any((e) => e.$1 == 'start_job'), false);
    });
  }
}
