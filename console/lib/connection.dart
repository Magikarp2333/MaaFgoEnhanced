import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart'
    show defaultTargetPlatform, TargetPlatform;
import 'package:material_ui/material_ui.dart';
import 'package:path/path.dart' as p;

import 'adb.dart';
import 'adb_picker.dart';
import 'session.dart';
import 'tasks.dart';
import 'widgets.dart';
import 'workshop/fields.dart';
import 'workshop/panels.dart';

// Mirrors the CLI enumerations in agent/battle_editor/local_runner.py. The
// backend manifest loader still validates every field before any replacement.
const captureChannels = {
  'Default': '自动选择',
  'EmulatorExtras': '模拟器增强 · EmulatorExtras',
  'Encode': '编码截图 · Encode',
  'EncodeToFileAndPull': '截图拉取 · EncodeToFileAndPull',
  'RawWithGzip': '原始压缩 · RawWithGzip',
  'RawByNetcat': '原始传输 · RawByNetcat',
  'MinicapDirect': 'Minicap 直连',
  'MinicapStream': 'Minicap 视频流',
};
const inputChannels = {
  'Default': '自动选择',
  'EmulatorExtras': '模拟器增强 · EmulatorExtras',
  'AdbShell': 'ADB Shell',
  'MinitouchAndAdbKey': 'Minitouch 与 ADB 按键',
  'Maatouch': 'Maatouch',
};
const _methods = {
  'preview': '仅预览',
  'adb': '安卓设备 · ADB',
  'desktop': 'MXU 桌面配对',
  'window': 'macOS 窗口',
};
const _layers = {'cn': '国服', 'jp': '日服'};
String _method(Json profile) =>
    profile['desktop'] == true || profile['pairingConfigured'] == true
    ? 'desktop'
    : profile['window'] != null
    ? 'window'
    : profile['device'] != null
    ? 'adb'
    : 'preview';
String _binding(Json profile) => [
  _layers[profile['layer'] ?? 'cn'],
  _methods[_method(profile)],
  if (profile['device'] != null) profile['device'],
  if (profile['window'] != null) '#${profile['window']}',
].join('   ·   ');
String _serial(String input) {
  final v = input.toLowerCase();
  final loopback = RegExp(r'^(?:localhost|127\.0\.0\.1|\[::1\]):([0-9]{1,5})$')
      .firstMatch(v);
  return loopback == null ? v : '127.0.0.1:${int.parse(loopback[1]!)}';
}

/// Only the private GUI manifest can be changed. Never inspect external
/// profile files, process environments or desktop authentication tokens.
Future<bool> editConnection(BuildContext context, Workspace w) async {
  final client = w.api;
  if (client is! LocalSession || client.manifest == null) {
    final visible = w.multi
        ? await client.call('instances', {})
        : <String, dynamic>{
            'instances': [w.device],
          };
    if (context.mounted) {
      await sheet<void>(
        context,
        '连接设置 · 只读',
        (ctx, _) => stack([
          Text('当前使用外部实例配置，请在原配置文件中调整。', style: caption),
          if (visible['maxParallel'] != null)
            Text('最多同时运行 ${visible['maxParallel']} 个实例', style: strong),
          for (final row in rows(visible['instances']))
            ListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(nameFor(row['instance'])),
              subtitle: Text(_binding(row)),
              trailing: Pill(stateOf(row), color: muted),
            ),
        ]),
      );
    }
    return false;
  }
  return editProfiles(
    context,
    w,
    client.manifest!,
    client.validateManifest,
    queryAdb: client.queryAdb,
  );
}

String? _source(File file) {
  if (FileSystemEntity.isLinkSync(file.path)) {
    throw const FormatException('实例配置必须使用独立的本地文件。');
  }
  if (!file.existsSync()) return null;
  if (file.lengthSync() > 65536) throw const FormatException('实例配置超过 64 KiB');
  return file.readAsStringSync();
}

