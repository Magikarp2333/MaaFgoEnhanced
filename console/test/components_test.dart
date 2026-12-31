import 'dart:async';

import 'package:flutter/foundation.dart'
    show TargetPlatform, defaultTargetPlatform;
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:maafgo_enhanced/utilities.dart';
import 'package:maafgo_enhanced/workshop/model.dart';
import 'package:maafgo_enhanced/workshop/tools.dart';

import 'console_test.dart' show Agent, click;

class _Host extends Agent implements WorkshopGateway {
  _Host({bool updates = false, bool enabled = false, bool due = false})
    : update = updates
          ? {
              'enabled': enabled,
              'due': due,
              'tag': '',
              'revision': '',
              'ready': false,
              'compatible': false,
              'lastCheck': 0,
            }
          : null;

  final Json? update;
  String revision = '9970a57a7d150d5d551f583f6b2c4862a9f7e798';
  String completion = '';
  final calls = <Json>[];
  final installed = <String>{};
  String kind = '', state = 'idle', issue = '', issueKind = 'bridge';
  bool disconnected = false, compiling = false;
  Completer<Json>? poll;

  Json snapshot() => {
    'revision': revision,
    if (update != null) 'update': {...update!},
    for (final k in ['source', 'bridge', 'runtime'])
      k: {
        'ready': installed.contains(k),
        'size': switch (k) {
          'source' => 4974233,
          'bridge' => installed.contains('source') ? 264800 : 5239033,
          _ => 259862725,
        },
        'path': k == 'source' ? '/docs/Chaldea.zip' : '/docs/$k',
        'issue': k == issueKind ? issue : '',
      },
    'job': {
      'kind': kind,
      'running': state == 'working' || state == 'canceling',
      'state': state,
      'message': switch (state) {
        'failed' => '校验失败，未安装',
        'working' => compiling ? '正在编译 Chaldea 和 Enhanced 桥接器' : '正在下载',
        'cancelled' => '已取消下载',
        'done' => completion,
        _ => '',
      },
      'received': compiling ? 4000000 : 1000000,
      'total': 4000000,
    },
  };

  @override
  Future<Json> workshop(Json device, String method, Json args) async {
    expect(method, 'components');
    calls.add(args);
    if (disconnected) throw const FormatException('本地服务不可用');
    switch (args['action']) {
      case 'status':
        if (poll != null) return poll!.future;
      case 'start':
        kind = args['kind'];
        state = 'working';
      case 'setAutoUpdate':
        update!['enabled'] = args['enabled'];
        if (args['enabled'] == true) {
          kind = 'update';
          state = 'working';
        }
      case 'autoUpdate':
        kind = 'update';
        state = 'working';
      case 'cancel':
        state = 'canceling';
      case 'open':
        if (args['kind'] == 'update') {
          expect(update!['ready'], isTrue);
        } else {
          expect(installed, contains(args['kind']));
        }
      default:
        fail('Unexpected call: $args');
    }
    return snapshot();
  }
}

Future<void> _mount(WidgetTester t, Agent host, {bool farm = false}) async {
  final w = Workspace(host, true, {'instance': 'test', 'layer': 'cn'});
  final book = WorkshopModel(w);
  if (farm) await book.loadCatalog();
  await t.pumpWidget(
    MaterialApp(
      home: Scaffold(
        body: farm
            ? Builder(
                builder: (context) => TextButton(
                  onPressed: () => farmTeam(context, book),
                  child: const Text('自动配队'),
                ),
              )
            : Utilities(
                w,
                book,
                connections: null,
                importPlan: (_) async {},
                navigate: (_) {},
              ),
      ),
    ),
  );
  await t.pumpAndSettle();
  if (farm) await click(t, '自动配队');
}

Future<void> _close(WidgetTester t) async {
  await t.tap(find.byType(CloseButton).last);
  await t.pumpAndSettle();
}

