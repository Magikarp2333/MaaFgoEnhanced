import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:path/path.dart' as p;

import 'session.dart';
import 'update_panel.dart';

// Only accept an affirmative idle snapshot from every configured instance.
// While this runs LocalSession rejects new work, including jobs waiting on ADB.
Future<List<Json>?> idleProfiles(
  Gateway api,
  List<Json> devices,
  bool multi,
) async {
  if (devices.isEmpty) return null;
  final List<Json> profiles;
  if (multi) {
    final queue = await api.call('queue_status', {});
    if (queue case {'queued': [], 'active': []}) {
      profiles = rows((await api.call('instances', {}))['instances']);
    } else {
      return null;
    }
    if (profiles.length != devices.length ||
        !setEquals(
          profiles.map((p) => p['instance']).toSet(),
          devices.map((d) => d['instance']).toSet(),
        )) {
      return null;
    }
  } else {
    profiles = [
      {
        for (final key in ['projectRoot', 'device', 'window'])
          key: devices.single[key],
        ...await api.call('status', {}),
      },
    ];
  }
  for (final d in profiles) {
    if (!const {
          'idle',
          'completed',
          'stopped',
          'failed',
        }.contains(d['status']) ||
        d['ticket'] != null ||
        d['projectRoot'] is! String ||
        d['cleanupPending'] == true ||
        d['farmRunning'] == true ||
        d['lockUnavailable'] == true ||
        d['externalBusy'] == true) {
      return null;
    }
  }
  return [
    for (final d in profiles)
      {
        'projectRoot': d['projectRoot'],
        'device': d['device'],
        'window': d['window'],
      },
  ];
}

class UpdatePermit {
  UpdatePermit(this.profiles, this.workers, this.release, this.exit);
  final List<Json> profiles;
  final List<int> workers;
  final VoidCallback release;
  final Future<void> Function() exit;
}

class DesktopUpdates extends ChangeNotifier {
  DesktopUpdates(this.reserve);

  final Future<UpdatePermit?> Function() reserve;
  UpdatePhase phase = UpdatePhase.unavailable;
  String version = '源码版', channel = 'stable', message = '';
  bool automatic = true;
  Json? release;
  String? get target => release?['meta']['version'] as String?;
  double? progress;
  late String _python, _script;
  late File _preferences;
  Timer? _timer, _retry;
  Process? _process;
  UpdatePermit? _permit;
  bool _closed = false, _reserving = false;
  int _generation = 0;

  void _show(UpdatePhase next, [String detail = '']) {
    if (_closed) return;
    phase = next;
    message = detail;
    notifyListeners();
  }

  void start(String root, String data) {
    if (_timer != null || _closed) return;
    final manifest = File(p.join(root, 'desktop-version.json'));
    if (!manifest.existsSync() || !(Platform.isMacOS || Platform.isWindows)) {
      _show(UpdatePhase.unavailable, '请安装桌面发行版以启用自动更新。');
      return;
    }
    try {
      version = jsonDecode(manifest.readAsStringSync())['version'] as String;
      _python = p.join(
        root,
        'python',
        Platform.isWindows ? 'python.exe' : 'python3',
      );
      _script = p.join(root, 'console', 'desktop_update.py');
      _preferences = File(p.join(data, 'config', 'desktop-updates.json'));
      final prefs = _preferences.existsSync()
          ? jsonDecode(_preferences.readAsStringSync()) as Json
          : <String, dynamic>{};
      automatic = prefs['automatic'] != false;
      if (prefs['channel'] == 'preview') channel = 'preview';
      _timer = Timer.periodic(const Duration(hours: 12), (_) {
        if (automatic) check();
      });
      if (prefs['pending'] != null) {
        final success = prefs['pending'] == version;
        _save();
        _show(
          success ? UpdatePhase.idle : UpdatePhase.error,
          success ? '已更新到 $version。' : '上次更新未完成，当前仍为 $version。请检查目录权限后重试。',
        );
      } else {
        _show(UpdatePhase.idle);
        if (automatic) unawaited(check());
      }
    } catch (_) {
      _show(UpdatePhase.unavailable, '无法读取版本信息或更新设置，请检查安装文件和数据目录。');
    }
  }

  void _save({String? pending}) {
    _preferences.parent.createSync(recursive: true);
    final tmp = File('${_preferences.path}.$pid.tmp');
    tmp.writeAsStringSync(
      jsonEncode({
        'automatic': automatic,
        'channel': channel,
        'pending': ?pending,
      }),
      flush: true,
    );
    tmp.renameSync(_preferences.path);
  }

  void configure({bool? enabled, String? source}) {
    final previous = (automatic, channel);
    automatic = enabled ?? automatic;
    channel = source ?? channel;
    try {
      _save();
    } on IOException {
      automatic = previous.$1;
      channel = previous.$2;
      _show(UpdatePhase.error, '无法保存更新设置，请检查数据目录权限。');
      return;
    }
    if (source != null) {
      release = null;
      _show(UpdatePhase.idle);
    } else {
      notifyListeners();
    }
    if (automatic && (enabled == true || source != null)) unawaited(check());
  }