Future<bool> editProfiles(
  BuildContext context,
  Workspace w,
  File file,
  Future<void> Function(File) validate, {
  AdbQuery? queryAdb,
}) async {
  const key = 'connection-profiles';
  String scope() => jsonEncode([
    file.absolute.path,
    w.alias,
    w.inventory['account']?['tag'],
    w.device['projectRoot'],
    w.device['layer'],
    w.device['device'],
    w.device['avd'],
    w.device['window'],
  ]);
  final identity = scope();
  final original = _source(file);
  final profileData = original != null
      ? jsonDecode(original) as Json
      : <String, dynamic>{
          'instances': [
            <String, dynamic>{
              'alias': 'local',
              'root': w.device['projectRoot'],
              'layer': w.device['layer'] ?? 'cn',
            },
          ],
          'maxParallel': 1,
        };
  final cached = w.transientForms[key];
  final stale =
      cached != null &&
      (cached['scope'] != identity || cached['source'] != original);
  if (stale) w.transientForms.remove(key);
  final draft = w.transientForms[key];
  final profiles = rows((draft ?? profileData)['instances']).toList();
  int parallel = draft?['maxParallel'] ?? profileData['maxParallel'] ?? 1;
  // Keep unfinished input separate from the validated rows, even when it
  // contains a duplicate alias. The empty key denotes a new profile.
  final editors = Map<String, Json>.from(draft?['editors'] ?? {});
  void remember() {
    if (scope() != identity) return;
    if (editors.isEmpty &&
        parallel == (profileData['maxParallel'] ?? 1) &&
        jsonEncode(profiles) == jsonEncode(profileData['instances'])) {
      w.transientForms.remove(key);
      return;
    }
    w.transientForms[key] = {
      'scope': identity,
      'source': original,
      'instances': profiles,
      'maxParallel': parallel,
      'editors': editors,
    };
  }

  if (!context.mounted) return false;
  return await panel<bool>(context, '连接设置', (ctx, update, run) {
        Future<void> change([int? index, bool detect = false]) async {
          final id = index == null ? '' : profiles[index]['alias'] as String;
          final result = await _profileEditor(
            ctx,
            file.parent,
            profiles,
            index,
            queryAdb: queryAdb,
            detect: detect,
            draft: editors[id],
            onDraft: (value) {
              if (value == null) {
                editors.remove(id);
              } else {
                editors[id] = value;
              }
              remember();
            },
          );
          if (!ctx.mounted) return;
          update(() {
            if (result == null) return;
            editors.remove(id);
            if (index == null) {
              profiles.add(result);
            } else {
              profiles[index] = result;
            }
            remember();
          });
        }

        Future<void> remove(int i) async {
          final accepted = await ask(
            ctx,
            '移除 ${profiles[i]['alias']}？',
            '只移除本控制台的连接记录，保留实例目录、账号数据与方案。',
            '移除记录',
          );
          if (!accepted || !ctx.mounted) return;
          update(() {
            editors.remove(profiles[i]['alias']);
            profiles.removeAt(i);
            if (parallel > profiles.length) parallel = profiles.length;
            remember();
          });
        }

        Future<void> save() async {
          void checkBinding() {
            if (scope() != identity || _source(file) != original) {
              throw const FormatException('连接配置或当前设备已变化，请重新打开设置并核对。');
            }
          }

          checkBinding();
          final doc = <String, dynamic>{
            'instances': profiles,
            'maxParallel': parallel,
          };
          final saved = await saveProfiles(file, original, doc, validate, () async {
            if (!ctx.mounted) return false;
            checkBinding();
            final confirmed =
                await sheet<bool>(
                  ctx,
                  '连接预检通过',
                  (c, _) => stack([
                    Text(
                      '共 ${profiles.length} 个实例   ·   最多并行 $parallel 个',
                      style: strong,
                    ),
                    for (final profile in profiles)
                      group(
                        profile['alias'],
                        [
                          SelectableText(profile['root']),
                          if (profile['adb'] != null) ...[
                            SelectableText(profile['adb']),
                            if (profile['avd'] != null)
                              Text('模拟器名称  ${profile['avd']}'),
                            Text(
                              '自动重连  ${profile['autoReconnect'] == true ? '开启' : '关闭'}',
                            ),
                            Text(
                              '截图  ${captureChannels[profile['capture'] ?? 'Default']}',
                            ),
                            Text(
                              '输入  ${inputChannels[profile['input'] ?? 'Default']}',
                            ),
                          ],
                        ],
                        note: _binding(profile),
                        open: true,
                      ),
                    Text(
                      '已核对配置格式、目录与设备绑定，未连接游戏。重连会运行所列工程的本地程序并重置任务草稿。请确认目录和程序可信、设备对应正确。',
                      style: caption.copyWith(color: amber),
                    ),
                    footer(c, '确认保存并重连', () => Navigator.pop(c, true)),
                  ]),
                  width: 620,
                ) ??
                false;
            if (!confirmed || !ctx.mounted) return false;
            checkBinding();
            return true;
          });
          if (saved) {
            w.transientForms.remove(key);
            if (ctx.mounted) Navigator.pop(ctx, true);
          }
        }

        return stack([
          if (stale)
            Text(
              '连接配置或设备已变化，已跳过旧暂存，请核对当前列表。',
              style: caption.copyWith(color: amber),
            ),
          if (w.transientForms.containsKey(key))
            Text(
              '${draft != null ? '已恢复暂存' : '更改已暂存'}，尚未保存。关闭可在本次会话继续，取消将放弃全部更改。',
              style: caption.copyWith(color: amber),
            ),
          if (editors.isNotEmpty) ...[
            Text('请先将以下编辑应用到列表，或进入编辑后取消。', style: strong),
            flow([
              for (final id in editors.keys)
                action(
                  id.isEmpty ? '继续新增实例' : '继续编辑 $id',
                  () => change(
                    id.isEmpty
                        ? null
                        : profiles.indexWhere((row) => row['alias'] == id),
                  ),
                ),
            ]),
          ],
          Text(
            w.device['sharedRuntime'] == true
                ? '当前实例共用主工程的 Agent 和运行资源，配置与 BOX 单独保存。'
                : '每个实例使用独立的数据目录。仅修改本控制台的连接记录。',
            style: caption,
          ),
          flow([
            SizedBox(
              width: 174,
              child: chooseField<int>(
                '最大并行数',
                parallel,
                {for (int i = 1; i <= profiles.length; i++) i: '$i 个实例'},
                (v) => update(() {
                  parallel = v;
                  remember();
                }),
              ),
            ),
            action(
              '新增实例',
              profiles.length >= 16 ? null : () => change(),
              icon: Icons.add_rounded,
            ),
            Text('${profiles.length} / 16', style: caption),
          ]),
          if (queryAdb != null &&
              profiles.length == 1 &&
              const {'preview', 'adb'}.contains(_method(profiles.single)))
            action('查找模拟器', () => change(0, true), icon: Icons.devices),
          for (final (i, profile) in profiles.indexed)
            Tile(
              border: true,
              selected: profile['alias'] == w.alias,
              tap: () => change(i),
              child: Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('${profile['alias']}', style: strong),
                        Text(_binding(profile), style: caption),
                        Text(
                          profile['root'],
                          style: caption,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ],
                    ),
                  ),
                  IconButton(
                    tooltip: '编辑 ${profile['alias']}',
                    icon: const Icon(Icons.edit_outlined),
                    onPressed: () => change(i),
                  ),
                  IconButton(
                    tooltip: '移除 ${profile['alias']}',
                    icon: const Icon(Icons.remove_circle_outline),
                    onPressed: profiles.length == 1 ? null : () => remove(i),
                  ),
                ],
              ),
            ),
          footer(
            ctx,
            '预检配置',
            editors.isEmpty ? () => run(save) : null,
            onCancel: () {
              w.transientForms.remove(key);
              Navigator.pop(ctx);
            },
          ),
        ]);
      }, width: 700) ??
      false;
}

