import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/configure.dart';
import 'package:maafgo_enhanced/jobs.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';

import 'console_test.dart' show Agent, click, start;
import 'task_hub_test.dart' show MenuAgent;

class _Dashboard extends MenuAgent implements ToolDirectory {
  final fixture = _workspace();
  @override
  Future<Map<String, Json>> toolSchemas() async => fixture.directory;
  @override
  Future<Json> call(String name, Json args) async {
    if (name == 'projects') return {'battles': fixture.projects};
    if (name == 'status') {
      return {
        'runId': 'active',
        'instance': args['instance'],
        'kind': 'battle',
        'status': 'running',
        'requested': 39,
        'stormPodExchange': 30,
        'progress': {
          'completed': 7,
          'stormPodsBought': 3,
          'manaPrismsSpent': 30,
          'stormPodsRemaining': 2,
          'stormShopRemaining': 11,
          'stormPending': 0,
        },
      };
    }
    final result = await super.call(name, args);
    if (name != 'preview_job') return result;
    final preview = _plan();
    preview['policy']['refills'] = <String, dynamic>{};
    return preview;
  }
}

class _Shop extends Agent implements WorkshopGateway {
  @override
  Future<Json> workshop(Json device, String method, Json args) async {
    expect(method, 'inspect');
    return {
      'binding': 'current',
      'policy': {
        'refills': {'copper': 2},
      },
    };
  }
}

Workspace _workspace() {
  final w = Workspace(_Shop(), true, {'instance': 'mumu0', 'layer': 'cn'});
  w.projects = [
    for (final name in ['甲.json', '乙.json'])
      {
        'name': name,
        'hash': 'v1',
        'naturalApOnly': true,
        'appleRefills': true,
        'grandStage': <String, dynamic>{'ap': 40, 'stormPods': 1},
      },
  ];
  w.draft
    ..project = '甲.json'
    ..count = 1001;
  w.directory = {
    'preview_job': {
      'inputSchema': {
        'properties': {
          'kind': {
            'enum': ['battle', 'weekly'],
          },
          'options': {
            'properties': <String, dynamic>{
              'stormPodExchange': {
                'type': 'integer',
                'minimum': 1,
                'maximum': 40,
              },
              'maxStormPods': {'type': 'integer', 'default': 0},
            },
            'x-job-forms': {
              'battle': {
                'project': 'required',
                'fields': ['maxStormPods', 'stormPodExchange'],
              },
            },
          },
        },
      },
    },
  };
  setQuickStormLimit(w, 7);
  return w;
}

Json _plan([int limit = 30]) => {
  'instance': 'mumu0',
  'kind': 'battle',
  'name': '甲.json',
  'hash': 'v1',
  'count': 9 + limit,
  'policy': {
    'stormPodsRequired': 9 + limit,
    'stormPodExchange': limit,
    'maxStormPods': 9 + limit,
    'maxManaPrisms': 10 * limit,
    'apRequired': 40 * (9 + limit),
    'refills': {'copper': 1},
  },
  'effects': '从目标助战页开始',
  'planId': 'ticket',
  'blockers': [],
  'canStart': true,
};