  List<String> _args(String operation) => [
    '-I',
    '-B',
    '-X',
    'utf8',
    _script,
    operation,
  ];

  Future<Json> _run(String operation, [List<String> args = const []]) async {
    final result = await Process.run(
      _python,
      [..._args(operation), ...args],
      stdoutEncoding: utf8,
      stderrEncoding: utf8,
      workingDirectory: Directory.systemTemp.path,
    );
    final data = jsonDecode(result.stdout as String) as Json;
    if (data['event'] == 'error') throw FormatException(data['message']);
    if (result.exitCode != 0) throw const FormatException('更新服务暂不可用。');
    return data;
  }

  Future<void> check() async {
    if (_closed ||
        !const {
          UpdatePhase.idle,
          UpdatePhase.current,
          UpdatePhase.error,
          UpdatePhase.available,
        }.contains(phase)) {
      return;
    }
    final id = ++_generation;
    release = null;
    _show(UpdatePhase.checking);
    try {
      final data = await _run('check', [channel]);
      if (id != _generation) return;
      release = data['release'] as Json?;
      _show(release == null ? UpdatePhase.current : UpdatePhase.available);
    } catch (e) {
      if (id == _generation) {
        _show(
          UpdatePhase.error,
          e is FormatException ? e.message : '检查失败，请稍后再试。',
        );
      }
    }
  }

  void _unlock() {
    _permit?.release();
    _permit = null;
  }

  void _stop() {
    ++_generation;
    _retry?.cancel();
    _unlock();
    unawaited(_process?.stdin.close().catchError((_) {}));
    _process = null;
  }

  void cancel() {
    if (phase == UpdatePhase.installing) return;
    _stop();
    _show(UpdatePhase.available, '已取消更新，当前版本和任务保持不变。');
  }

  Future<void> _tryInstall(int id) async {
    if (_reserving || _permit != null || id != _generation) return;
    _reserving = true;
    try {
      final permit = await reserve();
      if (permit == null) return;
      if (id != _generation) {
        permit.release();
        return;
      }
      _permit = permit;
      _process!.stdin.writeln(
        jsonEncode({
          'command': 'install',
          'profiles': permit.profiles,
          'workers': permit.workers,
        }),
      );
      await _process!.stdin.flush();
    } catch (_) {
      _unlock();
      if (id == _generation) _show(UpdatePhase.waiting, '暂时无法确认空闲状态，稍后自动重试。');
    } finally {
      _reserving = false;
    }
  }

  Future<void> install() async {
    if (phase != UpdatePhase.available || release == null) return;
    final id = ++_generation;
    progress = null;
    _show(UpdatePhase.downloading);
    try {
      final python = Platform.isWindows
          ? (await _run('runtime'))['python'] as String
          : _python;
      final job = await Process.start(
        python,
        [..._args('install'), channel, release!['sha256'] as String, '$pid'],
        workingDirectory: Directory.systemTemp.path,
        mode: ProcessStartMode.detachedWithStdio,
      );
      unawaited(job.stderr.drain<void>());
      job.stdin.done.catchError((_) {});
      if (id != _generation) {
        await job.stdin.close();
        return;
      }
      _process = job;
      await for (final line
          in job.stdout
              .transform(utf8.decoder)
              .transform(const LineSplitter())) {
        if (id != _generation) return;
        final row = jsonDecode(line) as Json;
        switch (row['event']) {
          case 'progress':
            progress = row['received'] / row['total'];
            _show(UpdatePhase.downloading);
          case 'preparing':
            _show(UpdatePhase.preparing);
          case 'ready':
            _show(UpdatePhase.waiting);
            _retry = Timer.periodic(
              const Duration(seconds: 5),
              (_) => _tryInstall(id),
            );
            unawaited(_tryInstall(id));
          case 'busy':
            _unlock();
            _show(UpdatePhase.waiting, '其他任务正在使用设备，结束后将自动更新。');
          case 'armed':
            final permit = _permit!;
            _retry?.cancel();
            _save(pending: target);
            _show(UpdatePhase.installing);
            job.stdin.writeln('exit');
            await job.stdin.flush();
            await permit.exit();
            return;
          case 'error':
            throw FormatException(row['message']);
        }
      }
      throw const FormatException('更新服务意外退出，请重新检查更新。');
    } catch (e) {
      if (id != _generation) return;
      _stop();
      _show(
        UpdatePhase.error,
        e is FormatException ? e.message : '更新失败，请检查网络、磁盘空间和目录权限。',
      );
    }
  }

  @override
  void dispose() {
    _closed = true;
    _timer?.cancel();
    _stop();
    super.dispose();
  }
}