Future<Json?> _profileEditor(
  BuildContext context,
  Directory base,
  List<Json> profiles,
  int? index, {
  AdbQuery? queryAdb,
  bool detect = false,
  required Json? draft,
  required ValueChanged<Json?> onDraft,
}) {
  final mac = defaultTargetPlatform == TargetPlatform.macOS;
  final saved = index == null ? <String, dynamic>{} : profiles[index];
  final current = draft ?? saved;
  String alias = current['alias'] ?? '',
      root = current['root'] ?? '',
      layer = current['layer'] ?? 'cn',
      mode = current['mode'] ?? (detect ? 'adb' : _method(current)),
      adb = current['adb'] ?? '',
      device = current['device'] ?? '',
      capture = current['capture'] ?? (mac ? 'RawWithGzip' : 'Default'),
      input = current['input'] ?? (mac ? 'AdbShell' : 'Default');
  int? window = current['window'];
  String? error, avd = current['avd'];
  bool autoReconnect = current['autoReconnect'] == true;
  int bindingVersion = 0;
  final others = profiles.where((row) => row != saved);
  void remember() => onDraft({
    'alias': alias,
    'root': root,
    'layer': layer,
    'mode': mode,
    'adb': adb,
    'device': device,
    'avd': avd,
    'capture': capture,
    'input': input,
    'window': window,
    'autoReconnect': autoReconnect,
  });
  String? owner(String serial, String? name) {
    for (final row in others) {
      if ((row['device'] != null &&
              _serial(row['device']) == _serial(serial)) ||
          (name != null && name == row['avd'])) {
        return row['alias'];
      }
    }
    return null;
  }

  return sheet<Json>(context, index == null ? '新增实例' : '编辑实例', (ctx, update) {
    void change(VoidCallback mutate) {
      update(mutate);
      remember();
    }

    void manual({String? path, String? serial}) {
      final nextPath = path?.trim() ?? adb;
      final nextSerial = serial?.trim() ?? device;
      if (nextPath == adb && nextSerial == device) return;
      change(() {
        adb = nextPath;
        device = nextSerial;
        avd = null;
        autoReconnect = false;
        error = null;
      });
    }

    void apply() {
      void reject(String text) => update(() => error = text);
      if (!RegExp(r'^[a-z][a-z0-9_]{0,30}$').hasMatch(alias)) {
        reject('标识用小写字母开头，限 31 位小写字母、数字或下划线。');
        return;
      }
      if (others.any((row) => row['alias'] == alias)) {
        reject('此标识已在使用。');
        return;
      }
      if (root.isEmpty) {
        reject('请填写实例数据目录或完整的增强版工程目录。');
        return;
      }
      if (others.any(
        (row) =>
            p.equals(p.join(base.path, row['root']), p.join(base.path, root)),
      )) {
        reject('该目录已被其他实例使用。');
        return;
      }
      if (mac && mode == 'desktop') {
        reject('MXU 桌面配对仅支持 Windows，请改用 ADB。');
        return;
      }
      if (mode == 'adb') {
        final path = p.join(base.path, adb);
        if (adb.isEmpty ||
            !File(path).existsSync() ||
            !['adb', 'adb.exe'].contains(p.basename(path).toLowerCase())) {
          reject('请填写有效的 adb 或 adb.exe 路径。');
          return;
        }
        if (!RegExp(r'^[a-zA-Z0-9_\[\].:][a-zA-Z0-9_\[\].:-]{0,159}$')
            .hasMatch(device)) {
          reject('请检查设备地址或序列号。');
          return;
        }
        if (owner(device, avd) != null) {
          reject('其他实例已绑定此设备，请核对地址。');
          return;
        }
      }
      if (mode == 'window' &&
          (!mac ||
              (window ?? 0) < 1 ||
              others.any((row) => row['window'] == window))) {
        reject('请填写未被绑定的 macOS 窗口编号。');
        return;
      }
      Navigator.pop(ctx, <String, dynamic>{
        'alias': alias,
        'root': root,
        'layer': layer,
        if (mode == 'adb') ...{
          'adb': adb,
          'device': device,
          'avd': ?avd,
          if (autoReconnect) 'autoReconnect': true,
          'capture': capture,
          'input': input,
        },
        if (mode == 'window') 'window': window,
        if (mode == 'desktop') 'desktop': true,
      });
    }

    return stack([
      Text(
        '${draft == null ? '' : '已恢复上次输入。'}关闭会暂存输入，取消会放弃本条编辑。应用到列表后仍需预检并确认保存。',
        style: caption,
      ),
      line('实例标识', alias, (v) {
        alias = v.trim();
        remember();
      }, key: const ValueKey('alias')),
      line('实例目录', root, (v) {
        root = v.trim();
        remember();
      }, key: const ValueKey('root')),
      chooseField('区服', layer, _layers, (v) => change(() => layer = v)),
      chooseField(
        '连接方式',
        mode,
        {
          for (final entry in _methods.entries)
            if ((mac || entry.key != 'window') &&
                (!mac || entry.key != 'desktop' || mode == 'desktop'))
              entry.key: entry.value,
        },
        (v) => change(() {
          mode = v;
          error = null;
        }),
      ),
      if (mode == 'preview') ...[
        Text('可管理方案与本地图鉴，不绑定游戏设备。', style: caption),
        if (queryAdb != null)
          action(
            '查找模拟器',
            () => change(() => mode = 'adb'),
            icon: Icons.devices,
          ),
      ],
      if (mode == 'desktop')
        Text(
          mac
              ? 'MXU 桌面配对仅支持 Windows，请改用 ADB。'
              : '使用与实例标识对应的已有 MXU 配对。重连后可核对配对状态。此处不读取或填写密钥。',
          style: caption,
        ),
      if (mode == 'window')
        digits(
          'macOS 窗口编号',
          window,
          (v) {
            window = v;
            remember();
          },
          length: 12,
          width: 200,
        ),
      if (mode == 'adb') ...[
        if (queryAdb != null)
          AdbPicker(
            key: const ValueKey('adb-picker'),
            query: queryAdb,
            adb: adb.isEmpty ? '' : p.normalize(p.absolute(base.path, adb)),
            device: device,
            avd: avd,
            owner: owner,
            select: (path, row) => change(() {
              adb = path;
              device = row['serial'];
              avd = row['avd'];
              autoReconnect = true;
              error = null;
              bindingVersion++;
              final layers = row['layers'] as List? ?? const [];
              if (layers.length == 1 && _layers.containsKey(layers.single)) {
                layer = layers.single;
              }
            }),
          ),
        if (adb.isNotEmpty &&
            adb == saved['adb'] &&
            !File(p.join(base.path, adb)).existsSync())
          Text(
            '原 ADB 程序已不可用，请更新路径或切换到仅预览。',
            style: caption.copyWith(color: amber),
          ),
        line(
          'ADB 可执行文件',
          adb,
          (v) => manual(path: v),
          key: ValueKey(('adb', bindingVersion)),
        ),
        line(
          '设备地址或序列号',
          device,
          (v) => manual(serial: v),
          key: ValueKey(('device', bindingVersion)),
        ),
        if (avd != null) Text('绑定模拟器  $avd', style: caption),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('自动重连'),
          subtitle: Text('空闲时只重连当前设备。手动更换路径或地址后需重新开启。', style: caption),
          value: autoReconnect,
          onChanged: adb.isEmpty || device.isEmpty
              ? null
              : (v) => change(() => autoReconnect = v),
        ),
        chooseField(
          '截图通道',
          capture,
          captureChannels,
          (v) => change(() => capture = v),
        ),
        chooseField(
          '输入通道',
          input,
          inputChannels,
          (v) => change(() => input = v),
        ),
      ],
      if (error != null) Text(error!, style: caption.copyWith(color: bad)),
      footer(
        ctx,
        '应用到列表',
        apply,
        onCancel: () {
          onDraft(null);
          Navigator.pop(ctx);
        },
      ),
    ]);
  }, width: 580);
}