void main() {
  testWidgets(
    'Source updates are opt-in and enabling delegates the first check to the host',
    (t) async {
      final host = _Host(updates: true, due: true);
      await _mount(t, host);
      await click(t, 'Chaldea 与 Laplace');
      expect(host.calls, [
        {'action': 'status'},
      ]);
      expect(find.textContaining('每天最多自动检查一次'), findsOneWidget);
      expect(find.textContaining('关卡数据单独更新'), findsOneWidget);
      await click(t, '自动更新 Chaldea 源码');
      expect(host.calls.last, {'action': 'setAutoUpdate', 'enabled': true});
      expect(find.text('取消任务'), findsOneWidget);
      expect(find.text('立即更新源码'), findsNothing);
      await click(t, '取消任务');
      expect(host.calls.last, {'action': 'cancel'});
      host.state = 'cancelled';
      await t.pump(const Duration(milliseconds: 710));
      await t.pumpAndSettle();
      expect(find.text('已取消下载'), findsOneWidget);
      await click(t, '自动更新 Chaldea 源码');
      expect(host.calls.last, {'action': 'setAutoUpdate', 'enabled': false});
      expect(host.calls.where((c) => c['action'] == 'autoUpdate'), isEmpty);
      await _close(t);
    },
    variant: TargetPlatformVariant({
      TargetPlatform.windows,
      TargetPlatform.macOS,
    }),
  );

  testWidgets(
    'A due automatic update runs once on entry and shows the new active revision',
    (t) async {
      final host = _Host(updates: true, enabled: true, due: true);
      await _mount(t, host);
      await click(t, 'Chaldea 与 Laplace');
      expect(host.calls.take(2), [
        {'action': 'status'},
        {'action': 'autoUpdate'},
      ]);
      host.installed.addAll(['source', 'bridge']);
      host.revision = 'ab3412de12345678';
      host.update!.addAll({
        'ready': true,
        'compatible': true,
        'tag': 'v3.0.1',
        'revision': host.revision,
        'lastCheck': 1798680600,
      });
      host.state = 'done';
      host.completion = '新版本已编译并启用';
      await t.pump(const Duration(milliseconds: 710));
      await t.pumpAndSettle();
      expect(find.text(host.completion), findsOneWidget);
      expect(find.textContaining('当前引擎  ·  Chaldea ab3412de'), findsOneWidget);
      expect(find.textContaining('已保存源码 v3.0.1'), findsOneWidget);
      expect(find.textContaining('上次检查'), findsOneWidget);
      expect(
        host.calls.where((c) => c['action'] == 'autoUpdate'),
        hasLength(1),
      );
      await _close(t);
      host.update!['due'] = false;
      await click(t, 'Chaldea 与 Laplace');
      expect(host.calls.last, {'action': 'status'});
      expect(find.text('取消任务'), findsNothing);
      await _close(t);
    },
  );

  testWidgets(
    'An in-flight task on entry suppresses the automatic check even after it ends',
    (t) async {
      final host = _Host(updates: true, enabled: true, due: true)
        ..kind = 'source'
        ..state = 'working';
      await _mount(t, host);
      await click(t, 'Chaldea 与 Laplace');
      expect(host.calls.first, {'action': 'status'});
      expect(find.text('取消任务'), findsOneWidget);
      host.state = 'done';
      await t.pump(const Duration(milliseconds: 710));
      await t.pumpAndSettle();
      expect(host.calls.every((c) => c['action'] == 'status'), isTrue);
      await _close(t);
    },
  );

  testWidgets(
    'Manual check can retry on failure and open an unadapted ZIP without switching engines',
    (t) async {
      final host = _Host(updates: true)..installed.addAll(['source', 'bridge']);
      t.view.devicePixelRatio = 1;
      t.view.physicalSize = const Size(350, 680);
      addTearDown(t.view.reset);
      await _mount(t, host);
      await click(t, 'Chaldea 与 Laplace');
      await click(t, '立即更新源码');
      expect(host.calls.where((c) => c['action'] != 'status').single, {
        'action': 'start',
        'kind': 'update',
      });
      host.state = 'failed';
      await t.pump(const Duration(milliseconds: 710));
      await t.pumpAndSettle();
      expect(find.text('校验失败，未安装'), findsOneWidget);
      expect(find.text('打开更新源码目录'), findsNothing);
      await click(t, '立即更新源码');
      host.update!.addAll({
        'tag': 'v3.1.0',
        'revision': 'cd12a76812345678',
        'ready': true,
        'lastCheck': 1798680600,
      });
      host.state = 'done';
      host.completion = '仅保存源码 ZIP';
      await t.pump(const Duration(milliseconds: 710));
      await t.pumpAndSettle();
      expect(find.text(host.completion), findsOneWidget);
      expect(find.textContaining('当前引擎  ·  Chaldea 9970a57a'), findsOneWidget);
      expect(find.textContaining('已保存源码 v3.1.0'), findsOneWidget);
      expect(find.textContaining('暂未适配'), findsOneWidget);
      await click(t, '打开更新源码目录');
      expect(host.calls.last, {'action': 'open', 'kind': 'update'});
      expect(host.update!['enabled'], isFalse);
      expect(t.takeException(), isNull);
      await _close(t);
    },
  );

  testWidgets(
    'One request builds from official source, tracks compilation and opens both directories',
    (t) async {
      final host = _Host();
      await _mount(t, host);
      expect(host.calls, isEmpty);
      await click(t, 'Chaldea 与 Laplace');
      expect(host.calls, [
        {'action': 'status'},
      ]);
      expect(find.textContaining('9970a57a'), findsOneWidget);
      expect(find.text('自动更新 Chaldea 源码'), findsNothing);
      expect(find.text('立即更新源码'), findsNothing);
      expect(find.textContaining('SHA-256'), findsOneWidget);
      expect(find.textContaining('AGPL-3.0'), findsOneWidget);
      expect(find.textContaining('chaldea-center/chaldea'), findsOneWidget);
      expect(find.textContaining('仅用本地资料'), findsOneWidget);
      expect(find.text('需下载约 5.2 MB'), findsOneWidget);
      expect(find.textContaining('FGO-MAA'), findsNothing);
      expect(find.text('下载并安装'), findsNothing);
      await click(t, '下载源码并编译');
      expect(host.calls.last, {'action': 'start', 'kind': 'bridge'});
      expect(find.textContaining('1.0 MB / 4.0 MB'), findsOneWidget);
      expect(find.textContaining('25%'), findsOneWidget);
      expect(find.text('仅下载源码'), findsNothing);
      host.compiling = true;
      await t.pump(const Duration(milliseconds: 710));
      await t.pump();
      expect(find.textContaining('正在编译'), findsOneWidget);
      expect(find.textContaining('100%'), findsNothing);
      expect(
        t
            .widget<LinearProgressIndicator>(
              find.byType(LinearProgressIndicator),
            )
            .value,
        isNull,
      );
      host.installed.addAll(['source', 'bridge']);
      host.state = 'done';
      await t.pump(const Duration(milliseconds: 710));
      await t.pumpAndSettle();
      expect(find.text('已启用'), findsOneWidget);
      expect(find.textContaining('自动配队已默认使用'), findsOneWidget);
      expect(host.calls.where((c) => c['action'] == 'start'), hasLength(1));
      await click(t, '打开源码目录');
      expect(host.calls.last, {'action': 'open', 'kind': 'source'});
      await click(t, '打开编译目录');
      expect(host.calls.last, {'action': 'open', 'kind': 'bridge'});
      final actions = host.calls.length;
      await t.pump(const Duration(seconds: 2));
      expect(host.calls, hasLength(actions));
      await _close(t);
    },
    variant: TargetPlatformVariant({
      TargetPlatform.windows,
      TargetPlatform.macOS,
    }),
  );

  testWidgets(
    'Source-only download leaves compilation to the user, then reuses the ZIP',
    (t) async {
      final host = _Host();
      await _mount(t, host);
      await click(t, 'Chaldea 与 Laplace');
      await click(t, '仅下载源码');
      expect(host.calls.last, {'action': 'start', 'kind': 'source'});
      host.installed.add('source');
      host.state = 'done';
      await t.pump(const Duration(milliseconds: 710));
      await t.pumpAndSettle();
      expect(find.text('已启用'), findsNothing);
      expect(find.text('需下载约 264.8 KB'), findsOneWidget);
      expect(find.text('下载源码并编译'), findsNothing);
      expect(find.text('打开源码目录'), findsOneWidget);
      await click(t, '编译并加载');
      expect(host.calls.last, {'action': 'start', 'kind': 'bridge'});
      host.state = 'failed';
      await t.pump(const Duration(milliseconds: 710));
      await t.pumpAndSettle();
      expect(find.text('校验失败，未安装'), findsOneWidget);
      await click(t, '重试编译并加载');
      expect(host.calls.last, {'action': 'start', 'kind': 'bridge'});
      await _close(t);
      final actions = host.calls.length;
      await t.pump(const Duration(seconds: 2));
      expect(host.calls, hasLength(actions));
      expect(host.state, 'working');
    },
  );

  testWidgets(
    'Farm dialog shares the manager and rejects stale status after cancellation',
    (t) async {
      final host = _Host();
      await _mount(t, host, farm: true);
      await t.enterText(find.byType(TextField).first, '1234');
      await click(t, 'Chaldea 与 Laplace');
      expect(host.calls.single, {'action': 'status'});
      await click(t, '下载源码并编译');
      expect(host.calls.last, {'action': 'start', 'kind': 'bridge'});
      final old = host.snapshot();
      final poll = host.poll = Completer<Json>();
      await t.pump(const Duration(milliseconds: 710));
      await t.tap(find.text('取消任务'));
      await t.pump();
      expect(host.calls.last, {'action': 'cancel'});
      host.poll = null;
      poll.complete(old);
      await t.pumpAndSettle();
      expect(find.text('正在取消'), findsOneWidget);
      host.state = 'cancelled';
      await t.pump(const Duration(milliseconds: 710));
      await t.pumpAndSettle();
      expect(find.text('已取消下载'), findsOneWidget);
      await _close(t);
      expect(find.text('1234'), findsOneWidget);
      expect(host.log, isEmpty);
      await _close(t);
    },
  );

  testWidgets(
    'Compatibility engine stays secondary, and failed downloads can be retried',
    (t) async {
      final host = _Host();
      await _mount(t, host);
      await click(t, 'Chaldea 与 Laplace');
      await click(t, '预编译兼容引擎');
      expect(find.textContaining('259.9 MB'), findsOneWidget);
      expect(find.textContaining('FGO-MAA'), findsOneWidget);
      expect(
        find.textContaining('Flutter 官方'),
        defaultTargetPlatform == TargetPlatform.macOS
            ? findsOneWidget
            : findsNothing,
      );
      await click(t, '下载并安装');
      expect(host.calls.last, {'action': 'start', 'kind': 'runtime'});
      expect(
        t
            .widget<FilledButton>(find.widgetWithText(FilledButton, '下载源码并编译'))
            .onPressed,
        isNull,
      );
      host.state = 'failed';
      await t.pump(const Duration(milliseconds: 710));
      await t.pumpAndSettle();
      await click(t, '重试下载');
      expect(host.calls.last, {'action': 'start', 'kind': 'runtime'});
      host.installed.add('runtime');
      host.state = 'done';
      await t.pump(const Duration(milliseconds: 710));
      await t.pumpAndSettle();
      expect(find.text('已安装'), findsOneWidget);
      await click(t, '打开兼容引擎目录');
      expect(host.calls.last, {'action': 'open', 'kind': 'runtime'});
      await _close(t);
    },
    variant: TargetPlatformVariant({
      TargetPlatform.windows,
      TargetPlatform.macOS,
    }),
  );

  testWidgets(
    'Status failure can be retried, blocked paths cannot be overwritten',
    (t) async {
      final host = _Host()
        ..issue = '已有目录，无法覆盖'
        ..disconnected = true;
      t.view.devicePixelRatio = 1;
      t.view.physicalSize = const Size(350, 680);
      addTearDown(t.view.reset);
      await _mount(t, host);
      await click(t, 'Chaldea 与 Laplace');
      expect(find.text('本地服务不可用'), findsOneWidget);
      host.disconnected = false;
      await click(t, '重试读取');
      expect(find.text('已有目录，无法覆盖'), findsOneWidget);
      expect(find.text('/docs/bridge'), findsOneWidget);
      expect(find.text('下载源码并编译'), findsNothing);
      host.issueKind = 'source';
      await click(t, '重新检查');
      expect(find.text('/docs/Chaldea.zip'), findsOneWidget);
      expect(find.text('仅下载源码'), findsNothing);
      expect(find.text('下载源码并编译'), findsNothing);
      host.issue = '';
      await click(t, '重新检查');
      expect(find.text('下载源码并编译'), findsOneWidget);
      expect(host.calls.every((call) => call['action'] == 'status'), true);
      await _close(t);
    },
  );

  testWidgets('The manager is hidden without the local workshop service', (
    t,
  ) async {
    await _mount(t, Agent());
    expect(find.text('Chaldea 与 Laplace'), findsNothing);
    await _mount(t, Agent(), farm: true);
    expect(find.text('Chaldea 与 Laplace'), findsNothing);
    await _close(t);
  });
}
