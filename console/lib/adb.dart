import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:path/path.dart' as p;

import 'session.dart' show Json;

typedef AdbQuery = Future<Json> Function({
  required String op,
  String? adb,
  String? device,
  String? avd,
});

/// A short-lived helper keeps discovery and slow emulator commands off the
/// long-lived MCP pipe used for task events and stop requests.
Future<Json> runAdbQuery(
  String python,
  String root,
  Json request, {
  String? workingDirectory,
}) async {
  final Process process;
  try {
    process = await Process.start(python, [
      '-B',
      '-X',
      'utf8',
      p.join(root, 'console', 'adb_devices.py'),
    ], workingDirectory: workingDirectory ?? root);
  } on ProcessException {
    throw const FormatException('无法启动 ADB 检测程序，请检查项目的 Python 环境。');
  }
  final timeout = switch (request['op']) {
    'scan' => const Duration(seconds: 30),
    'reconnect' => const Duration(seconds: 20),
    _ => const Duration(seconds: 10),
  };
  var timedOut = false;
  final timer = Timer(timeout, () {
    timedOut = true;
    process.kill();
  });
  try {
    final output = process.stdout.transform(utf8.decoder).join();
    unawaited(process.stderr.drain<void>());
    process.stdin.add(utf8.encode('${jsonEncode(request)}\n'));
    await process.stdin.close();
    final text = await output;
    if (timedOut) throw const FormatException('ADB 检测超时，请检查模拟器后重试。');
    if (await process.exitCode != 0 || text.trim().isEmpty) {
      throw const FormatException('ADB 检测失败，请核对控制台文件和 Python 环境。');
    }
    final data = jsonDecode(text) as Json;
    if (data['error'] is String) throw FormatException(data['error']);
    return data;
  } on IOException {
    throw const FormatException('无法与 ADB 检测程序通信。');
  } finally {
    timer.cancel();
  }
}

/// One saved transport per workspace. Background checks never select a
/// different serial, rewrite a manifest or replay a task.
class AdbLink {
  AdbLink(
    this.query, {
    required this.adb,
    required this.serial,
    this.avd,
    required this.automatic,
  });

  final AdbQuery query;
  final String adb, serial;
  final String? avd;
  final bool automatic;

  String state = 'unchecked';
  String? error;
  Future<void>? _pending;
  int _failures = 0;
  DateTime? _next;
  bool get busy => _pending != null;
  bool get online => state == 'device';
  bool due(DateTime now) =>
      automatic && !busy && (_next == null || !now.isBefore(_next!));

  String get label => switch (state) {
    'device' => 'ADB 在线',
    'offline' => 'ADB 离线',
    'missing' => '未发现设备',
    'unauthorized' => '等待授权',
    'mismatch' => '设备身份不符',
    'unknown' => '设备状态未知',
    'error' => 'ADB 检测失败',
    _ => busy ? '正在连接' : 'ADB 连接设置',
  };

  String get detail {
    final hint = switch (state) {
      'mismatch' => '无法核实模拟器名称，请在连接设置中重新选择。',
      'unauthorized' => '请在设备上确认 USB 调试授权。',
      'error' => error,
      'missing' || 'offline' => automatic ? '启动原模拟器后将自动重试。' : '请启动原模拟器再重连。',
      _ => automatic ? '已开启自动重连' : '手动重连',
    };
    return [if (avd != null) avd, serial, label, ?hint].join(' · ');
  }

  Future<void> reconnect() =>
      _pending ??= _refresh().whenComplete(() => _pending = null);

  Future<void> _refresh() async {
    error = null;
    try {
      final result = await query(
        op: 'reconnect',
        adb: adb,
        device: serial,
        avd: avd,
      );
      final row = (result['devices'] as List).single as Json;
      state = row['state'] as String;
      if (row['serial'] != serial ||
          (online && avd != null && row['avd'] != avd)) {
        state = 'mismatch';
      }
    } catch (e) {
      state = 'error';
      error = e is FormatException ? e.message : '请检查 ADB 程序和模拟器。';
    }
    // Bounded backoff while a VM is off. An explicit retry bypasses the delay.
    const intervals = [12, 4, 8, 16, 32, 60];
    _failures = online ? 0 : (_failures + 1).clamp(1, intervals.length - 1);
    _next = DateTime.now().add(Duration(seconds: intervals[_failures]));
  }
}
