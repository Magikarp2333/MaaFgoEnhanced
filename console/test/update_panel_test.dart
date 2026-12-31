import 'package:flutter_test/flutter_test.dart';
import 'package:maafgo_enhanced/update_panel.dart';
import 'package:maafgo_enhanced/widgets.dart' show consoleTheme;
import 'package:material_ui/material_ui.dart';

void main() {
  const install = '下载并在空闲时重启';
  final calls = <String>[];
  setUp(calls.clear);

  Future<void> show(
    WidgetTester t,
    UpdatePhase phase, {
    String channel = 'stable',
    String message = '',
    double? progress,
    String? notes,
  }) => t.pumpWidget(
    MaterialApp(
      theme: consoleTheme(),
      home: Scaffold(
        body: SingleChildScrollView(
          child: UpdatePanel(
            version: '0.1.42',
            channel: channel,
            message: message,
            automatic: true,
            phase: phase,
            newVersion: '0.1.43',
            size: 210500000,
            notes: notes,
            progress: progress,
            onCheck: () => calls.add('check'),
            onInstall: () => calls.add('install'),
            onCancel: () => calls.add('cancel'),
            onAutomatic: (enabled) => calls.add('auto=$enabled'),
            onChannel: calls.add,
          ),
        ),
      ),
    ),
  );

  testWidgets(
    'Settings only change and check on request',
    (t) async {
      await show(t, UpdatePhase.idle);
      expect(find.text('当前版本 0.1.42'), findsOneWidget);
      expect(find.text(install), findsNothing);
      expect(calls, isEmpty);
      await t.tap(find.text('自动检查更新'));
      await t.tap(find.text('稳定版'));
      await t.tap(find.text('预览版'));
      await t.tap(find.text('检查更新'));
      expect(calls, ['auto=false', 'preview', 'check']);
      await show(t, UpdatePhase.current, channel: 'preview');
      expect(find.text('已是最新版本'), findsOneWidget);
      await t.tap(find.text('稳定版'));
      expect(calls.last, 'stable');
    },
    variant: TargetPlatformVariant({
      TargetPlatform.macOS,
      TargetPlatform.windows,
    }),
  );

  testWidgets(
    'Long notes leave the install action accessible on a narrow screen',
    (t) async {
      t.view.devicePixelRatio = 1;
      t.view.physicalSize = const Size(320, 720);
      addTearDown(t.view.reset);
      final notes = '优化任务列表。\n' * 120;
      await show(t, UpdatePhase.available, notes: notes);
      expect(find.text('新版本 0.1.43'), findsOneWidget);
      expect(find.text('210.5 MB'), findsOneWidget);
      await t.tap(find.text('更新日志'));
      await t.pumpAndSettle();
      expect(find.text(notes.trim()), findsOneWidget);
      expect(calls, isEmpty);
      await t.tap(find.text(install));
      expect(calls, ['install']);
      expect(t.takeException(), isNull);
    },
  );

  testWidgets(
    'Downloads, preparation and idle wait can be cancelled without changing channels',
    (t) async {
      final indicator = find.byType(LinearProgressIndicator);
      await show(t, UpdatePhase.downloading);
      expect(t.widget<LinearProgressIndicator>(indicator).value, isNull);
      await show(t, UpdatePhase.downloading, progress: .25);
      expect(t.widget<LinearProgressIndicator>(indicator).value, .25);
      expect(find.text('25%'), findsOneWidget);
      expect(
        t.widget<SwitchListTile>(find.byType(SwitchListTile)).onChanged,
        isNull,
      );
      await t.tap(find.text('预览版'));
      await t.tap(find.text('取消更新'));
      await show(t, UpdatePhase.preparing, progress: 1);
      expect(find.textContaining('正在准备'), findsOneWidget);
      expect(t.widget<LinearProgressIndicator>(indicator).value, isNull);
      await t.tap(find.text('取消更新'));
      await show(t, UpdatePhase.waiting);
      expect(find.textContaining('等待任务结束'), findsOneWidget);
      expect(indicator, findsNothing);
      expect(find.text(install), findsNothing);
      expect(find.text('检查更新'), findsNothing);
      await t.tap(find.text('取消更新'));
      expect(calls, ['cancel', 'cancel', 'cancel']);
    },
    variant: TargetPlatformVariant({
      TargetPlatform.macOS,
      TargetPlatform.windows,
    }),
  );

  testWidgets(
    'No conflicting actions during checks, installation or unavailable builds',
    (t) async {
      for (final phase in [
        UpdatePhase.checking,
        UpdatePhase.installing,
        UpdatePhase.unavailable,
      ]) {
        await show(t, phase);
        expect(find.text('检查更新'), findsNothing);
        expect(find.text(install), findsNothing);
        expect(find.text('取消更新'), findsNothing);
      }
      expect(find.textContaining('不支持自动更新'), findsOneWidget);
      expect(find.text('自动检查更新'), findsNothing);
      expect(calls, isEmpty);
    },
  );

  testWidgets('A failed check allows a retry, never a stale install', (
    t,
  ) async {
    await show(t, UpdatePhase.error, message: '请求更新超时，请稍后重试。');
    expect(find.textContaining('请求更新超时'), findsOneWidget);
    expect(find.text('新版本 0.1.43'), findsNothing);
    expect(find.text(install), findsNothing);
    await t.tap(find.text('检查更新'));
    expect(calls, ['check']);
  });
}
