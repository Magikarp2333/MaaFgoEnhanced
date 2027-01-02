import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/auto_farm.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';

import 'console_test.dart' show click, start;
import 'current_quest_test.dart' show Live, current;

const free = <String, dynamic>{
  'questId': 93000002,
  'phase': 3,
  'name': '爆炸中心地',
  'kind': 'free',
  'detail': '冬木',
  'ap': 4,
};
const grand = <String, dynamic>{
  'questId': 94149831,
  'phase': 1,
  'name': '冠位钻研战〔骑兵〕 Ⅰ',
  'kind': 'grand',
  'ap': 40,
  'stormPods': 1,
};
const daily = <String, dynamic>{
  'questId': 94061640,
  'phase': 1,
  'name': '打开宝物库之门 极级',
  'kind': 'daily',
  'detail': '迦勒底之门 · QP',
  'ap': 40,
};

class _Auto extends Live {
  int? recommendation;
  _Auto() {
    recognized = {...current, ...free};
  }
  @override
  Future<Json> workshop(Json device, String method, Json args) async {
    if (method == 'growth' && recommendation != null) {
      return {
        'profile': 'box',
        'plan': 'a',
        'revision': 'rev',
        'profiles': [
          {'id': 'box', 'name': '本机 BOX'},
        ],
        'plans': [
          {'id': 'a', 'name': '练度计划'},
        ],
        'routes': [
          {
            'name': '冬木',
            'questId': recommendation,
            'itemName': '英雄之证',
            'ap': 4,
            'runs': 32,
          },
        ],
      };
    }
    if (method == 'farmStages') {
      log.add((method, args));
      return {
        'stages': [daily, grand, free],
      };
    }
    return super.workshop(device, method, args);
  }

  @override
  Future<Json> call(String name, Json args) async {
    if (name == 'farm_quest') {
      log.add((name, args));
      return {...args, 'enemySource': 'JP', 'enemyHash': 'jp-demo'};
    }
    final result = await super.call(name, args);
    if (name == 'preview_job' && args['kind'] == 'farm_rotate') {
      final options = args['options'] as Json;
      result['validation'] = <String, dynamic>{
        'autoStrategy': options['autoStrategy'],
        'boxSource': 'capture',
        'boxOCR': <String, dynamic>{'skills': 2},
        'stage': [
          free,
          grand,
          daily,
        ].where((s) => s['questId'] == options['questId']).firstOrNull,
      };
    }
    return result;
  }
}

