import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/configure.dart';
import 'package:maafgo_enhanced/run_target.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';

import 'console_test.dart' show Agent, click, start;
import 'task_hub_test.dart' show MenuAgent;

final field = find.byKey(const ValueKey('run-target'));

class _BatchAgent extends MenuAgent {
  String status = 'running';
  int completed = 0;
  @override
  Future<Json> call(String name, Json args) async {
    if (name == 'job_history') {
      return {
        'runs': [
          {
            'kind': 'project',
            'runId': 'r1',
            'status': status,
            'completed': completed,
            'requested': 1,
          },
        ],
        'tickets': [
          {'ticketId': 't1', 'runId': 'r1'},
        ],
      };
    }
    final reply = await super.call(name, args);
    if (name == 'start_job') reply['ticketId'] = 't1';
    return reply;
  }
}

Future<void> enter(WidgetTester t, String text) async {
  await t.enterText(field, text);
  await t.pumpAndSettle();
}

void main() {
  test(
    'Remainder requires the matching completed receipt and the same scope',
    () async {
      final api = _BatchAgent();
      final w = Workspace(api, true, {'instance': 'mumu0', 'layer': 'cn'});
      w.rememberBatch('当前关卡', RunTarget('1200'), {'ticketId': 't1'});
      await w.loadHistory();
      expect(w.completedRemainder('当前关卡'), isNull);
      api
        ..status = 'stopped'
        ..completed = 999;
      await w.loadHistory();
      expect(w.completedRemainder('当前关卡'), isNull);
      api
        ..status = 'completed'
        ..completed = 998;
      await w.loadHistory();
      expect(w.completedRemainder('当前关卡'), isNull);
      api.completed = 999;
      await w.loadHistory();
      expect(w.completedRemainder('当前关卡'), BigInt.from(201));
      expect(w.completedRemainder('日常战斗'), isNull);
      w.resetInputs();
      expect(w.completedRemainder('当前关卡'), isNull);
    },
  );

  testWidgets(
    'A finished batch offers only the remaining count, without authorizing more apples',
    (t) async {
      final api = _BatchAgent()
        ..status = 'completed'
        ..completed = 999;
      api.fields['原生自动战斗次数']!['default'] = '1';
      await start(t, api);
      await enter(t, '1250');
      await click(t, '金苹果');
      await click(t, '预检本批 999 场');
      await click(t, '确认启动');
      await click(t, '上批已完成 999 场 · 填入剩余 251 场');
      expect(find.text('251'), findsOneWidget);
      await click(t, '预检任务');
      final options = api.log.last.$2['options']['tasks'].single['options'];
      expect(options['原生自动战斗次数'], 251);
      expect(options['吃苹果'], 'none');
      expect(api.log.where((r) => r.$1 == 'start_job'), hasLength(1));
    },
  );

  test('An arbitrary decimal target is exact and each job remains bounded', () {
    for (final text in [
      '',
      '0',
      '0000',
      '1.2',
      '-3',
      '+4',
      '1e2',
      '7a',
      '0xff',
    ]) {
      expect(RunTarget(text).valid, isFalse);
    }
    expect(RunTarget('00004').batch, 4);
    expect(RunTarget('999').remaining, BigInt.zero);
    expect(RunTarget('1000').remaining, BigInt.one);
    expect(RunTarget('1000', allowBatches: false).valid, isFalse);
    final big = RunTarget('1000000000000000000000000');
    expect(big.batch, 999);
    expect(big.remaining.toString(), '999999999999999999999001');
  });

  testWidgets('Current quest previews a typed count with each ordinary apple', (
    t,
  ) async {
    final a = MenuAgent();
    a.fields['吃苹果']!['cases'].addAll([
      {'name': 'copper', 'label': '铜苹果'},
      {'name': 'blue', 'label': '蓝苹果'},
    ]);
    await start(t, a);
    await enter(t, '17');
    for (final (name, code) in [
      ('金苹果', 'gold'),
      ('银苹果', 'silver'),
      ('铜苹果', 'copper'),
      ('蓝苹果', 'blue'),
    ]) {
      await click(t, name);
      await click(t, '预检任务');
      final options = a.log.last.$2['options']['tasks'].single['options'];
      expect(options['吃苹果'], code);
      expect(options['原生自动战斗次数'], 17);
      await click(t, '返回修改');
    }
    expect(a.log.any((r) => r.$1 == 'start_job'), isFalse);
  });

  testWidgets(
    'Native draft retains the full goal, invalid input cannot submit',
    (t) async {
      final a = MenuAgent();
      await start(t, a);
      for (final text in ['0', '-8', '1.5', '']) {
        await enter(t, text);
        expect(find.text('请输入正整数场次'), findsOneWidget);
        await click(t, '预检任务');
        expect(a.log.any((r) => r.$1 == 'preview_job'), isFalse);
      }
      await enter(t, '999');
      await t.tap(find.byTooltip('增加场次'));
      await t.pumpAndSettle();
      expect(find.textContaining('剩余 1 场'), findsOneWidget);
      await enter(t, '1333');
      await click(t, '日常本');
      await click(t, '当前关卡');
      expect(find.text('1333'), findsOneWidget);
      expect(find.textContaining('剩余 334 场'), findsOneWidget);
      await click(t, '预检本批 999 场');
      final step = a.log.last.$2['options']['tasks'].single;
      expect(step['options']['原生自动战斗次数'], 999);
      expect(step['options']['吃苹果'], 'none');
      expect(a.log.where((r) => r.$1 == 'preview_job'), hasLength(1));
    },
  );

  for (final pods in [0, 1]) {
    testWidgets('Grand fixed plan, $pods pod per run, no implicit approval', (
      t,
    ) async {
      final w = Workspace(Agent(), false, {'instance': 'mumu0', 'layer': 'cn'});
      final Json item = {
        'name': '冠位.json',
        'hash': 'v1',
        'naturalApOnly': true,
        'appleRefills': true,
        'grandStage': <String, dynamic>{'ap': 40, 'stormPods': pods},
      };
      w.projects = [item];
      w.draft
        ..project = item['name']
        ..count = 3
        ..useCurrent = true;
      Json? request;
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: SizedBox(
                width: 320,
                child: Configure(w, () {
                  request = w.quickRequest();
                }),
              ),
            ),
          ),
        ),
      );
      await t.pumpAndSettle();
      await enter(t, '12');
      expect(find.text('本批最多 480 AP · 需 ${12 * pods} 个风暴罐'), findsOneWidget);
      expect(w.quickRequest()['options'], isNot(contains('maxStormPods')));
      if (pods == 1) {
        await click(t, '上限设为 12 个');
        await enter(t, '40');
        expect(w.quickRequest()['options']['maxStormPods'], 12);
        await click(t, '取消用罐');
        expect(w.quickRequest()['options'], isNot(contains('maxStormPods')));
        await click(t, '上限设为 40 个');
      } else {
        expect(find.textContaining('上限设为'), findsNothing);
      }
      await click(t, '预检任务');
      final options = request!['options'];
      expect(options['automatic'], isTrue);
      expect(options['useCurrentTeam'], isFalse);
      expect(options['stopOnBondMax'], isTrue);
      expect(options['count'], pods == 1 ? 40 : 12);
      expect(options['limits'], safeLimits());
      expect(options['maxStormPods'], pods == 1 ? 40 : null);
      await enter(t, '1002');
      expect(find.textContaining('剩余 3 场'), findsOneWidget);
      await click(t, '预检本批 999 场');
      expect(request!['options']['count'], 999);
      expect(request!['options']['maxStormPods'], pods == 1 ? 40 : null);
      expect(t.takeException(), isNull);
    });
  }
}
