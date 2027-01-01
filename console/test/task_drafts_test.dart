import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/run_counter.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:maafgo_enhanced/utilities.dart';
import 'package:maafgo_enhanced/workshop/model.dart';

import 'console_test.dart' show click, start;
import 'task_hub_test.dart' show MenuAgent;

class _Menu extends MenuAgent {
  _Menu() {
    fields['原生自动战斗次数']!['default'] = '1';
    tasks.firstWhere((t) => t['name'] == '挑战强化本')['options'].add('关前满绊处理');
    fields['关前满绊处理'] = {
      'type': 'select',
      'default': 'off',
      'cases': [
        {'name': 'off', 'label': '沿用原有结算设置'},
        {'name': 'check', 'label': '出击前检查'},
        {'name': 'reserve', 'label': '只换后排'},
      ],
    };
  }
  String account = 'one';
  @override
  Future<Json> call(String name, Json args) async {
    final reply = await super.call(name, args);
    if (name == 'inventory') reply['account'] = {'tag': account};
    return reply;
  }
}

int _runs(WidgetTester t) =>
    t.widget<RunCounter>(find.byType(RunCounter)).value;

void main() {
  testWidgets(
    'Counts typed before first project selection stay with that project',
    (t) async {
      final api = _Menu();
      await start(t, api);
      await click(t, '已存方案');
      await click(t, '5');
      await click(t, '选择方案');
      await click(t, '甲');
      await click(t, '确认选用');
      expect(_runs(t), 5);
      await click(t, '日常本');
      await click(t, '已存方案');
      expect(_runs(t), 5);
    },
  );

  testWidgets(
    'Fusion settings are restored for editing without changing the active value',
    (t) async {
      final w = Workspace(_Menu(), true, {'instance': 'mumu0', 'layer': 'cn'});
      w.directory['preview_job'] = {
        'inputSchema': {
          'properties': {
            'fusion': {
              'properties': {
                'equip': {'type': 'boolean'},
              },
            },
          },
        },
      };
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: Utilities(
              w,
              WorkshopModel(w),
              connections: null,
              importPlan: (_) async {},
              navigate: (_) {},
            ),
          ),
        ),
      );
      await t.pumpAndSettle();
      await click(t, '识别融合');
      await click(t, '跟随默认');
      await click(t, '开启');
      await t.tap(find.byType(CloseButton).last);
      await t.pumpAndSettle();
      expect(w.fusion, isEmpty);
      expect(find.text('有未应用的暂存'), findsOneWidget);
      await click(t, '识别融合');
      expect(find.text('开启'), findsOneWidget);
      await click(t, '应用');
      expect(w.fusion, {'equip': true});
      expect(w.transientForms, isEmpty);
    },
  );

  testWidgets(
    'Free quest survives tab, sidebar and instance changes without running',
    (t) async {
      final api = _Menu();
      await start(t, api);
      await click(t, '自由本');
      await click(t, '宅邸残迹');
      await click(t, '爆炸中心地');
      await click(t, '5');
      await click(t, '日常本');
      expect(_runs(t), 1);
      await click(t, '3');
      await click(t, '自由本');
      expect(_runs(t), 5);
      expect(find.text('爆炸中心地'), findsOneWidget);
      await click(t, '方案库');
      await click(t, '任务中心');
      expect(_runs(t), 5);
      await click(t, 'MuMu-1');
      await click(t, '自由本');
      expect(_runs(t), 1);
      await click(t, '10');
      await click(t, 'MuMu-0');
      expect(_runs(t), 5);
      expect(find.text('爆炸中心地'), findsOneWidget);
      await click(t, '清除暂存');
      expect(_runs(t), 1);
      expect(find.text('宅邸残迹'), findsOneWidget);
      await click(t, '日常本');
      expect(_runs(t), 3);
      await click(t, 'MuMu-1');
      expect(_runs(t), 10);
      expect(api.log.any((e) => e.$1.endsWith('_job')), isFalse);
    },
  );

  testWidgets(
    'Quick and detailed modes share counts and supported bond settings',
    (t) async {
      final api = _Menu();
      await start(t, api);
      await click(t, '自动打强化本');
      await click(t, '5');
      await click(t, '详细设置');
      await click(t, '出击前检查');
      await click(t, '只换后排');
      await click(t, '快速设置');
      expect(_runs(t), 5);
      expect(find.text(bonds['reserve']!), findsOneWidget);
      await click(t, '3');
      await click(t, '自动推主线');
      expect(_runs(t), 1);
      await click(t, '自动打强化本');
      await click(t, '详细设置');
      expect(find.text('只换后排'), findsOneWidget);
      await click(t, '预检任务');
      final step = api.log.last.$2['options']['tasks'].single;
      expect(step['options']['强化-挑战次数上限'], 3);
      expect(step['options']['关前满绊处理'], 'reserve');
      await click(t, '返回修改');
      expect(api.log.any((e) => e.$1 == 'start_job'), isFalse);
    },
  );

  testWidgets(
    'Development tasks and incomplete values stay on the correct instance',
    (t) async {
      final api = _Menu();
      await start(t, api);
      await click(t, '日常养成');
      await click(t, '强化技能');
      await t.tap(find.byType(DropdownButtonFormField<String>).first);
      await t.pumpAndSettle();
      await click(t, '指定等级');
      await click(t, 'MuMu-1');
      expect(find.text('指定等级'), findsNothing);
      await click(t, 'MuMu-0');
      expect(find.text('指定等级'), findsOneWidget);
      await click(t, '战斗');
      await click(t, '自由本');
      await t.enterText(find.byType(TextFormField).last, '0');
      await click(t, '日常养成');
      await click(t, '战斗');
      expect(_runs(t), 0);
      await click(t, '预检任务');
      expect(api.log.any((e) => e.$1.endsWith('_job')), isFalse);
    },
  );

  testWidgets('Explicit plan selection wins over retained Free Quest', (
    t,
  ) async {
    final api = _Menu();
    await start(t, api);
    await click(t, '自由本');
    await click(t, '5');
    await click(t, '方案库');
    await click(t, '用于周回');
    expect(find.text('编队方式'), findsOneWidget);
    expect(_runs(t), 1);
    await click(t, '3');
    await click(t, '自由本');
    expect(_runs(t), 5);
    await click(t, '已存方案');
    expect(_runs(t), 3);
  });

  testWidgets('A completed submission consumes only its own inline form', (
    t,
  ) async {
    final api = _Menu();
    await start(t, api);
    await click(t, '日常本');
    await click(t, '3');
    await click(t, '自由本');
    await click(t, '5');
    await click(t, '预检任务');
    await click(t, '返回修改');
    expect(_runs(t), 5);
    await click(t, '预检任务');
    await click(t, '确认启动');
    expect(api.log.where((e) => e.$1 == 'start_job'), hasLength(1));
    expect(_runs(t), 1);
    await click(t, '日常本');
    expect(_runs(t), 3);
  });

  test('Refreshing an instance discards old inputs only if its BOX binding changed', () async {
    final api = _Menu();
    final w = Workspace(api, true, {'instance': 'mumu0', 'layer': 'cn'});
    await w.load();
    w.taskInputs['key'] = {'value': 2};
    w.stepInputs['new'] = {'value': 3};
    w.transientForms['draft'] = {'value': 4};
    w.draft.count = 9;
    await w.load();
    expect(w.taskInputs, isNotEmpty);
    expect(w.draft.count, 9);
    api.account = 'two';
    await w.load();
    expect(w.taskInputs, isEmpty);
    expect(w.stepInputs, isEmpty);
    expect(w.transientForms, isEmpty);
    expect(w.draft.count, 1);
  });
}