void main() {
  final podLimit = find.byWidgetPredicate(
    (w) => w is TextField && w.decoration?.labelText == '风暴罐上限',
  );

  test(
    'Stage defaults preserve explicit strategies across restricted stages',
    () {
      final farm = AutoFarmDraft()..chooseStage(grand);
      expect(farm.strategy, 'bond');
      farm.select(null, typed: '93000002');
      expect(farm.strategy, 'native');
      farm.chooseStage(grand);
      farm.chooseStage(free);
      expect(farm.strategy, 'native');
      farm.strategy = 'speed';
      farm.chooseStage(daily);
      expect(farm.strategy, 'native');
      farm.chooseStage(grand);
      expect(farm.strategy, 'speed');
      farm.strategy = 'bond';
      farm.chooseStage({'warId': 401});
      expect(farm.strategy, 'native');
      farm.chooseStage(free);
      expect(farm.strategy, 'bond');
    },
  );

  test('Auto farm never inherits ordinary or rotation form values', () {
    final w = Workspace(_Auto(), true, {'layer': 'cn', 'instance': 'mumu0'});
    final d = w.draft;
    w.projects = [
      {'name': 'other.json', 'hash': 'v'},
    ];
    d.project = 'other.json';
    w.setLimits(w.selected!, {
      'refills': {'gold': 1},
    });
    d.task = Task.rotate;
    d.quest = '1111';
    d.budget = '500';
    d.rotation = 'replan';
    d.count = 10;
    w.forms[w.formKey('farm_rotate', quick: true)] = {
      'autoStrategy': 'bond',
      'phase': 5,
      'maxStormPods': 8,
    };
    d.task = Task.autoFarm;
    expect(w.quickRequest, throwsFormatException);
    d.autoFarm.select(free);
    expect(w.quickRequest(), {
      'kind': 'farm_rotate',
      'options': {
        'autoStrategy': 'native',
        'questId': 93000002,
        'phase': 3,
        'count': 1,
        'maxAP': 4,
        'rotation': 'reserve',
      },
    });
    d.autoFarm.select(grand);
    expect(w.quickRequest, throwsFormatException);
    d.autoFarm.strategy = 'speed';
    d.autoFarm.pods = '1';
    d.autoFarm.enemyHash = 'test';
    expect(w.quickRequest()['options']['maxStormPods'], 1);
    d.autoFarm.select(null, typed: '1234567');
    final options = w.quickRequest()['options'] as Json;
    expect(options, isNot(contains('maxStormPods')));
    expect(options, isNot(contains('phase')));
    expect(options, isNot(contains('jpEnemyHashes')));
    d.autoFarm.select(daily);
    expect(w.quickRequest, throwsFormatException);
    d.task = Task.rotate;
    expect(w.quickRequest()['options'], {
      'questId': 1111,
      'maxAP': 500,
      'rotation': 'replan',
      'count': 10,
      'phase': 5,
      'maxStormPods': 8,
    });
    d.task = Task.autoFarm;
    d.autoFarm.select(free);
    w.device['layer'] = 'jp';
    expect(w.quickRequest, throwsFormatException);
  });

  test('Queue and run history keep the two farming modes distinct', () {
    expect(runKind({'kind': 'farm_rotate', 'autoStrategy': 'speed'}), '全自动周回');
    expect(
      titleOf({
        'kind': 'farm_rotate',
        'options': {'autoStrategy': 'bond'},
      }),
      '全自动周回',
    );
    expect(titleOf({'kind': 'farm_rotate', 'options': {}}), '满绊轮换');
  });

  testWidgets('Only confirmed samples apply to the selected Laplace quest', (
    t,
  ) async {
    final api = _Auto();
    await start(t, api);
    await click(t, '全自动周回');
    await click(t, '效率优先');
    await click(t, '高级选项');
    await t.enterText(find.byKey(const ValueKey('COST 上限')), '105');
    await t.enterText(find.byKey(const ValueKey('试算上限')), '65');
    await t.pumpAndSettle();
    await click(t, '核对敌方样本');
    await click(t, '查询敌方资料');
    expect(api.callsTo('farm_quest').single, {
      'questId': 93000002,
      'phase': 3,
      'instance': 'mumu0',
    });
    expect(api.callsTo('preview_job'), isEmpty);
    await click(t, '确认本次使用该日服样本');
    await click(t, '预检任务');
    final options = api.callsTo('preview_job').single['options'];
    expect(options['jpEnemyHashes'], {'93000002': 'jp-demo'});
    expect(options['costLimit'], 105);
    expect(options['maxTrials'], 65);
    await click(t, '返回修改');
    await click(t, '通用挂机');
    await click(t, '预检任务');
    final native = api.callsTo('preview_job').last['options'];
    expect(native['costLimit'], 105);
    expect(native, isNot(contains('jpEnemyHashes')));
    expect(native, isNot(contains('maxTrials')));
  });

  for (final width in [360.0, 1200.0]) {
    testWidgets('Recognized free quest previews native farming at $width', (
      t,
    ) async {
      final api = _Auto();
      await start(t, api, width);
      await click(t, '全自动周回');
      expect(find.text('满绊轮换'), findsOneWidget);
      expect(find.text('选择方案'), findsNothing);
      expect(find.text('爆炸中心地'), findsOneWidget);
      expect(find.textContaining('无需安装 Laplace'), findsOneWidget);
      expect(find.textContaining('羁绊加成礼装'), findsOneWidget);
      await click(t, '预检任务');
      expect(api.callsTo('preview_job').single, {
        'instance': 'mumu0',
        'kind': 'farm_rotate',
        'options': {
          'autoStrategy': 'native',
          'questId': 93000002,
          'phase': 3,
          'count': 1,
          'maxAP': 4,
          'rotation': 'reserve',
        },
      });
      expect(find.text('BOX 来源 · 登录抓包'), findsOneWidget);
      expect(find.textContaining('主动技能 2 项'), findsOneWidget);
      await click(t, '返回修改');
      await click(t, '羁绊优先');
      await click(t, '预检任务');
      expect(
        api.callsTo('preview_job').last['options']['autoStrategy'],
        'bond',
      );
      expect(api.callsTo('start_job'), isEmpty);
      expect(t.takeException(), isNull);
    });
  }

  testWidgets('Stage picker searches and binds the correct AP and pod budget', (
    t,
  ) async {
    final api = _Auto();
    await start(t, api);
    await click(t, '全自动周回');
    await click(t, '手动选关');
    await t.enterText(find.byType(TextField).last, '骑兵');
    await t.pumpAndSettle();
    expect(find.text(daily['name']), findsNothing);
    await click(t, grand['name']);
    expect(api.callsTo('farmStages'), hasLength(1));
    expect(find.textContaining('冠位本默认羁绊优先'), findsOneWidget);
    final bond = find.widgetWithText(ChoiceChip, '羁绊优先');
    expect(t.widget<ChoiceChip>(bond).selected, isTrue);
    await click(t, '效率优先');
    await click(t, '3');
    expect(find.text('40 AP × 3 场 = 120 AP'), findsOneWidget);
    await t.enterText(podLimit, '3');
    await t.pumpAndSettle();
    await click(t, '预检任务');
    expect(api.callsTo('preview_job').single['options'], {
      'questId': 94149831,
      'phase': 1,
      'autoStrategy': 'speed',
      'maxAP': 120,
      'count': 3,
      'maxStormPods': 3,
      'rotation': 'reserve',
    });
    await click(t, '返回修改');
    await click(t, '输入 ID');
    await t.enterText(find.byKey(const ValueKey('关卡 ID')), '94061640');
    await t.pumpAndSettle();
    await click(t, '通用挂机');
    await click(t, '预检任务');
    final options = api.callsTo('preview_job').last['options'] as Json;
    expect(options['questId'], 94061640);
    expect(options, isNot(contains('phase')));
    expect(options, isNot(contains('maxStormPods')));
  });

  testWidgets('Reselecting a grand stage clears the visible pod approval', (
    t,
  ) async {
    final api = _Auto();
    await start(t, api);
    await click(t, '全自动周回');
    await click(t, '手动选关');
    await click(t, grand['name']);
    await t.enterText(podLimit, '3');
    await t.pumpAndSettle();
    expect(t.widget<TextField>(podLimit).controller!.text, '3');
    await click(t, '手动选关');
    await t.tap(find.widgetWithText(ListTile, grand['name']));
    await t.pumpAndSettle();
    final w = t.widget<AutoFarm>(find.byType(AutoFarm)).workspace;
    expect(w.draft.autoFarm.pods, '0');
    expect(t.widget<TextField>(podLimit).controller!.text, '0');
  });

  testWidgets(
    'Reading again clears stale IDs and unsupported events offer ordinary handoff',
    (t) async {
      final api = _Auto();
      await start(t, api);
      await click(t, '全自动周回');
      api.recognized = {'status': 'unknown', 'screen': 'support'};
      await t.tap(find.byTooltip('重新识别当前关卡'));
      await t.pumpAndSettle();
      await click(t, '预检任务');
      expect(api.callsTo('preview_job'), isEmpty);
      api.recognized = current;
      await t.ensureVisible(find.byTooltip('重新识别当前关卡'));
      await t.pumpAndSettle();
      await t.tap(find.byTooltip('重新识别当前关卡'));
      await t.pumpAndSettle();
      expect(find.textContaining('此活动本无法自动导航'), findsOneWidget);
      expect(find.textContaining('活动加成礼装'), findsOneWidget);
      expect(find.text('按此关卡自动配队'), findsOneWidget);
      expect(find.text('预检任务'), findsNothing);
      await click(t, '转到普通周回 · 当前关卡');
      expect(find.byType(AutoFarm), findsNothing);
      expect(find.text('预检任务'), findsOneWidget);
      expect(api.callsTo('preview_job'), isEmpty);
    },
  );

  testWidgets('JP hides auto farming', (t) async {
    await start(t, _Auto()..jp = true);
    expect(find.text('全自动周回'), findsNothing);
  });
  for (final restore in [false, true]) {
    testWidgets(
      'Event handoff asks before restoring ordinary refills ($restore)',
      (t) async {
        final api = _Auto();
        await start(t, api);
        await click(t, '10');
        await click(t, '金苹果');
        api.recognized = current;
        await click(t, '全自动周回');
        await click(t, '转到普通周回 · 当前关卡');
        expect(find.textContaining('最多 10 场  ·  金苹果'), findsOneWidget);
        await click(t, '取消');
        expect(find.byType(AutoFarm), findsOneWidget);
        await click(t, '转到普通周回 · 当前关卡');
        await click(t, restore ? '沿用暂存并核对' : '重新设置 · 1 场 · 仅自然 AP');
        expect(api.callsTo('preview_job'), isEmpty);
        await click(t, '预检任务');
        final step = api
            .callsTo('preview_job')
            .single['options']['tasks']
            .single;
        expect(step['options']['原生自动战斗次数'], restore ? 10 : 1);
        expect(step['options']['吃苹果'], restore ? 'gold' : 'none');
        expect(api.callsTo('start_job'), isEmpty);
      },
    );
  }

  testWidgets('Two handoff taps before the next frame only open one sheet', (
    t,
  ) async {
    final api = _Auto()..recognized = current;
    await start(t, api);
    await click(t, '金苹果');
    await click(t, '全自动周回');
    final transfer = t.widget<AutoFarm>(find.byType(AutoFarm)).onCurrent!;
    transfer();
    transfer();
    await t.pumpAndSettle();
    await click(t, '取消');
    expect(find.text('切换到普通周回'), findsNothing);
    expect(find.byType(AutoFarm), findsOneWidget);
    expect(api.callsTo('preview_job'), isEmpty);
  });

  for (final mode in ['custom', 'limited', 'missing']) {
    testWidgets('Event handoff resolves untouched refill priorities ($mode)', (
      t,
    ) async {
      final api = _Auto()..recognized = current;
      final limited = mode == 'limited';
      const group = '本次苹果使用上限';
      const order = ['silver', 'blue', 'copper', 'gold'];
      final fields = api.menu.fields;
      fields['吃苹果']!['cases'].add({
        'name': limited ? 'limited' : 'custom',
        'label': limited ? '按使用上限补体' : '自定义顺序',
        'option': [if (limited) group, for (var i = 1; i <= 4; i++) '苹果优先级$i'],
      });
      for (var i = 1; i <= 4; i++) {
        fields['苹果优先级$i'] = {
          'default': order[i - 1],
          'cases': [
            for (final key in order) {'name': key},
          ],
        };
      }
      fields[group] = {
        'type': 'input',
        'default': {for (final key in order) 'limit_$key': '0'},
        'cases': [
          for (final key in order)
            {'name': 'limit_$key', 'label': '额度$key', 'pipeline_type': 'int'},
        ],
      };
      await start(t, api, 360);
      await click(t, limited ? '按使用上限补体' : '自定义顺序');
      if (limited) {
        final gold = find.byWidgetPredicate(
          (w) => w is TextField && w.decoration?.labelText == '额度gold',
        );
        await t.ensureVisible(gold);
        await t.enterText(gold, '4');
      }
      await click(t, '全自动周回');
      if (mode == 'missing') fields['苹果优先级2']!['default'] = null;
      await click(t, '转到普通周回 · 当前关卡');
      expect(find.textContaining('不用苹果'), findsNothing);
      expect(api.callsTo('preview_job'), isEmpty);
      if (mode == 'missing') {
        expect(find.textContaining('暂存设置未能完整解析'), findsOneWidget);
        await click(t, '取消');
        expect(find.byType(AutoFarm), findsOneWidget);
        return;
      }
      final expected = limited ? '金苹果最多 4 个' : '银苹果 → 蓝苹果 → 铜苹果 → 金苹果';
      expect(find.textContaining('最多 1 场  ·  $expected'), findsOneWidget);
      await click(t, '沿用暂存并核对');
      await click(t, '预检任务');
      final step = api.callsTo('preview_job').single['options']['tasks'].single;
      expect(step['options']['吃苹果'], mode);
      expect(step['options'], isNot(contains('苹果优先级1')));
      if (limited) expect(step['options'][group]['limit_gold'], '4');
      expect(api.callsTo('start_job'), isEmpty);
    });
  }

  testWidgets(
    'Arabian Peninsula keeps its quest, AP and pod limit when the party page opens',
    (t) async {
      final api = _Auto()
        ..recognized = {
          ...current,
          'kind': 'free',
          'warId': 401,
          'questId': 94137201,
          'phase': 1,
          'name': '赏金猎人数光年',
          'detail': '白纸化地球 · 阿拉伯半岛',
          'stormPods': 1,
          'screenLimits': <String, dynamic>{
            'apMax': 150,
            'apCurrent': 150,
            'apCost': 40,
            'podsCurrent': 7,
            'podsCost': 1,
          },
        };
      await start(t, api, 360);
      await click(t, '全自动周回');
      expect(find.textContaining('当前 AP 150/150'), findsOneWidget);
      expect(find.textContaining('当前 AP 可刷 3 场'), findsOneWidget);
      expect(find.text('按此关卡自动配队'), findsNothing);
      await t.enterText(find.byKey(const ValueKey('run-target')), '3');
      await t.pumpAndSettle();
      expect(find.text('40 AP × 3 场 = 120 AP'), findsOneWidget);
      await click(t, '上限设为 3 个');
      api.recognized = {
        'status': 'unknown',
        'screen': 'formation',
        'instance': 'mumu0',
        'screenLimits': <String, dynamic>{'costUsed': 91, 'costMax': 113},
      };
      t.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await t.pumpAndSettle();
      expect(find.textContaining('COST 113 · 编队页'), findsOneWidget);
      await click(t, '读取 AP / COST');
      expect(find.text('赏金猎人数光年'), findsOneWidget);
      expect(find.textContaining('持有 7 个'), findsOneWidget);
      await click(t, '预检任务');
      final options = api.callsTo('preview_job').single['options'];
      expect(options['questId'], 94137201);
      expect(options['maxAP'], 120);
      expect(options['maxStormPods'], 3);
      expect(options, isNot(contains('costLimit')));
    },
  );

  testWidgets('Daily only supports native and an AP shortfall blocks preview', (
    t,
  ) async {
    final api = _Auto()..recognized = {...current, ...daily};
    await start(t, api);
    await click(t, '全自动周回');
    expect(
      t.widget<ChoiceChip>(find.widgetWithText(ChoiceChip, '效率优先')).onSelected,
      isNull,
    );
    await click(t, '3');
    expect(find.text('40 AP × 3 场 = 120 AP'), findsOneWidget);
    await click(t, '自定上限');
    final cap = find.byWidgetPredicate(
      (w) => w is TextField && w.decoration?.labelText == '自然 AP 上限',
    );
    await t.enterText(cap, '40');
    await t.pumpAndSettle();
    expect(find.textContaining('还差 80 AP'), findsOneWidget);
    await click(t, '预检任务');
    expect(api.callsTo('preview_job'), isEmpty);
    await click(t, '恢复自动');
    await click(t, '预检任务');
    expect(api.callsTo('preview_job').single['options']['maxAP'], 120);
    expect(
      api.callsTo('preview_job').single['options']['autoStrategy'],
      'native',
    );
  });

  testWidgets(
    'Rotation accepts chapter and stage terms and binds the repeat phase',
    (t) async {
      final api = _Auto();
      await start(t, api);
      await click(t, '满绊轮换');
      await click(t, '手动选关');
      expect(find.text(daily['name']), findsNothing);
      await t.enterText(find.byType(TextField).last, '冬木 爆炸');
      await t.pumpAndSettle();
      expect(find.text(grand['name']), findsNothing);
      await click(t, free['name']);
      expect(find.textContaining('第 3 小节'), findsOneWidget);
      await click(t, '预检任务');
      final options = api.callsTo('preview_job').single['options'];
      expect(options['questId'], free['questId']);
      expect(options['phase'], 3);
      expect(options, isNot(contains('autoStrategy')));
    },
  );

  testWidgets('Team search uses the same picker and clears stale fields', (
    t,
  ) async {
    final api = _Auto();
    await start(t, api);
    await click(t, '编队工坊');
    await click(t, '组队助手');
    await click(t, '自动配队');
    await click(t, '手动选关');
    await t.tap(find.widgetWithText(ListTile, free['name']));
    await t.pumpAndSettle();
    expect(find.textContaining('第 3 小节'), findsOneWidget);
    await click(t, '搜索队伍');
    final search = api.callsTo('farm_search').single;
    expect(search['questId'], free['questId']);
    expect(search['phase'], 3);
    expect(api.callsTo('start_job'), isEmpty);
  });

  for (final path in ['个人 BOX', 'BOX 管理', '不可用关卡']) {
    testWidgets('Growth recommendation to unapproved draft via $path', (
      t,
    ) async {
      final api = _Auto()
        ..recommendation = path == '不可用关卡' ? 1234 : free['questId'];
      await start(t, api);
      await click(t, '个人 BOX');
      if (path == 'BOX 管理') await click(t, 'BOX 管理');
      await t.tap(find.text('养成规划').last);
      await t.pumpAndSettle();
      await click(t, '刷本建议');
      await click(t, '带入全自动周回');
      if (path == '不可用关卡') {
        expect(find.textContaining('原任务未更改'), findsOneWidget);
        expect(find.text('确认带入草稿'), findsNothing);
      } else {
        await click(t, '确认带入草稿');
        expect(find.byType(AutoFarm), findsOneWidget);
        expect(find.text(free['name']), findsOneWidget);
        expect(find.text('4 AP × 32 场 = 128 AP'), findsOneWidget);
        expect(api.callsTo('preview_job'), isEmpty);
        await click(t, '预检任务');
        final options = api.callsTo('preview_job').single['options'];
        expect(options['questId'], 93000002);
        expect(options['count'], 32);
        expect(options['maxAP'], 128);
        expect(options, isNot(contains('limits')));
      }
      expect(api.callsTo('start_job'), isEmpty);
    });
  }
  test('Scope changes invalidate a growth handoff and AP shortfalls cannot be sent', () {
    final w = Workspace(_Auto(), true, {'layer': 'cn', 'instance': 'one'});
    final suggestion = (stage: free, count: 20, scope: w.draftScope);
    w.inventory = {
      'account': {'tag': 'two'},
    };
    expect(w.applyFarmSuggestion(suggestion), false);
    expect(w.draft.task, Task.battle);
    w.draft.task = Task.autoFarm;
    w.draft.autoFarm.chooseStage(free);
    w.draft.count = 20;
    expect(w.quickRequest()['options']['maxAP'], 80);
    w.draft.budget = '40';
    expect(w.quickRequest, throwsFormatException);
  });
}
