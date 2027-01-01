import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/monitor.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:maafgo_enhanced/widgets.dart';

class _Api implements Gateway {
  final calls = <(String, Json)>[];
  bool mismatch = false;
  bool failedRead = false;
  Json state = {};
  final Json frame = {
    'observedAt': 1768800450,
    'samplingMs': 38,
    'hud': {
      'wave': 1,
      'totalWaves': 3,
      'turn': 1,
      'criticalStars': 0,
      'targetSlot': 4,
      'servants': [
        {
          'slot': 2,
          'hp': 12345,
          'npPercent': 0,
          'skills': [
            {'index': 1, 'available': true},
            {'index': 3, 'available': false, 'cooldown': 2},
          ],
        },
        {'slot': 1, 'hp': 345, 'npPercent': 189},
      ],
      'enemies': [
        {'slot': 4, 'targeted': true, 'hp': 72000},
        {'slot': 2, 'hp': 5666},
      ],
      'masterSkills': [
        {'index': 1, 'available': false, 'cooldown': 3},
      ],
    },
    'identity': {
      'members': [
        {'currentSlot': 2, 'servantId': '100100', 'isSupport': true},
        {'currentSlot': 1, 'servantId': '100100', 'isSupport': false},
      ],
    },
    'icons': {
      'servants': [
        {
          'slot': 2,
          'statuses': [
            {'name': 'attack_up', 'stacks': 2, 'remainingTurns': 3},
          ],
        },
      ],
      'enemies': [
        {
          'slot': 4,
          'charge': {'current': 0, 'maximum': 5},
          'breakBars': {'visible': 1},
        },
      ],
    },
    'state': {
      'scene': 'command_selection',
      'cards': [
        {
          'color': 'A',
          'ui_slot': 1,
          'owner_slot': 1,
          'crit_percent': 50,
          'can_attack': true,
        },
        {'color': 'B', 'ui_slot': 2, 'owner_slot': 2, 'can_attack': false},
      ],
      'np_cards': [
        {'servant_slot': 2, 'available': false},
      ],
    },
  };
  final Json latest = {
    'kind': 'battle',
    'project': '试验周回.json',
    'requested': 4,
    'completed': 1,
    'status': 'stopped',
    'runId': 'run-1',
    'startedAt': 1768800450,
    'endedAt': 1768800460,
    'dropGoals': {'道具': 5},
    'progress': {
      'completed': 1,
      'drops': {'道具': 1},
    },
  };
  @override
  Future<Json> call(String method, Json args) async {
    calls.add((method, args));
    switch (method) {
      case 'battle_state':
        if (failedRead) throw const FormatException('模拟读取失败');
        return {
          'available': true,
          'stale': true,
          'status': 'stopped',
          'sample': frame,
          'runId': 'run-1',
          ...state,
        };
      case 'capture_battle':
        return {
          'source': 'single_frame',
          'sample': frame,
          if (args['runId'] != null) 'recovery': {'restored': true},
        };
      case 'status_templates':
        return {
          'templates': ['模板 A'],
          'builtins': ['attack_up'],
          'ignored': [],
          'profiles': [],
        };
      case 'job_history':
        if (args['request_id'] != null) {
          return {'runId': 'run-1', 'status': 'completed'};
        }
        if (args['runId'] != null) return {...latest, 'runId': args['runId']};
        return {
          'runs': [
            latest,
            {...latest, 'runId': 'old', 'project': '旧方案.json'},
          ],
          'tickets': [
            {
              'request_id': 'req-1',
              'ticketId': 'tick-1',
              'runId': 'run-1',
              'kind': 'battle',
              'status': 'unconfirmed',
            },
          ],
        };
      case 'preview_recovery':
        return {
          'recoveryFrom': mismatch ? 'wrong' : 'run-1',
          'instance': 'a',
          'confirmedCompleted': args['confirmedCompleted'],
          'kind': 'battle',
          'name': latest['project'],
          'count': 4 - args['confirmedCompleted'],
          'planId': 'one-shot',
          'options': {'count': 4 - args['confirmedCompleted']},
        };
      case 'estimate_damage':
        return {
          'npName': '模拟宝具',
          'level': 90,
          'atk': 12000,
          'multiplierPercent': 300,
          'results': [
            {
              'hp': 3000,
              'min': 2400,
              'max': 3400,
              'standard': 2950,
              'average': 2896,
              'currentBar': 'possible',
              'kill': 'possible',
            },
          ],
        };
      case 'search':
        return {
          'results': [
            {'key': 'main:1', 'name': '自由关卡', 'detail': '自由关卡第 1 节'},
          ],
        };
      case 'get_quest':
        return {
          'key': 'main:1',
          'region': 'JP',
          'questId': 123,
          'phase': 1,
          'regionNote': '模拟日服数据',
          'waves': [
            {
              'wave': 2,
              'enemies': [
                {
                  'enemy': 4,
                  'class': 'caster',
                  'name': '模拟敌人',
                  'attribute': 'earth',
                  'hp': 3000,
                },
              ],
            },
          ],
        };
      default:
        throw StateError('unexpected method $method');
    }
  }

