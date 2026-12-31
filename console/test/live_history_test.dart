import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:maafgo_enhanced/widgets.dart';

import 'console_test.dart' show Agent, click, start;

class _Runner extends Agent {
  bool requested = false, paused = false, offline = false, cleanup = false;
  String latest = 'run-1', returnedInstance = 'mumu0';

  @override
  Future<Json> call(String name, Json args) async {
    if (name == 'status') {
      if (offline) throw StateError('状态查询超时');
      final value = await super.call(name, args);
      return {
        ...value,
        'pauseRequested': requested,
        'cleanupPending': cleanup,
        'progress': {'completed': 1, 'paused': paused},
      };
    }
    if (name == 'pause' || name == 'resume') {
      requested = name == 'pause';
    }
    if (name == 'battle_state') return {'status': 'running'};
    if (name == 'job_history') {
      log.add((name, args));
      final row = {
        'project': '中断的周回.json',
        'kind': 'battle',
        'status': 'failed',
        'runId': args['runId'] ?? latest,
        'requested': 8,
      };
      if (args['runId'] == null) {
        return {
          'runs': [row],
        };
      }
      return {
        ...row,
        'instance': returnedInstance,
        'progress': {'completed': 2, 'stopReason': '设备断开'},
      };
    }
    return super.call(name, args);
  }
}

Future<void> _poll(WidgetTester t) async {
  await t.pump(const Duration(seconds: 4));
  await t.pumpAndSettle();
}

void main() {
  testWidgets(
    'Pause waits for the active run and cancellation targets its instance',
    (t) async {
      final api = _Runner()..busy = true;
      await start(t, api);
      expect(find.text('正在战斗'), findsOneWidget);
      await click(t, '暂停');
      expect(find.text('等待安全暂停点'), findsOneWidget);
      expect(find.text('继续'), findsNothing);
      await click(t, '撤回暂停请求');
      expect(api.log.where((c) => c.$1 == 'resume').single.$2, {
        'instance': 'mumu0',
        'runId': 'active',
      });
      await click(t, '暂停');
      await click(t, '战斗监控');
      expect(find.text('等待安全暂停点'), findsOneWidget);
      api.paused = true;
      await _poll(t);
      expect(find.text('已暂停'), findsOneWidget);
      await click(t, '任务中心');
      expect(find.text('已暂停'), findsOneWidget);
      expect(find.text('继续'), findsOneWidget);
      api.offline = true;
      await _poll(t);
      expect(find.text('已暂停'), findsNothing);
      expect(find.textContaining('最后刷新'), findsOneWidget);
      api.offline = false;
      api.cleanup = true;
      await _poll(t);
      expect(find.text('正在结束任务'), findsOneWidget);
      expect(
        t
            .widget<FilledButton>(find.widgetWithText(FilledButton, '停止任务'))
            .onPressed,
        isNull,
      );
      expect(
        t
            .widget<OutlinedButton>(find.widgetWithText(OutlinedButton, '继续'))
            .onPressed,
        isNull,
      );
    },
  );

  test(
    'A project step may pause but a stale or foreign receipt never confirms it',
    () {
      final w = Workspace(_Runner(), true, {
        'instance': 'mumu0',
        'status': 'running',
        'runId': 'current',
      });
      w.progress = {
        'runId': 'current',
        'kind': 'project',
        'pauseRequested': true,
        'progress': {'stepPaused': true},
      };
      expect(LiveRun(w).label, '已暂停');
      final stale = LiveRun(w, refreshedAt: DateTime(2001));
      expect(stale.unavailable, isTrue);
      expect(stale.label, '状态已过期');
      w.progress['instance'] = 'mumu1';
      expect(LiveRun(w).unavailable, isTrue);
      w.progress['instance'] = 'mumu0';
      w.progress['runId'] = 'old';
      expect(LiveRun(w).unavailable, isTrue);
      w.device['status'] = 'stopping';
      expect(LiveRun(w).label, '正在结束任务');
    },
  );

  testWidgets(
    'Recent runs open the full detail and recheck the latest run before recovery',
    (t) async {
      final api = _Runner();
      await start(t, api);
      await click(t, '中断的周回');
      expect(api.log.where((c) => c.$2.containsKey('runId')).single.$2, {
        'instance': 'mumu0',
        'runId': 'run-1',
      });
      expect(find.text('停止原因  设备断开'), findsOneWidget);
      expect(find.text('2 / 8'), findsOneWidget);
      expect(find.text('6 场'), findsOneWidget);
      expect(find.text('查看战斗采样'), findsOneWidget);
      await click(t, '核对剩余周回');
      expect(find.text('剩余 6 场'), findsOneWidget);
      await t.tap(find.byType(CloseButton).last);
      await t.pumpAndSettle();
      api.latest = 'run-2';
      await click(t, '中断的周回');
      expect(find.text('核对剩余周回'), findsNothing);
      expect(find.text('查看战斗采样'), findsOneWidget);
      expect(
        api.log.any(
          (c) =>
              ['preview_recovery', 'start_job', 'enqueue_job'].contains(c.$1),
        ),
        isFalse,
      );
    },
  );

  testWidgets(
    'A history response from a different instance cannot offer recovery',
    (t) async {
      final api = _Runner()..returnedInstance = 'mumu1';
      await start(t, api);
      await click(t, '中断的周回');
      expect(find.textContaining('实例或运行编号不匹配'), findsOneWidget);
      expect(find.text('核对剩余周回'), findsNothing);
      expect(find.text('查看战斗采样'), findsNothing);
    },
  );
}
