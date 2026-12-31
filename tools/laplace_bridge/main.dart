// Compiled as package:chaldea/maafgo/main.dart in an isolated Chaldea checkout.
import 'dart:convert';
import 'dart:io';

import 'package:chaldea/app/api/atlas.dart';
import 'package:chaldea/generated/l10n.dart';
import 'package:chaldea/models/models.dart';
import 'package:dio/dio.dart';
import 'package:flutter/widgets.dart';

import 'replay.dart';

typedef Json = Map<String, dynamic>;

// The engine owns one database per Dart isolate. The Flutter host must run
// requests serially or create another isolate for a parallel calculation.
bool _running = false;
bool _initialized = false;

Future<void> _init(String? temporaryRoot) async {
  WidgetsFlutterBinding.ensureInitialized();
  await S.load(const Locale('en'));
  final parent = temporaryRoot == null ? Directory.systemTemp : Directory(temporaryRoot);
  // Chaldea remembers its settings path for the life of this isolate. Load
  // defaults from an empty directory once. Replays never persist settings.
  final cache = await parent.createTemp('maafgo-sim-');
  try {
    await db.initiateForTest(testAppPath: cache.path);
    _initialized = true;
  } finally {
    await cache.delete(recursive: true);
  }
}

GameData _snapshot(Json data) {
  Json index(String key, [String id = 'id']) {
    final result = <String, dynamic>{};
    for (final item in (data[key] as List? ?? const []).cast<Json>()) {
      final value = (item[id] as int).toString();
      if (result.containsKey(value)) throw FormatException('重复的 $key 编号 $value');
      result[value] = item;
    }
    return result;
  }

  return GameData.fromJson({
    'constData': data['const_data'] as Json,
    'servants': data['servants'] as List,
    'craftEssences': data['craft_essences'] as List,
    'mysticCodes': index('mystic_codes'),
    'baseSkills': index('base_skills'),
    'baseFunctions': index('base_functions', 'funcId'),
  });
}

Future<Json> _run(Json job, Set<String> missing, String? temporaryRoot) async {
  final request = job['request'] as Json;
  if (request['protocol'] != 4) throw const FormatException('需要协议 4');
  if (!_initialized) await _init(temporaryRoot);
  if (request['mode'] == 'probe') return {'success': true};
  if (request['mode'] != 'manual' || request['quest_data'] != 'quest') {
    throw const FormatException('仅支持指定队伍的逐波回放');
  }

  // A cache miss becomes a request for public data in the response. Only
  // the host can choose to resolve it and submit a new complete snapshot.
  final cache = AtlasApi.cacheManager;
  cache.clearFailed();
  cache.clearMemoryCache();
  AtlasApi.cachedQuestPhases.clear();
  final previous = cache.createDio;
  cache.createDio = () {
    final client = Dio();
    client.interceptors.add(
      InterceptorsWrapper(
        onRequest: (options, handler) {
          missing.add(options.uri.toString());
          handler.reject(DioException(requestOptions: options, message: '离线回放缺少数据'));
        },
      ),
    );
    return client;
  };
  try {
    final data = job['data'] as Json;
    db.gameData = _snapshot(data);
    final quest = QuestPhase.fromJson(data['quest'] as Json);
    final result = await replay(request, quest);
    if (missing.isNotEmpty) {
      result['passed'] = false;
      result['message'] = result['failure'] = '缺少回放资料';
    }
    return {'success': result['passed'] == true, 'manual': result};
  } finally {
    cache.createDio = previous;
    db.gameData = GameData();
  }
}

/// Runs inside either a dedicated mobile Flutter engine or flutter_tester.
/// No request can supply an output path, executable code, or a remote URL.
Future<Map<String, dynamic>> simulate(Map<String, dynamic> job, {String? temporaryRoot}) async {
  final request = job['request'];
  final response = <String, dynamic>{
    'job_id': job['job_id'],
    'input_digest': job['input_digest'],
    'protocol': 4,
    'mode': request is Map ? request['mode'] : null,
    'success': false,
  };
  if (_running) return {...response, 'message': '当前引擎正在回放'};
  _running = true;
  final missing = <String>{};
  try {
    response.addAll(
      await HttpOverrides.runZoned(
        () => _run(job, missing, temporaryRoot),
        createHttpClient: (_) => throw const SocketException('离线计算禁止网络连接'),
      ),
    );
  } catch (error) {
    response['message'] = error.toString();
  } finally {
    _running = false;
  }
  if (missing.isNotEmpty) {
    response['success'] = false;
    response['missing_data'] = missing.toList();
  }
  return response;
}

Future<void> main() async {
  final path = Platform.environment['MAAFGO_LAPLACE_JOB'];
  if (path == null || path.isEmpty) exit(2);
  final input = File(path);
  final result = await simulate(jsonDecode(await input.readAsString()) as Json, temporaryRoot: input.parent.path);
  final output = File.fromUri(input.parent.uri.resolve('result.json'));
  await output.writeAsString(jsonEncode(result), flush: true);
  exit(0);
}