  @override
  Future<Json> catalog(Json device) async => {
    'defaults': {
      'newBattle': {'team': {}, 'actions': []},
    },
    'servants': [
      {
        'id': 100100,
        'name': '模拟剑士',
        'cards': [1, 1, 2, 2, 3],
        'rarity': 5,
        'className': '剑阶',
        'owned': true,
      },
    ],
    'equips': [],
    'mysticCodes': [],
  };
  @override
  Future<void> close() async {}
  @override
  String? portrait(int id, bool equip) => null;
}

Future<void> _click(WidgetTester t, String title) async {
  final target = find.text(title).last;
  await t.ensureVisible(target);
  await t.pumpAndSettle();
  await t.tap(target);
  await t.pumpAndSettle();
}

Future<void> _enter(WidgetTester t, String label, String value) async {
  final target = find
      .byWidgetPredicate(
        (w) => w is TextField && w.decoration?.labelText == label,
      )
      .last;
  await t.ensureVisible(target);
  await t.pumpAndSettle();
  await t.enterText(target, value);
  await t.pumpAndSettle();
}

void main() {
  late _Api api;
  late Workspace workspace;
  final submissions = <(Json, Json)>[];
  setUp(() {
    submissions.clear();
    api = _Api();
    workspace = Workspace(api, true, {
      'instance': 'a',
      'status': 'idle',
      'layer': 'cn',
    });
    workspace.directory = {
      'estimate_damage': {
        'inputSchema': {
          'properties': {
            'targets': {
              'anyOf': [
                {
                  'type': 'array',
                  'items': {
                    'properties': {
                      'class': {
                        'enum': ['eventOnly'],
                      },
                      'attribute': {
                        'enum': ['earth'],
                      },
                    },
                  },
                },
              ],
            },
          },
        },
      },
    };
  });
  Future<void> start(
    WidgetTester t, {
    bool history = false,
    double width = 900,
  }) async {
    t.view.devicePixelRatio = 1;
    t.view.physicalSize = Size(width, 820);
    addTearDown(t.view.reset);
    Future<void> confirm(Json request, Json plan) async {
      submissions.add((request, plan));
    }

    await t.pumpWidget(
      MaterialApp(
        theme: consoleTheme(),
        home: Scaffold(
          body: Padding(
            padding: const EdgeInsets.all(14),
            child: history
                ? HistoryPage(workspace, confirm: confirm)
                : MonitorPage(workspace, confirm: confirm),
          ),
        ),
      ),
    );
    await t.pumpAndSettle();
  }

  testWidgets(
    'A failed poll keeps the last sample as history until a fresh read',
    (t) async {
      workspace.device.addAll({'status': 'running', 'runId': 'run-1'});
      api.state = {
        'status': 'running',
        'stale': false,
        'latest': true,
        'ageSeconds': 1,
      };
      await start(t);
      api.failedRead = true;
      await t.pump(const Duration(seconds: 3));
      await t.pump();
      expect(find.textContaining('刷新失败'), findsOneWidget);
      expect(find.text('历史采样'), findsOneWidget);
      expect(find.text('HP  12345'), findsOneWidget);
      api.failedRead = false;
      await t.pump(const Duration(seconds: 3));
      await t.pump();
      expect(find.text('最新采样'), findsOneWidget);
      await _click(t, '任务中自动刷新');
      workspace.progress = {
        'runId': 'run-1',
        'progress': {'observedAt': 1768800451},
      };
      await t.pump(const Duration(seconds: 1));
      expect(find.textContaining('任务已有更新的采样'), findsOneWidget);
      expect(find.text('历史采样'), findsOneWidget);
      expect(api.calls.every((call) => call.$1 == 'battle_state'), isTrue);
    },
  );

  for (final width in [360.0, 1080.0]) {
    testWidgets('Paused sampling ages locally and tracks the task at $width', (
      t,
    ) async {
      workspace.device.addAll({'status': 'running', 'runId': 'run-1'});
      api.state = {
        'status': 'running',
        'stale': false,
        'latest': true,
        'ageSeconds': 8.5,
      };
      await start(t, width: width);
      expect(find.text('最新采样'), findsOneWidget);
      await _click(t, '任务中自动刷新');
      expect(find.text('已暂停刷新'), findsOneWidget);
      expect(find.text('最新采样'), findsNothing);
      await t.pump(const Duration(seconds: 4));
      expect(find.text('历史采样'), findsOneWidget);
      expect(find.textContaining('已超过有效期'), findsOneWidget);
      expect(find.text('12.5 秒'), findsOneWidget);
      expect(api.calls, hasLength(1));
      api.state['ageSeconds'] = 0;
      await t.ensureVisible(find.byTooltip('刷新任务采样'));
      await t.pumpAndSettle();
      await t.tap(find.byTooltip('刷新任务采样'));
      await t.pumpAndSettle();
      expect(find.text('已暂停刷新'), findsOneWidget);
      expect(find.textContaining('已超过有效期'), findsNothing);
      workspace.device['status'] = 'completed';
      await t.pump(const Duration(seconds: 1));
      expect(find.textContaining('任务已结束'), findsOneWidget);
      workspace.device.addAll({'status': 'running', 'runId': 'run-2'});
      await t.pump(const Duration(seconds: 2));
      expect(find.textContaining('任务已切换'), findsOneWidget);
      expect(find.text('历史采样'), findsOneWidget);
      expect(find.text('HP  12345'), findsOneWidget);
      expect(api.calls, hasLength(2));
      api.state['runId'] = 'run-2';
      await _click(t, '任务中自动刷新');
      expect(find.text('最新采样'), findsOneWidget);
      expect(find.textContaining('已暂停刷新'), findsNothing);
      api.state['stale'] = true;
      await t.pump(const Duration(seconds: 3));
      await t.pump();
      expect(find.text('历史采样'), findsOneWidget);
      expect(api.calls.every((call) => call.$1 == 'battle_state'), isTrue);
      expect(t.takeException(), isNull);
    });
    testWidgets(
      'Existing samples keep slot numbers and zero values at $width',
      (t) async {
        await start(t, width: width);
        expect(find.text('2 · 模拟剑士'), findsOneWidget);
        expect(find.text('HP  12345'), findsOneWidget);
        expect(find.text('NP  0%'), findsOneWidget);
        expect(find.text('目标'), findsOneWidget);
        expect(find.textContaining('充能  0 / 5'), findsOneWidget);
        expect(find.textContaining('攻击提升图标 ×2'), findsOneWidget);
        expect(find.text('历史采样'), findsOneWidget);
        expect(api.calls.single.$1, 'battle_state');
        await _click(t, '战斗主界面');
        expect(api.calls.last.$2, {
          'instance': 'a',
          'scene': 'main_battle',
          'maxAgeSeconds': 10,
        });
        await _click(t, '单帧识别');
        expect(api.calls.where((c) => c.$1 == 'capture_battle'), isEmpty);
        await _click(t, '取消');
        await _click(t, '单帧识别');
        await _click(t, '确认采集');
        expect(api.calls.where((c) => c.$1 == 'capture_battle').single.$2, {
          'instance': 'a',
        });
        await _click(t, '状态模板');
        expect(find.text('模板 A'), findsOneWidget);
        expect(t.takeException(), isNull);
      },
    );
  }
  testWidgets(
    'Live storm counters preserve zero, unknown stock and pending amounts',
    (t) async {
      workspace.device['status'] = 'running';
      workspace.progress = {
        'stormPodExchange': 30,
        'requested': 39,
        'progress': {
          'completed': 7,
          'stormPodsBought': 0,
          'manaPrismsSpent': 0,
          'stormPodsRemaining': null,
          'stormShopRemaining': 12,
          'stormPending': 5,
        },
      };
      await start(t, width: 360);
      expect(find.textContaining('已完成 7 场 · 上限 39 场'), findsOneWidget);
      expect(find.textContaining('已确认兑换 0 个（上限 30 个）'), findsOneWidget);
      expect(find.textContaining('已消耗 0 绿方块'), findsOneWidget);
      expect(find.textContaining('风暴罐库存 未知 · 商店余量 12 个'), findsOneWidget);
      expect(find.textContaining('5 个风暴罐兑换结果待核实，请勿重试'), findsOneWidget);
      expect(api.calls.every((call) => call.$1 == 'battle_state'), isTrue);
      expect(t.takeException(), isNull);
    },
  );
  testWidgets(
    'A stopped storm exchange cannot resume, including a record without a receipt',
    (t) async {
      api.latest['stormPodExchange'] = 30;
      await start(t, history: true, width: 360);
      await _click(t, '试验周回');
      expect(find.text('核对剩余周回'), findsNothing);
      expect(find.text('自动清罐任务不支持续跑。'), findsOneWidget);
      await t.tap(find.byType(CloseButton).last);
      await t.pumpAndSettle();
      api.latest['progress'] = {
        'completed': 2,
        'stormPodsBought': 1,
        'manaPrismsSpent': 10,
        'stormPodsRemaining': 0,
        'stormShopRemaining': null,
        'stormPending': 3,
        'stopReason': 'storm_exchange_unconfirmed',
      };
      await _click(t, '试验周回');
      expect(find.textContaining('3 个风暴罐兑换结果待核实，请勿重试'), findsWidgets);
      expect(find.textContaining('已确认兑换 1 个（上限 30 个）'), findsOneWidget);
      expect(find.textContaining('已消耗 10 绿方块'), findsOneWidget);
      expect(find.textContaining('风暴罐库存 0 个 · 商店余量 未知'), findsOneWidget);
      expect(find.text('核对剩余周回'), findsNothing);
      expect(api.calls.every((call) => call.$1 == 'job_history'), isTrue);
      expect(t.takeException(), isNull);
    },
  );
  testWidgets(
    'Recent runs accept flattened summaries and explain every storm stop',
    (t) async {
      for (final (reason, label) in [
        ('storm_depleted', '商店已售罄'),
        ('storm_limit', '兑换上限'),
        ('storm_prisms_low', '绿方块不足'),
        ('storm_ap_low', 'AP 不足'),
        ('storm_check_failed', '风暴罐核验失败'),
        ('storm_exchange_unconfirmed', '请勿重试'),
      ]) {
        final row = {
          'kind': 'battle',
          'project': '冠位方案.json',
          'requested': 29,
          'completed': 6,
          'status': 'stopped',
          'stormPodExchange': 20,
          'stormPodsBought': 4,
          'manaPrismsSpent': 40,
          'stormPodsRemaining': 0,
          'stormShopRemaining': 0,
          'stormPending': 0,
          'stopReason': reason,
        };
        await t.pumpWidget(MaterialApp(home: Scaffold(body: RunTile(row))));
        await t.pumpAndSettle();
        expect(find.textContaining('已完成 6 场 · 上限 29 场'), findsOneWidget);
        expect(find.textContaining(label), findsOneWidget);
        await _click(t, '冠位方案');
        expect(find.textContaining('已确认兑换 4 个'), findsOneWidget);
        expect(find.textContaining('已消耗 40 绿方块'), findsOneWidget);
        expect(find.textContaining('风暴罐库存 0 个 · 商店余量 0 个'), findsOneWidget);
        await _click(t, '关闭');
        expect(t.takeException(), isNull);
      }
    },
  );
  testWidgets(
    'Running monitor polls only existing samples and never captures',
    (t) async {
      workspace.device['status'] = 'running';
      await start(t);
      await t.pump(const Duration(seconds: 4));
      await t.pumpAndSettle();
      expect(api.calls.length, greaterThan(1));
      expect(api.calls.every((c) => c.$1 == 'battle_state'), isTrue);
      await _click(t, '单帧识别');
      expect(find.text('确认采集'), findsNothing);
      expect(api.calls.every((c) => c.$1 == 'battle_state'), isTrue);
    },
  );
  testWidgets(
    'Archived run recheck requires consent and references chosen run',
    (t) async {
      await start(t, history: true, width: 360);
      await _click(t, '试验周回');
      await _click(t, '查看战斗采样');
      expect(api.calls.last.$1, 'battle_state');
      expect(api.calls.last.$2['runId'], 'run-1');
      await _click(t, '单帧复核身份');
      expect(api.calls.last.$1, 'battle_state');
      await _click(t, '确认采集');
      expect(api.calls.last.$2, {'instance': 'a', 'runId': 'run-1'});
      expect(find.text('前排身份已核实'), findsOneWidget);
      expect(t.takeException(), isNull);
    },
  );
  testWidgets(
    'Only latest run can preview remaining work after user confirmation',
    (t) async {
      await start(t, history: true, width: 360);
      await _click(t, '旧方案');
      expect(find.text('核对剩余周回'), findsNothing);
      await t.tap(find.byType(CloseButton).last);
      await t.pumpAndSettle();
      await _click(t, '试验周回');
      await _click(t, '核对剩余周回');
      await _click(t, '预检剩余场次');
      expect(submissions, isEmpty);
      await _enter(t, '累计已完成', '2');
      await _enter(t, '累计掉落', '0');
      expect(
        t.widget<CheckboxListTile>(find.byType(CheckboxListTile)).onChanged,
        isNull,
      );
      await _enter(t, '累计掉落', '3');
      await _click(t, '我已返回同一关卡入口，并核对以上累计值');
      await _click(t, '预检剩余场次');
      expect(api.calls.last.$1, 'preview_recovery');
      expect(api.calls.last.$2, {
        'runId': 'run-1',
        'confirmedCompleted': 2,
        'confirmedDrops': {'道具': 3},
        'instance': 'a',
      });
      expect(submissions.single.$2['planId'], 'one-shot');
      expect(submissions.single.$1['options']['count'], 2);
      expect(
        api.calls.any(
          (c) => ['preview_job', 'start_job', 'enqueue_job'].contains(c.$1),
        ),
        isFalse,
      );
    },
  );
  testWidgets('Wrong recovery reference cannot reach confirmation', (t) async {
    api.mismatch = true;
    await start(t, history: true);
    await _click(t, '试验周回');
    await _click(t, '核对剩余周回');
    await _click(t, '我已返回同一关卡入口，并核对以上累计值');
    await _click(t, '预检剩余场次');
    expect(submissions, isEmpty);
    expect(find.textContaining('恢复预览与'), findsOneWidget);
  });
  testWidgets(
    'Queue tickets and most recent request are independently queryable',
    (t) async {
      workspace.lastRequestId = 'req-1';
      await start(t, history: true, width: 360);
      await _click(t, '查启动回执');
      await _click(t, '查询');
      expect(api.calls.last.$2, {'request_id': 'req-1', 'instance': 'a'});
      await t.tap(find.byType(CloseButton).last);
      await t.pumpAndSettle();
      await _click(t, '调度票据');
      await _click(t, '同关周回');
      expect(find.text('tick-1'), findsOneWidget);
      expect(t.takeException(), isNull);
    },
  );
  testWidgets(
    'Manual damage uses host class metadata, signed buffs and traits',
    (t) async {
      await start(t, width: 360);
      await _click(t, '伤害预估');
      await _click(t, '选择从者');
      await _click(t, '模拟剑士');
      await _click(t, '伤害加成与特攻');
      await _enter(t, '净攻防 %', '-12.5');
      await _enter(t, '当前 HP', '3000');
      await _enter(t, '特性名或 ID，逗号分隔，可留空', 'human, 123');
      await _click(t, '计算伤害');
      expect(api.calls.last.$1, 'estimate_damage');
      final args = api.calls.last.$2;
      expect(args['servantId'], 100100);
      expect(args['targets'][0], {
        'class': 'eventOnly',
        'attribute': 'earth',
        'traits': ['human', 123],
        'hp': 3000,
      });
      expect(args['buffs']['attack'], -12.5);
      expect(find.text('模拟宝具'), findsOneWidget);
      expect(t.takeException(), isNull);
    },
  );
  testWidgets('Public quest damage sends verified phase and enemy references', (
    t,
  ) async {
    await start(t);
    await _click(t, '伤害预估');
    await _click(t, '选择从者');
    await _click(t, '模拟剑士');
    await _click(t, '引用关卡');
    await _click(t, '查询关卡');
    await _enter(t, '关卡名或 key', '等级');
    await _click(t, '查找');
    await _click(t, '自由关卡');
    expect(find.text('模拟日服数据'), findsOneWidget);
    await _click(t, '4 · 模拟敌人');
    await _click(t, '计算伤害');
    expect(api.calls.last.$2['targets'], {
      'region': 'JP',
      'questId': 123,
      'phase': 1,
      'wave': 2,
      'enemies': [4],
    });
    expect(t.takeException(), isNull);
  });
}
