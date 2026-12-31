import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:path/path.dart' as p;

import 'adb.dart';

typedef Json = Map<String, dynamic>;
Json copyJson(Json data) => jsonDecode(jsonEncode(data)) as Json;
List<Json> rows(dynamic value) => (value as List? ?? []).cast<Json>();

abstract interface class Gateway {
  Future<Json> call(String name, Json args);
  Future<Json> catalog(Json device);
  String? portrait(int id, bool equip);
  Future<void> close();
}

abstract interface class WorkshopGateway {
  Future<Json> workshop(Json device, String method, Json args);
}

abstract interface class ToolDirectory {
  Future<Map<String, Json>> toolSchemas();
}

abstract interface class AdbConnections {
  AdbLink? linkFor(Json device);
}

class LocalSession
    implements Gateway, WorkshopGateway, ToolDirectory, AdbConnections {
  final _links = <String, AdbLink>{};

  @override
  AdbLink? linkFor(Json device) {
    final link = _links[device['instance']];
    return link != null && link.serial == device['device'] ? link : null;
  }

  Future<Json> queryAdb({
    required String op,
    String? adb,
    String? device,
    String? avd,
  }) {
    if (_closed) throw StateError('本地服务已关闭');
    return _activity(
      () => runAdbQuery(_python, _root, {
        'op': op,
        'adb': ?adb,
        'device': ?device,
        'avd': ?avd,
      }, workingDirectory: _data),
    );
  }

  Future<Map<String, Json>>? _schemas;
  void invalidateSchemas() => _schemas = null;

  @override
  Future<Map<String, Json>> toolSchemas() => _schemas ??= _discover();

  Future<Map<String, Json>> _discover() async {
    try {
      final response = await _request('tools/list', {});
      return {
        for (final tool in rows(response['tools']))
          tool['name'] as String: tool,
      };
    } catch (_) {
      _schemas = null;
      rethrow;
    }
  }

  final _editors = <String, Future<LocalSession>>{};

  @override
  Future<Json> workshop(Json device, String method, Json args) => _activity(
    () async {
      if (_closed) throw StateError('本地服务已关闭');
      final root = device['projectRoot'] as String;
      final layer = device['layer'] == 'jp' ? 'jp' : 'cn';
      // A slow public catalogue connection must never hold up BOX edits,
      // resource confirmations or the live chat cancellation channel.
      const lookups = {
        'publicLookup',
        'aiQuests',
        'aiTeams',
        'teams',
        'events',
        'eventQuests',
        'refreshQuestIndex',
        'currentQuestTeams',
        'importSource',
        'card',
      };
      final lookup = lookups.contains(method);
      final key = jsonEncode([root, layer, lookup]);
      final task = _editors.putIfAbsent(key, () async {
        final process = await Process.start(_python, [
          '-B',
          '-X',
          'utf8',
          p.join(_root, 'console', 'workshop_service.py'),
          root,
          layer,
        ], workingDirectory: _data);
        return LocalSession._(process, _python, _images, _root, _data, null);
      });
      LocalSession? editor;
      try {
        editor = await task;
        if (!lookup) return await editor._request(method, args);
        try {
          return await editor
              ._request(method, args)
              .timeout(const Duration(seconds: 50));
        } on TimeoutException {
          // Only this read-only worker may be discarded. A retry starts afresh.
          editor._process.kill();
          editor._disconnect();
          throw const FormatException('公开资料查询超时，请检查网络后重试。当前草稿已保留。');
        }
      } finally {
        if ((editor == null || editor._closed) &&
            identical(_editors[key], task)) {
          _editors.remove(key);
        }
      }
    },
  );

  Future<String?> pickFile(String kind, {String? save}) => _activity(() async {
    final process = await Process.run(
      _python,
      [
        '-B',
        '-X',
        'utf8',
        p.join(_root, 'console', 'file_dialog.py'),
        kind,
        ?save,
      ],
      workingDirectory: _data,
      stdoutEncoding: utf8,
      stderrEncoding: utf8,
    );
    if (process.exitCode != 0) throw const FormatException('系统文件选择器不可用');
    return jsonDecode(process.stdout as String) as String?;
  });

  LocalSession._(
    this._process,
    this._python,
    this._images,
    this._root,
    this._data,
    this.manifest,
  ) {
    _process.stdout
        .transform(utf8.decoder)
        .transform(const LineSplitter())
        .listen(_receive, onError: (_) => _disconnect(), onDone: _disconnect);
    // Do not mirror the agent's diagnostics or paths in the interface.
    _process.stderr.drain<void>();
    _process.stdin.done.catchError((Object _) => _disconnect());
  }

  final Process _process;
  final String _python;
  final String _images, _root, _data;
  final File? manifest;
  final _pending = <int, Completer<Json>>{};
  int _seq = 0;
  bool _closed = false;
  String get programRoot => _root;
  String get dataRoot => _data;
  bool _updating = false;
  int _activities = 0;

  Future<T> _activity<T>(Future<T> Function() operation) async {
    if (_updating) throw StateError('正在更新，请稍后重试。');
    _activities++;
    try {
      return await operation();
    } finally {
      _activities--;
    }
  }

  Future<List<int>?> reserveUpdate() async {
    if (_closed ||
        _updating ||
        _pending.isNotEmpty ||
        _activities != 0 ||
        _links.values.any((link) => link.busy)) {
      return null;
    }
    _updating = true;
    final workers = [_process.pid];
    try {
      for (final future in _editors.values) {
        final worker = await future;
        if (worker._pending.isNotEmpty ||
            (await worker._request('updateBusy', {}))['busy'] != false) {
          _updating = false;
          return null;
        }
        workers.add(worker._process.pid);
      }
      return workers;
    } catch (_) {
      _updating = false;
      rethrow;
    }
  }

  void releaseUpdate() => _updating = false;

  static Directory _projectRoot(Directory root) {
    bool project(Directory dir) =>
        File(p.join(dir.path, 'agent', 'project_mcp.py')).existsSync();
    while (!project(root) && root.path != root.parent.path) {
      root = root.parent;
    }
    if (!project(root)) root = Directory.current;
    if (!project(root) && project(root.parent)) root = root.parent;
    if (!project(root)) throw const FormatException('请在 Enhanced 工程目录中启动控制台');
    return root;
  }

  static Future<String> _macData(String root, String python) async {
    final script = p.join(root, 'console', 'macos_data.py');
    if (!File(python).existsSync() || !File(script).existsSync()) {
      throw const FormatException('应用缺少运行文件，请从 DMG 重新复制整个应用。');
    }
    final result = await Process.run(
      python,
      ['-I', '-B', script],
      stdoutEncoding: utf8,
      stderrEncoding: utf8,
    );
    final path = (result.stdout as String).trimRight();
    if (result.exitCode != 0 ||
        !p.isAbsolute(path) ||
        !Directory(path).existsSync()) {
      final error = (result.stderr as String).trim();
      throw FormatException(error.isEmpty ? '无法准备 MaaFgo 用户数据目录。' : error);
    }
    return path;
  }

  static Future<LocalSession> connect(
    List<String> args, {
    String? executable,
  }) async {
    String? option(String flag) {
      final i = args.indexOf(flag);
      if (i < 0) return null;
      if (i + 1 >= args.length) throw FormatException('请指定 $flag 的值');
      return args[i + 1];
    }

    // A release may be renamed, moved or placed inside another project. Never
    // search its ancestors for code or write configuration into its bundle.
    final bin = File(executable ?? Platform.resolvedExecutable).parent;
    final payload = Directory(p.join(bin.parent.path, 'Resources', 'MaaFgo'));
    final packaged = Platform.isMacOS && payload.existsSync();
    final root = packaged ? payload : _projectRoot(bin);
    final pythonName = Platform.isWindows ? 'python.exe' : 'python3';
    final bundled = p.join(root.path, 'python', pythonName);
    final data = packaged ? await _macData(root.path, bundled) : root.path;
    final explicit = option('--instances');
    final manifest = File(
      explicit ?? p.join(data, 'config', 'gui-instances.json'),
    ).absolute;
    if (explicit != null && !manifest.existsSync()) {
      throw const FormatException('找不到指定的实例配置');
    }
    final multi = manifest.existsSync();
    final environments = [
      bundled,
      for (final venv in ['.venv', 'venv'])
        p.join(
          root.path,
          venv,
          Platform.isWindows ? 'Scripts' : 'bin',
          pythonName,
        ),
    ];
    final source = multi ? await manifest.readAsString() : null;
    final profiles = source == null
        ? <Json>[]
        : rows(jsonDecode(source)['instances']);
    if (multi) {
      for (final instance in profiles) {
        environments.add(
          p.join(
            manifest.parent.path,
            instance['root'] as String,
            'python',
            pythonName,
          ),
        );
      }
    }
    final python = packaged
        ? bundled
        : option('--python') ??
              environments.firstWhere(
                (s) => File(s).existsSync(),
                orElse: () => Platform.isWindows ? 'python' : 'python3',
              );
    final process = await Process.start(python, [
      '-B',
      '-X',
      'utf8',
      p.join(root.path, 'console', 'stdio_host.py'),
      if (multi) ...['--instances', manifest.path],
    ], workingDirectory: data);
    final base = Directory(p.join(root.path, 'assets', 'resource')).existsSync()
        ? 'assets'
        : '';
    final session = LocalSession._(
      process,
      python,
      p.join(root.path, base, 'resource', 'base', 'image'),
      root.path,
      data,
      explicit == null ? manifest : null,
    );
    try {
      final hello = await session._request('initialize', {
        'protocolVersion': '2025-06-18',
        'capabilities': <String, dynamic>{},
        'clientInfo': {'name': 'maafgo-console', 'version': '0.1.0'},
      });
      if (hello['serverInfo']?['name'] != 'maafgo-enhanced') {
        throw const FormatException('服务不匹配');
      }
      if (multi && await manifest.readAsString() != source) {
        throw const FormatException('启动期间实例配置发生变化，请重新连接。');
      }
      // Use the manifest accepted for this session, never a pathname reread
      // from disk during a timer tick. Missing executables remain preview-only.
      for (final row in profiles) {
        if (row['adb'] == null || row['device'] == null) continue;
        final path = p.join(manifest.parent.path, row['adb'] as String);
        if (!File(path).existsSync()) continue;
        session._links[row['alias']] = AdbLink(
          session.queryAdb,
          adb: path,
          serial: row['device'],
          avd: row['avd'],
          automatic: row['autoReconnect'] == true,
        );
      }
      session._send({'method': 'notifications/initialized'});
      return session;
    } catch (_) {
      await session.close();
      rethrow;
    }
  }

  void _disconnect() {
    _closed = true;
    for (final request in _pending.values) {
      request.completeError(StateError('本地服务中断，请核对实例配置和设备状态。请勿重复启动。'));
    }
    _pending.clear();
  }

  void _receive(String line) {
    try {
      final reply = jsonDecode(line) as Json;
      final id = reply['id'];
      final error = reply['error'];
      if (error != null) {
        _pending
            .remove(id)
            ?.completeError(FormatException(error['message'] ?? '服务请求失败'));
      } else {
        final result = reply['result'] as Json;
        _pending.remove(id)?.complete(result);
      }
    } catch (_) {
      _disconnect();
    }
  }

  void _send(Json message) {
    if (_closed) throw StateError('服务未连接，请核对实例配置并重新打开控制台');
    _process.stdin.add(
      utf8.encode('${jsonEncode({'jsonrpc': '2.0', ...message})}\n'),
    );
  }

  Future<Json> _request(String method, Json params) async {
    final id = ++_seq;
    final response = Completer<Json>();
    _pending[id] = response;
    try {
      _send({'id': id, 'method': method, 'params': params});
      return await response.future.timeout(
        const Duration(seconds: 95),
        onTimeout: () => throw TimeoutException('请求超时，请先核对设备和运行记录。'),
      );
    } finally {
      _pending.remove(id);
    }
  }

  @override
  Future<Json> call(String name, Json args) async {
    // Only perform a connection check before dispatch. Never retry the job
    // itself, or interrupt a worker to handle a queued request.
    if (name == 'start_job' ||
        name == 'capture_battle' ||
        name == 'capture_quest') {
      final link = _links[args['instance']];
      if (link != null && link.automatic) {
        await link.reconnect();
        if (!link.online) throw FormatException(link.detail);
      }
    }
    if (_updating &&
        !const {'queue_status', 'instances', 'status'}.contains(name)) {
      throw StateError('正在更新，请稍后重试。');
    }
    final result = await _request('tools/call', {
      'name': name,
      'arguments': args,
    });
    final data = result['structuredContent'] as Json;
    if (result['isError'] == true) {
      throw FormatException(data['message'] ?? '操作失败');
    }
    return data;
  }

  Future<void> validateManifest(File file) async {
    final host = p.join(_root, 'console', 'stdio_host.py');
    final result = await Process.run(_python, [
      '-B',
      '-X',
      'utf8',
      host,
      '--instances',
      file.path,
      '--print-config',
      'json',
    ], workingDirectory: _data);
    if (result.exitCode != 0) {
      throw const FormatException('无法加载该配置，请核对设备地址、程序路径和实例目录。');
    }
  }

  @override
  Future<Json> catalog(Json device) => _activity(() async {
    final result = await Process.run(
      _python,
      [
        '-B',
        '-X',
        'utf8',
        p.join(_root, 'console', 'workshop_catalog.py'),
        device['projectRoot'] as String,
      ],
      workingDirectory: _data,
      stdoutEncoding: utf8,
      stderrEncoding: utf8,
    );
    if (result.exitCode != 0) {
      throw const FormatException('读取离线图鉴失败，请核对当前实例的资源文件。');
    }
    return jsonDecode(result.stdout as String) as Json;
  });

  @override
  String? portrait(int id, bool equip) {
    final path = p.join(
      _images,
      equip ? 'EquipFaces/team' : 'servant_face',
      'f_${id}0.png',
    );
    return File(path).existsSync() ? path : null;
  }

  @override
  Future<void> close() async {
    for (final task in _editors.values.toList()) {
      try {
        await (await task).close();
      } on ProcessException {
        /* Failed to start. */
      }
    }
    _editors.clear();
    try {
      await _process.stdin.close();
    } on IOException {
      /* Already disconnected. */
    }
    _disconnect();
  }
}
