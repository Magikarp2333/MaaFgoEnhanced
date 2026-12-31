import 'package:flutter_test/flutter_test.dart';
import 'package:maafgo_enhanced/resources.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:material_ui/material_ui.dart';

Future<void> _click(WidgetTester t, String label) async {
  await t.tap(find.text(label).first);
  await t.pumpAndSettle();
}

class _Host implements Gateway, WorkshopGateway {
  @override
  Future<Json> call(String name, Json args) =>
      throw StateError('Unexpected call: $name');
  @override
  Future<Json> catalog(Json device) =>
      throw StateError('Unexpected catalog call');
  @override
  String? portrait(int id, bool equip) => null;
  @override
  Future<void> close() async {}

  Json? policy;
  String? binding;
  Json? preview;
  bool ready = true;
  bool confirmed = false;

  @override
  Future<Json> workshop(Json device, String method, Json args) async {
    if (method == 'confirmPolicy') {
      expect(args, {'ticket': 'ticket', 'confirm': true});
      confirmed = true;
      policy = preview;
      return {
        'name': '甲.json',
        'hash': 'version',
        'binding': 'current',
        'policy': policy,
      };
    }
    expect(args['name'], '甲.json');
    expect(args['expectedHash'], 'version');
    if (method == 'inspect') {
      return {
        'binding': binding ?? (policy == null ? 'none' : 'current'),
        'policy': policy,
        'policyHash': policy == null ? null : 'old',
      };
    }
    expect(method, 'previewPolicy');
    expect(args['expectedPolicyHash'], policy == null ? null : 'old');
    preview = args['policy'];
    return {
      'ready': ready,
      'ticket': 'ticket',
      'blockers': [if (!ready) '缺少模板'],
    };
  }
}

Future<Workspace> _mount(
  WidgetTester t,
  _Host host, {
  bool fixed = false,
  bool appleRefills = false,
}) async {
  final w = Workspace(host, true, {'instance': 'mumu0', 'layer': 'cn'});
  w.projects = [
    {'name': '甲.json', 'hash': 'version'},
  ];
  w.draft.project = '甲.json';
  if (fixed) w.selected!['naturalApOnly'] = true;
  if (appleRefills) w.selected!['appleRefills'] = true;
  await t.pumpWidget(
    MaterialApp(
      home: Scaffold(
        body: SizedBox(
          width: 260,
          child: StatefulBuilder(
            builder: (_, update) =>
                BattleRefills(w, onChanged: () => update(() {})),
          ),
        ),
      ),
    ),
  );
  await t.pumpAndSettle();
  return w;
}

