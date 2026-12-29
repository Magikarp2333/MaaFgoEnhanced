import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/jobs.dart';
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
  @override
  Future<Json> workshop(Json device, String method, Json args) async {
    expect(method, 'inspect');
    expect(args, {'name': '甲.json', 'expectedHash': 'version'});
    return {'binding': 'current', 'policy': policy, 'templates': []};
  }
}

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
}