void main() {
  late Workspace w;
  setUp(() => w = _workspace());

  testWidgets(
    'The running dashboard distinguishes a run ceiling from a target',
    (t) async {
      final api = _Dashboard()..busy = true;
      await start(t, api, 360);
      expect(find.textContaining('已完成 7 场 · 上限 39 场'), findsOneWidget);
      expect(find.textContaining('已消耗 30 绿方块'), findsOneWidget);
      expect(find.textContaining('风暴罐库存 2 个 · 商店余量 11 个'), findsOneWidget);
      expect(find.textContaining('7 / 39'), findsNothing);
      expect(t.takeException(), isNull);
    },
  );

  testWidgets(
    'Task centre clears exchange on navigation and after a confirmed run',
    (t) async {
      final api = _Dashboard();
      await start(t, api);
      await click(t, '已存方案');
      expect(find.text('自动清空风暴罐'), findsNothing);
      await click(t, '选择方案');
      await click(t, '甲');
      await click(t, '确认选用');
      await click(t, '上限设为 1 个');
      for (final (away, back) in [
        ('当前关卡', '已存方案'),
        ('方案库', '任务中心'),
        ('MuMu-1', 'MuMu-0'),
      ]) {
        await click(t, '自动清空风暴罐');
        await click(t, away);
        await click(t, back);
        expect(find.text('本批风暴罐上限 1 个'), findsOneWidget);
        expect(find.byKey(const ValueKey('storm-pod-exchange')), findsNothing);
      }
      await click(t, '自动清空风暴罐');
      await click(t, '预检任务');
      final request = api.log.lastWhere((e) => e.$1 == 'preview_job').$2;
      expect(request['options']['stormPodExchange'], 30);
      expect(request['options']['count'], 39);
      expect(request['options']['maxStormPods'], 39);
      expect(find.textContaining('最多 39 场'), findsWidgets);
      expect(find.textContaining('300 绿方块'), findsWidgets);
      expect(api.log.where((e) => e.$1 == 'start_job'), isEmpty);
      await click(t, '确认启动');
      expect(api.log.where((e) => e.$1 == 'start_job'), hasLength(1));
      expect(find.byKey(const ValueKey('storm-pod-exchange')), findsNothing);
      expect(find.text('本批风暴罐上限 1 个'), findsOneWidget);
      expect(t.takeException(), isNull);
    },
  );

  test('The shop requires a current CN plan, one pod per run and a compatible backend', () {
    expect(w.canExchange, isTrue);
    for (final change in <void Function()>[
      () => w.device['layer'] = 'jp',
      () => w.selected!['grandStage']['stormPods'] = 0,
      () => w.selected!.remove('grandStage'),
      () => w.selected!.remove('hash'),
      () => w.draft.task = Task.formation,
      () => JobDirectory(w).definitions.remove('stormPodExchange'),
    ]) {
      w = _workspace();
      change();
      w.enableExchange();
      expect(w.canExchange, isFalse);
      expect(w.exchange, isNull);
    }
  });

  test(
    'Switching task, plan, version, account or device revokes the approval',
    () {
      for (final change in <void Function()>[
        () => w.draft
          ..task = Task.story
          ..task = Task.battle,
        () => w.draft
          ..project = '乙.json'
          ..project = '甲.json',
        () => w.selected!['hash'] = 'v2',
        () => w.device['instance'] = 'mumu1',
        () => w.inventory['account'] = {'tag': 'other'},
        () => w.resetInputs(),
      ]) {
        w = _workspace()..enableExchange();
        expect(w.exchange, isNotNull);
        change();
        expect(w.exchange, isNull);
      }
    },
  );

  test(
    'Advanced, quick and unrelated jobs never inherit a shop grant from forms',
    () {
      for (final kind in ['battle', 'weekly']) {
        for (final quick in [false, true]) {
          final schema = JobDirectory(w).schema(kind, quick: quick);
          expect(schema['properties'], isNot(contains('stormPodExchange')));
        }
        final injected = {'stormPodExchange': 40};
        w.forms[w.formKey(kind, quick: true)] = injected;
        w.draft.task = kind == 'battle' ? Task.battle : Task.weekly;
        expect(
          w.quickRequest()['options'],
          isNot(contains('stormPodExchange')),
        );
        final job = jobRequest(w, kind, injected, project: w.selected);
        expect(job['options'], isNot(contains('stormPodExchange')));
      }
    },
  );

  test(
    'Only immediate submission is allowed and consumes the approval once',
    () async {
      w.enableExchange();
      final preview = _plan();
      await expectLater(w.submit(preview, true), throwsFormatException);
      expect((w.api as _Shop).log, isEmpty);
      await w.submit(preview, false);
      expect(w.exchange, isNull);
      expect(w.quickRequest()['options']['count'], 999);
      expect(w.quickRequest()['options']['maxStormPods'], 7);
      expect(w.draft.target.text, '1001');
      await expectLater(w.submit(preview, false), throwsFormatException);
      expect((w.api as _Shop).log.single.$1, 'start_job');
    },
  );

  testWidgets(
    'One-time input replaces the ordinary controls without changing their values',
    (t) async {
      Json? request;
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: SizedBox(
                width: 300,
                child: Configure(w, () => request = w.quickRequest()),
              ),
            ),
          ),
        ),
      );
      final field = find.byKey(const ValueKey('storm-pod-exchange'));
      expect(field, findsNothing);
      expect(find.text('本批风暴罐上限 7 个'), findsOneWidget);
      await click(t, '自动清空风暴罐');
      expect(find.byKey(const ValueKey('run-target')), findsNothing);
      expect(find.text('本批风暴罐上限 7 个'), findsNothing);
      expect(find.text('最多 39 场 · 1560 AP · 39 个风暴罐'), findsOneWidget);
      expect(find.textContaining('300 绿方块'), findsOneWidget);
      expect(find.textContaining('单次任务最多兑换 40 个'), findsOneWidget);
      expect(find.textContaining('售罄前停止'), findsOneWidget);
      expect(find.textContaining('国服终端首页'), findsOneWidget);
      expect(find.textContaining('目标助战页'), findsNothing);
      await click(t, '铜苹果');
      await click(t, '本次使用');
      for (final invalid in ['', '0', '41', '-2', '1.5', '0x10']) {
        await t.enterText(field, invalid);
        await t.pumpAndSettle();
        expect(find.text('请输入 1 至 40 的整数'), findsOneWidget);
        expect(w.quickRequest, throwsFormatException);
      }
      for (final n in [1, 40, 30]) {
        await t.enterText(field, '$n');
        await t.pumpAndSettle();
        await click(t, '预检任务');
        final options = request!['options'];
        expect(options['stormPodExchange'], n);
        if (n == 40) {
          expect(find.textContaining('400 绿方块'), findsOneWidget);
          expect(find.textContaining('售罄前停止'), findsNothing);
        }
        expect(options['count'], 9 + n);
        expect(options['maxStormPods'], 9 + n);
        expect(options['limits']['refills'], {'copper': 1});
      }
      expect(find.text('最多 39 场 · 1560 AP · 39 个风暴罐'), findsOneWidget);
      expect(find.textContaining('300 绿方块'), findsOneWidget);
      expect(find.textContaining('若商店余量超过 30 个，本批会在售罄前停止'), findsOneWidget);
      await click(t, '自动清空风暴罐');
      expect(find.text('1001'), findsOneWidget);
      expect(find.text('本批风暴罐上限 7 个'), findsOneWidget);
      expect(w.quickRequest()['options'], isNot(contains('stormPodExchange')));
      await click(t, '自动清空风暴罐');
      expect(w.exchange!.quantity, 30);
      await t.pumpWidget(const SizedBox());
      expect(w.exchange, isNull);
      expect(t.takeException(), isNull);
    },
  );

  testWidgets(
    'Preview shows ceilings, apples and start page and rejects recovery or mismatched costs',
    (t) async {
      w.enableExchange();
      w.exchange!.text = '30';
      w.setLimits(w.selected!, {
        ...safeLimits(),
        'refills': {'copper': 1},
      });
      await t.pumpWidget(const MaterialApp(home: Scaffold()));
      final ctx = t.element(find.byType(Scaffold));
      final request = w.quickRequest();
      final plan = _plan(30);
      final decision = confirmPreview(ctx, w, plan, request);
      await t.pumpAndSettle();
      expect(find.textContaining('最多 39 场'), findsOneWidget);
      expect(find.textContaining('库存用完才兑换'), findsOneWidget);
      expect(find.textContaining('300 绿方块'), findsOneWidget);
      expect(find.textContaining('本次补体  ·  铜苹果 × 1'), findsOneWidget);
      expect(find.textContaining('不跨月'), findsOneWidget);
      expect(find.textContaining('售罄前停止'), findsOneWidget);
      expect(find.textContaining('国服终端首页'), findsOneWidget);
      expect(find.textContaining('助战'), findsNothing);
      expect(find.text('确认启动'), findsOneWidget);
      expect(find.text('确认排队'), findsNothing);
      expect(find.textContaining('排队后'), findsNothing);
      await click(t, '返回修改');
      expect(await decision, isNull);
      for (final recovery in [false, true]) {
        final invalid = _plan(30);
        if (!recovery) invalid['policy']['maxManaPrisms'] = 310;
        final blocked = confirmPreview(ctx, w, invalid, {
          ...request,
          if (recovery) 'recovery': {},
        });
        await t.pumpAndSettle();
        expect(find.text('确认启动'), findsNothing);
        expect(find.text('确认排队'), findsNothing);
        expect(find.textContaining('与本次授权不符'), findsOneWidget);
        await click(t, '返回修改');
        expect(await blocked, isNull);
      }
    },
  );
}