/// Stage next to the private file so relative project and executable paths are
/// validated against the right directory. Only replace after a final recheck.
Future<bool> saveProfiles(
  File file,
  String? original,
  Json doc,
  Future<void> Function(File) validate,
  Future<bool> Function() confirm,
) async {
  final text = const JsonEncoder.withIndent('  ').convert(doc);
  if (utf8.encode(text).length > 65536) {
    throw const FormatException('实例配置超过 64 KiB');
  }
  await file.parent.create(recursive: true);
  final tmp = File('${file.path}.${requestId()}.tmp');
  try {
    await tmp.writeAsString(text, flush: true);
    // stdio_host may downgrade a missing ADB to preview at startup. Don't
    // present that fallback as a verified live binding on an edited manifest.
    final missing = rows(doc['instances']).where(
      (e) =>
          e['adb'] != null &&
          !File(p.join(file.parent.path, e['adb'])).existsSync(),
    );
    if (missing.isNotEmpty) {
      throw FormatException(
        '找不到 ${missing.first['alias']} 的 ADB。请更新路径或切换到仅预览。',
      );
    }
    await validate(tmp);
    if (!await confirm()) return false;
    if (_source(file) != original || _source(tmp) != text) {
      throw const FormatException('配置已在其他窗口修改，请重新打开设置。');
    }
    await tmp.rename(file.path);
    return true;
  } finally {
    if (await tmp.exists()) await tmp.delete();
  }
}