void main() {
  testWidgets(
    'First-use preview is explicit and only applies to the selected version',
    (t) async {
      final host = _Host();
      final w = await _mount(t, host);
      expect(find.text('停止周回'), findsOneWidget);
      expect(w.quickRequest()['options']['limits'], safeLimits());
      expect(find.text('圣晶石'), findsNothing);
      await _click(t, '金苹果');
      await t.enterText(find.byType(TextField), '3');
      await t.pumpAndSettle();
      await _click(t, '核对额度');
      expect(host.preview, {
        'refills': {'gold': 3},
      });
      expect(host.confirmed, false);
      expect(w.limitsFor(w.selected), isNull);
      await _click(t, '授权并选用');
      expect(host.confirmed, true);
      expect(find.text('金苹果最多 3 次'), findsOneWidget);
      w.draft.count = 10;
      final options = w.quickRequest()['options'];
      expect(options['count'], 10);
      expect(options['limits'], {
        ...safeLimits(),
        'refills': {'gold': 3},
      });
      w.selected!['hash'] = 'changed';
      expect(w.quickRequest()['options']['limits'], safeLimits());
    },
  );

  testWidgets(
    'Select a single apple, change and disable it without raising caps or losing other limits',
    (t) async {
      final host = _Host()
        ..policy = {
          'refills': {
            'gold': 2,
            'silver': 5,
            'blue': 1,
            'copper': 1,
            'colorful': 3,
          },
          'seals': 1,
        };
      final w = await _mount(t, host);
      expect(w.limitsFor(w.selected), isNull);
      w.setLimits(w.selected!, {
        ...safeLimits(),
        'seals': 1,
        'refills': {'gold': 1, 'colorful': 1},
      });
      for (final e in BattleRefills.choices.entries.skip(1)) {
        await _click(t, e.value);
        await _click(t, '本次使用');
        expect(w.quickRequest()['options']['limits'], {
          ...safeLimits(),
          'refills': {e.key: 1},
          'seals': 1,
        });
      }
      await _click(t, '不使用');
      expect(w.quickRequest()['options']['limits'], {
        ...safeLimits(),
        'seals': 1,
      });
      expect(host.preview, isNull);
      expect(host.confirmed, false);
    },
  );

  testWidgets(
    'Increase preserves other caps and reserves without granting them to this run',
    (t) async {
      final host = _Host()
        ..policy = {
          'sha256': 'version',
          'refills': {'gold': 2, 'blue': 3},
          'refillReserves': {'gold': 100, 'blue': 20},
          'seals': 2,
        };
      final w = await _mount(t, host);
      await _click(t, '金苹果');
      expect(find.textContaining('保留 100'), findsOneWidget);
      await t.enterText(find.byType(TextField), '4');
      await t.pumpAndSettle();
      await _click(t, '核对额度');
      expect(host.preview, {
        'refills': {'gold': 4, 'blue': 3},
        'refillReserves': {'gold': 100, 'blue': 20},
        'seals': 2,
      });
      await _click(t, '授权并选用');
      expect(w.quickRequest()['options']['limits'], {
        ...safeLimits(),
        'refills': {'gold': 4},
      });
      await _click(t, '不使用');
      expect(w.limitsFor(w.selected), isNull);
    },
  );

  testWidgets('Cancel, stale projects and failed preview never opt in', (
    t,
  ) async {
    final host = _Host();
    final w = await _mount(t, host);
    await _click(t, '银苹果');
    await _click(t, '核对额度');
    await _click(t, '取消');
    expect(w.limitsFor(w.selected), isNull);
    host.ready = false;
    await _click(t, '金苹果');
    await _click(t, '核对额度');
    expect(find.text('缺少模板'), findsOneWidget);
    await _click(t, '取消');
    host.binding = 'stale';
    await _click(t, '铜苹果');
    expect(find.textContaining('方案已更新'), findsOneWidget);
    expect(find.text('核对额度'), findsNothing);
    expect(w.limitsFor(w.selected), isNull);
    expect(host.confirmed, false);
  });

  testWidgets(
    'Grand jobs require a fresh explicit selection of a normal apple',
    (t) async {
      final host = _Host()
        ..policy = {
          'refills': {
            'gold': 1,
            'silver': 1,
            'blue': 1,
            'copper': 1,
            'colorful': 2,
          },
          'seals': 1,
        };
      final w = await _mount(t, host, fixed: true, appleRefills: true);
      w.forms[w.formKey('battle', quick: true)] = {'limits': host.policy};
      expect(w.quickRequest()['options']['limits'], safeLimits());
      expect(find.text('圣晶石'), findsNothing);
      expect(BattleRefills.choices.keys, [
        '',
        'gold',
        'silver',
        'copper',
        'blue',
      ]);
      for (final (label, key) in [
        ('金苹果', 'gold'),
        ('银苹果', 'silver'),
        ('铜苹果', 'copper'),
        ('蓝苹果', 'blue'),
      ]) {
        await _click(t, label);
        await _click(t, '本次使用');
        expect(w.quickRequest()['options']['limits'], {
          ...safeLimits(),
          'refills': {key: 1},
        });
      }
      expect(host.preview, isNull);
      await _click(t, '不使用');
      expect(w.quickRequest()['options']['limits'], safeLimits());
      w.setLimits(w.selected!, host.policy!);
      expect(w.quickRequest()['options']['limits'], {
        ...safeLimits(),
        'refills': {'gold': 1, 'silver': 1, 'blue': 1, 'copper': 1},
      });
      w.selected!['appleRefills'] = false;
      expect(w.quickRequest()['options']['limits'], safeLimits());
      w.selected!['appleRefills'] = true;
      w.device['instance'] = 'mumu1';
      expect(w.quickRequest()['options']['limits'], safeLimits());
    },
  );

  testWidgets(
    'Raising a Grand apple cap preserves other caps without enabling them',
    (t) async {
      final host = _Host()
        ..policy = {
          'refills': {'gold': 2},
          'refillReserves': {'gold': 5},
          'seals': 1,
          'drops': {'item': 3},
        };
      final w = await _mount(t, host, fixed: true, appleRefills: true);
      await _click(t, '蓝苹果');
      await _click(t, '核对额度');
      expect(host.preview, {
        'refills': {'gold': 2, 'blue': 1},
        'refillReserves': {'gold': 5, 'blue': 0},
        'seals': 1,
        'drops': {'item': 3},
      });
      expect(host.confirmed, isFalse);
      expect(w.quickRequest()['options']['limits'], safeLimits());
      await _click(t, '授权并选用');
      expect(host.confirmed, isTrue);
      expect(w.quickRequest()['options']['limits'], {
        ...safeLimits(),
        'refills': {'blue': 1},
      });
      w.selected!['hash'] = 'replaced';
      expect(w.quickRequest()['options']['limits'], safeLimits());
    },
  );

  testWidgets('Verified jobs without the apple flag still require natural AP', (
    t,
  ) async {
    final host = _Host();
    final w = await _mount(t, host, fixed: true);
    await _click(t, '金苹果');
    expect(find.textContaining('仅用自然 AP'), findsOneWidget);
    expect(find.text('核对额度'), findsNothing);
    expect(w.limitsFor(w.selected), isNull);
  });
}
