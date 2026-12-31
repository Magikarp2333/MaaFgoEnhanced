import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/resources.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';

import 'console_test.dart' show Agent, click;

const Json policy = {
  'refills': {'gold': 2},
  'refillReserves': {'gold': 20},
  'seals': 1,
  'flameLimits': {'3': 1},
  'flames': {'126': 12},
  'drops': {'item': 3},
  'recovery': {'layer': 'cn', 'launcher': false},
};

class _PolicyHost extends Agent implements WorkshopGateway {
  String name = '甲.json', hash = 'version', policyHash = 'initial';
  int saves = 0;
  String binding = 'current';
  Json boundPolicy = policy;
  Json? preview;

  @override
  Future<Json> call(String method, Json args) async {
    if (method != 'read_project') return super.call(method, args);
    return {
      'name': name,
      'hash': hash,
      'data': (await catalog({}))['defaults']['newBattle'],
    };
  }

  @override
  Future<Json> workshop(Json device, String method, Json args) async {
    if (method == 'previewPolicy') {
      expect(args['expectedPolicyHash'], policyHash);
      preview = args['policy'];
      return {'ready': true, 'ticket': 'checked', 'templates': []};
    }
    if (method == 'confirmPolicy') {
      expect(args, {'ticket': 'checked', 'confirm': true});
      saves++;
      return {'binding': 'current', 'name': name, 'hash': hash};
    }
    expect(method, 'inspect');
    expect(args, {'name': name, 'expectedHash': hash});
    return {
      'binding': binding,
      'policy': boundPolicy,
      'policyHash': policyHash,
      'templates': [],
    };
  }
}

Future<void> _show(WidgetTester t, Workspace w) async {
  t.view.devicePixelRatio = 1;
  t.view.physicalSize = const Size(1050, 1100);
  addTearDown(t.view.reset);
  await t.pumpWidget(
    MaterialApp(
      home: Scaffold(body: Resources(w, () {}, key: UniqueKey())),
    ),
  );
  await t.pumpAndSettle();
}

String _gold(WidgetTester t) =>
    t.widget<TextField>(find.byType(TextField).first).controller!.text;

