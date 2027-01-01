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
  _Auto() {
    recognized = {...current, ...free};
  }
  @override
  Future<Json> workshop(Json device, String method, Json args) async {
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
        'maxAP': 40,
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
      await click(t, '预检任务');
      expect(api.callsTo('preview_job').single, {
        'instance': 'mumu0',
        'kind': 'farm_rotate',
        'options': {
          'autoStrategy': 'native',
          'questId': 93000002,
          'phase': 3,
          'count': 1,
          'maxAP': 40,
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
    expect(find.textContaining('冠位本请选择'), findsOneWidget);
    await click(t, '效率优先');
    await click(t, '3');
    await click(t, '上限设为 120 AP');
    await t.enterText(find.byKey(const ValueKey(('pods', '94149831'))), '3');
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
}
