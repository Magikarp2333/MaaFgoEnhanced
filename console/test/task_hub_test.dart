import 'package:flutter_test/flutter_test.dart';
import 'package:maafgo_enhanced/configure.dart';
import 'package:maafgo_enhanced/session.dart';

import 'console_test.dart' show Agent, start, click;

class MenuAgent extends Agent {
  final tasks = <Json>[
    for (final (id, title, keys) in [
      ('日常战斗', '自由本', ['chapter', 'battle_mode']),
      ('迦勒底之门', '日常本', ['battle_mode']),
      ('芥雏子学姐连续代打', '当前关卡', ['原生自动战斗次数', '吃苹果']),
      ('挑战强化本', '自动打强化本', ['强化-挑战次数上限', '吃苹果']),
      ('自动幕间副本', '自动刷幕间', ['幕间-挑战次数上限', '吃苹果']),
      ('自动推主线（beta）', '自动推主线', ['主线-推进上限']),
      ('强化从者', '自动强化从者', <String>[]),
      ('技能升级', '强化技能', ['从者技能强化模式']),
      ('被动升级', '追加技能强化', ['从者追加技能强化模式']),
    ])
      {'name': id, 'label': title, 'options': keys},
  ];

  final fields = <String, Json>{
    'chapter': {
      'label': '章节',
      'default': '冬木',
      'cases': [
        {
          'name': '冬木',
          'option': ['冬木'],
        },
      ],
    },
    '冬木': {
      'label': '关卡',
      'default': '宅邸残迹',
      'cases': [
        {'name': '宅邸残迹'},
        {'name': '爆炸中心地'},
      ],
    },
    'battle_mode': {
      'default': 'native',
      'cases': [
        {
          'name': 'native',
          'option': ['原生自动战斗次数', '吃苹果', '原生自动战斗使用Chaldea队伍'],
        },
        {'name': 'bbc'},
      ],
    },
    for (final key in ['强化-挑战次数上限', '幕间-挑战次数上限', '原生自动战斗次数', '主线-推进上限'])
      key: {
        'type': 'input',
        'default': '999',
        'cases': [
          {
            'name': 'battle_count',
            'label': '次数',
            'pipeline_type': 'int',
            'verify': r'^[1-9][0-9]{0,2}$',
          },
        ],
      },
    '吃苹果': {
      'default': 'none',
      'cases': [
        {'name': 'none'},
        {
          'name': 'gold',
          'label': '金苹果',
          'option': ['消耗完后吃其他苹果'],
        },
        {
          'name': 'silver',
          'label': '银苹果',
          'option': ['消耗完后吃其他苹果'],
        },
        {'name': 'colorful', 'label': '彩苹果'},
      ],
    },
    for (final key in ['消耗完后吃其他苹果', '原生自动战斗使用Chaldea队伍'])
      key: {
        'default': 'No',
        'type': 'switch',
        'cases': [
          {'name': 'No'},
          {
            'name': 'Yes',
            if (key != '消耗完后吃其他苹果') 'option': ['Chaldea导入手动输入'],
          },
        ],
      },
    'Chaldea导入手动输入': {
      'default': '',
      'type': 'input',
      'cases': [
        {'name': 'chaldea_import_source'},
      ],
    },
    for (final key in ['从者技能强化模式', '从者追加技能强化模式'])
      key: {
        'default': 'all',
        'cases': [
          {'name': 'all', 'label': '升满'},
          {'name': 'custom', 'label': '指定等级'},
        ],
      },
  };
  @override
  Future<Json> call(String name, Json args) async {
    if (name != 'inspect_mxu_task') return super.call(name, args);
    final key = args['option'];
    final spec = fields[key];
    final values = key == null ? tasks : spec!['cases'] as List;
    final page = args['page'] as int;
    return {
      'instance': args['instance'],
      'mode': 'native',
      'total': values.length,
      'page': page,
      if (spec != null) 'option': <String, dynamic>{...spec, 'name': key},
      'items': values.skip((page - 1) * 50).take(50).toList(),
    };
  }
}