void main() {
  test('One-run overrides can only reduce the authorized budget', () {
    expect(checkLimits(policy, safeLimits()), safeLimits());
    for (final overrides in [
      {'seals': 2},
      {
        'refills': {'gold': 3},
      },
      {
        'refills': {'colorful': 1},
      },
      {
        'flameLimits': {'4': 1},
      },
      {
        'drops': {'item': 4},
      },
    ]) {
      expect(
        () => checkLimits(policy, {...safeLimits(), ...overrides}),
        throwsFormatException,
      );
    }
    expect(
      () => checkLimits({}, {...safeLimits(), 'disableRecovery': false}),
      throwsFormatException,
    );
  });
  testWidgets(
    'Opening an authorized project never enables spending by default',
    (t) async {
      final host = _PolicyHost();
      final w = Workspace(host, true, {'instance': 'mumu0', 'layer': 'cn'});
      await w.load();
      w.draft.project = '甲.json';
      var used = false;
      t.view.devicePixelRatio = 1;
      t.view.physicalSize = const Size(360, 900);
      addTearDown(t.view.resetPhysicalSize);
      addTearDown(t.view.resetDevicePixelRatio);
      await t.pumpWidget(
        MaterialApp(home: Scaffold(body: Resources(w, () => used = true))),
      );
      await t.pumpAndSettle();
      expect(find.textContaining('已绑定当前版本'), findsOneWidget);
      expect(w.limitsFor(w.selected), isNull);
      await click(t, '带入任务中心');
      expect(used, true);
      expect(w.quickRequest()['options']['limits'], {
        ...safeLimits(),
        'drops': {},
      });
      expect(host.log.any((v) => v.$1.startsWith('start')), false);
    },
  );
  testWidgets(
    'Drafts stay separate from running limits and are scoped to one workspace and file version',
    (t) async {
      final host = _PolicyHost();
      Workspace workspace() =>
          Workspace(host, true, {'instance': 'mumu0', 'layer': 'cn'});
      final w = workspace();
      await w.load();
      w.draft.project = host.name;
      await _show(t, w);
      await t.enterText(find.byType(TextField).first, '2');
      await t.pumpAndSettle();
      expect(w.quickRequest()['options']['limits'], safeLimits());
      expect(host.saves, 0);

      final other = workspace();
      await other.load();
      other.draft.project = host.name;
      await _show(t, other);
      expect(_gold(t), isEmpty);
      for (final (name, hash) in [
        ('乙.json', 'version'),
        ('甲.json', 'v2'),
        ('甲.json', 'version'),
      ]) {
        host.name = name;
        host.hash = hash;
        w.projects = [
          {'name': name, 'hash': hash},
        ];
        w.draft.project = name;
        await _show(t, w);
        expect(_gold(t), name == '甲.json' && hash == 'version' ? '2' : '');
        expect(w.limitsFor(w.selected), isNull);
      }
      expect(find.textContaining('尚未带入任务中心'), findsOneWidget);
      await click(t, '带入任务中心');
      expect(w.limitsFor(w.selected)!['refills'], {'gold': 2});
      expect(w.transientForms, isEmpty);
      expect(host.saves, 0);
      expect(host.log.any((v) => v.$1.startsWith('start')), false);
    },
  );

  testWidgets(
    'Grand resource drafts are input only and cannot carry over other caps',
    (t) async {
      final host = _PolicyHost()
        ..boundPolicy = ({
          ...policy,
          'refills': {'gold': 2, 'colorful': 9, 'copper': 1},
        }..remove('refillReserves'));
      final w = Workspace(host, true, {'instance': 'mumu0', 'layer': 'cn'});
      await w.load();
      w.draft.project = host.name;
      await _show(t, w);
      await t.enterText(find.byType(TextField).first, '2');
      w.selected!
        ..['naturalApOnly'] = true
        ..['appleRefills'] = true;
      await _show(t, w);
      expect(_gold(t), isEmpty);
      expect(w.transientForms, isEmpty);
      for (final label in ['圣晶石', '令咒', '掉落停止目标', '使用梦火', '恢复游戏']) {
        expect(find.textContaining(label), findsNothing);
      }
      await t.enterText(find.byType(TextField).first, '1');
      await _show(t, w);
      expect(_gold(t), '1');
      expect(w.quickRequest()['options']['limits'], safeLimits());
      await click(t, '带入任务中心');
      expect(w.quickRequest()['options']['limits'], {
        ...safeLimits(),
        'refills': {'gold': 1},
      });
      expect(w.transientForms, isEmpty);
      await click(t, '编辑本机授权');
      for (final label in ['金苹果上限', '银苹果上限', '铜苹果上限', '蓝苹果上限']) {
        expect(find.text(label), findsOneWidget);
      }
      for (final label in ['圣晶石', '令咒', '掉落目标', '梦火', '异常恢复']) {
        expect(find.textContaining(label), findsNothing);
      }
      await t.enterText(find.byKey(const ValueKey('qtycopper')), '3');
      final floor = find.byKey(const ValueKey('mincopper'));
      await t.enterText(floor, '1');
      await click(t, '检查并预览');
      expect(find.textContaining('与库存底线互斥'), findsOneWidget);
      expect(host.preview, isNull);
      await t.enterText(floor, '');
      final preview = find.text('检查并预览');
      await t.ensureVisible(preview);
      await t.tap(preview);
      await t.pump();
      await t.pump(const Duration(milliseconds: 400));
      expect(host.preview, {
        ...host.boundPolicy,
        'refills': {'gold': 2, 'colorful': 9, 'copper': 3},
        'refillReserves': {},
      });
      expect((host.preview!['refills'] as Json).keys, [
        'gold',
        'colorful',
        'copper',
      ]);
      expect(host.saves, 0);
      await click(t, '确认授权并保存');
      expect(host.saves, 1);
      expect(w.quickRequest()['options']['limits'], safeLimits());
      expect(_gold(t), isEmpty);
    },
  );

  testWidgets(
    'Rebinding a stale Grand policy never grants hidden permissions',
    (t) async {
      final host = _PolicyHost()..binding = 'stale';
      final w = Workspace(host, true, {'instance': 'mumu0', 'layer': 'cn'});
      await w.load();
      w.draft.project = host.name;
      w.selected!
        ..['naturalApOnly'] = true
        ..['appleRefills'] = true;
      await _show(t, w);
      await click(t, '编辑本机授权');
      expect(find.textContaining('不沿用旧版本'), findsOneWidget);
      final preview = find.text('检查并预览');
      await t.ensureVisible(preview);
      await t.tap(preview);
      await t.pump();
      await t.pump(const Duration(milliseconds: 400));
      expect(host.preview, {
        'refills': {'gold': 2},
        'refillReserves': {'gold': 20},
      });
      await click(t, '确认授权并保存');
      expect(host.saves, 1);
      expect(w.quickRequest()['options']['limits'], safeLimits());
    },
  );

  testWidgets(
    'Cancelling policy edits retains both selections. Saving clears the old budget',
    (t) async {
      final host = _PolicyHost();
      final w = Workspace(host, true, {'instance': 'mumu0', 'layer': 'cn'});
      await w.load();
      w.draft.project = host.name;
      w.setLimits(w.selected!, {
        ...safeLimits(),
        'refills': {'gold': 1},
      });
      await _show(t, w);
      await t.enterText(find.byType(TextField).first, '2');
      await t.pumpAndSettle();
      await click(t, '编辑本机授权');
      await click(t, '取消');
      expect(host.saves, 0);
      expect(_gold(t), '2');
      expect(w.limitsFor(w.selected)!['refills'], {'gold': 1});
      await click(t, '放弃暂存');
      expect(_gold(t), '1');
      expect(w.limitsFor(w.selected)!['refills'], {'gold': 1});

      await t.enterText(find.byType(TextField).first, '2');
      await t.pumpAndSettle();
      await click(t, '编辑本机授权');
      // The policy panel stays busy until its confirmation sheet returns.
      final preview = find.text('检查并预览');
      await t.ensureVisible(preview);
      await t.tap(preview);
      await t.pump();
      await t.pump(const Duration(milliseconds: 400));
      expect(host.saves, 0);
      await click(t, '确认授权并保存');
      expect(host.saves, 1);
      expect(_gold(t), isEmpty);
      expect(w.transientForms, isEmpty);
      expect(w.limitsFor(w.selected), isNull);
    },
  );

  testWidgets('A changed authorization invalidates an unsubmitted form', (
    t,
  ) async {
    final host = _PolicyHost();
    final w = Workspace(host, true, {'instance': 'mumu0', 'layer': 'cn'});
    await w.load();
    w.draft.project = host.name;
    await _show(t, w);
    await t.enterText(find.byType(TextField).first, '2');
    host.policyHash = 'new';
    await _show(t, w);
    expect(_gold(t), isEmpty);
    expect(w.transientForms, isEmpty);
    expect(w.limitsFor(w.selected), isNull);
  });
}