void main() {
  testWidgets('Native battle picks a saved team only after confirmation', (
    t,
  ) async {
    final agent = MenuAgent();
    await start(t, agent);
    await click(t, '自由本');
    await click(t, '编队与战斗设置');
    await click(t, '原生自动战斗使用Chaldea队伍');
    await click(t, '选择已保存方案');
    await click(t, '甲');
    await click(t, '取消');
    expect(find.text('选择已保存方案'), findsOneWidget);
    await click(t, '选择已保存方案');
    await click(t, '甲');
    await click(t, '确认选用');
    expect(find.text('甲.json'), findsOneWidget);
    expect(agent.log.where((e) => e.$1 == 'preview_job'), isEmpty);
    await click(t, '预检任务');
    final step = agent.log.last.$2['options']['tasks'].single;
    expect(step['options']['Chaldea导入手动输入'], '甲.json');
    expect(step['options']['吃苹果'], 'none');
    expect(agent.log.where((e) => e.$1 == 'start_job'), isEmpty);
  });

  testWidgets(
    'A native run opens directly and previews only the chosen fruit',
    (t) async {
      final agent = MenuAgent();
      await start(t, agent);
      expect(find.text('普通周回'), findsOneWidget);
      expect(find.text('彩苹果'), findsNothing);
      expect(find.text('宅邸残迹'), findsNothing);
      expect(find.textContaining('活动本也能刷'), findsOneWidget);
      await click(t, '自由本');
      await click(t, '宅邸残迹');
      await click(t, '爆炸中心地');
      await click(t, '10');
      await click(t, '金苹果');
      await click(t, '预检任务');
      final step = agent.log.last.$2['options']['tasks'].single;
      expect(step['name'], '日常战斗');
      expect(step['options']['冬木'], '爆炸中心地');
      expect(step['options']['原生自动战斗次数'], 10);
      expect(step['options']['吃苹果'], 'gold');
      expect(step['options']['消耗完后吃其他苹果'], 'No');
      expect(step['options']['battle_mode'], 'native');
      expect(agent.log.where((call) => call.$1 == 'start_job'), isEmpty);
      expect(
        repeatSummary({
          'name': step['name'],
          'options': <String, dynamic>{...step['options'], 'chapter': '冬木'},
        }),
        '冬木 / 爆炸中心地  ·  最多 10 场  ·  金苹果',
      );
      await click(t, '返回修改');
      await click(t, '消耗完后吃其他苹果');
      await click(t, '银苹果');
      expect(find.textContaining('只用银苹果'), findsOneWidget);
      await click(t, '编队与战斗设置');
      await click(t, '原生自动战斗使用Chaldea队伍');
      expect(find.textContaining('使用编队文件时只用自然 AP'), findsOneWidget);
      expect(find.text('金苹果'), findsNothing);
      await click(t, '当前关卡');
      await click(t, '预检任务');
      final next = agent.log.last.$2['options']['tasks'].single;
      expect(next['options']['吃苹果'], 'none');
      expect(next['options'], isNot(contains('消耗完后吃其他苹果')));
    },
  );

  for (final width in [360.0, 1000.0, 1320.0]) {
    testWidgets(
      'Battle and development actions fit at $width and respect validation',
      (t) async {
        final agent = MenuAgent();
        await start(t, agent, width);
        await click(t, '日常本');
        await click(t, '自动刷幕间');
        await click(t, '金苹果');
        await click(t, '预检任务');
        final step = agent.log.last.$2['options']['tasks'].single;
        expect(step['name'], '自动幕间副本');
        expect(step['options']['幕间-挑战次数上限'], 1);
        await click(t, '返回修改');
        await click(t, '自动打强化本');
        await click(t, '详细设置');
        await click(t, '预检任务');
        expect(
          agent.log.last.$2['options']['tasks'].single['options']['强化-挑战次数上限'],
          1,
        );
        await click(t, '返回修改');
        await click(t, '自动推主线');
        await click(t, '日常养成');
        expect(find.text('自动强化从者'), findsWidgets);
        await click(t, '强化技能');
        await click(t, '追加技能强化');
        await click(t, '预检任务');
        expect(find.textContaining('请明确选择强化模式'), findsWidgets);
        expect(
          agent.log.where((call) => call.$1 == 'preview_job'),
          hasLength(2),
        );
        expect(t.takeException(), isNull);
      },
    );
  }
}
