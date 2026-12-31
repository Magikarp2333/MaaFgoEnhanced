import 'dart:async';

import 'package:flutter/foundation.dart'
    show TargetPlatform, defaultTargetPlatform;
import 'package:material_ui/material_ui.dart';

import 'session.dart';
import 'tasks.dart';
import 'widgets.dart';
import 'workshop/fields.dart';
import 'workshop/model.dart';
import 'workshop/panels.dart';

Future<void> showComponents(BuildContext context, WorkshopModel book) async {
  if (!book.native) return;
  await sheet<void>(
    context,
    'Chaldea 与 Laplace',
    (_, _) => _Components(book),
    width: 598,
  );
}

String _bytes(int n) {
  if (n < 1000) return '$n B';
  if (n < 1000000) return '${(n / 1000).toStringAsFixed(1)} KB';
  return '${(n / 1000000).toStringAsFixed(1)} MB';
}

String _shortRevision(String value) =>
    value.length > 8 ? value.substring(0, 8) : value;

class _Components extends StatefulWidget {
  const _Components(this.book);
  final WorkshopModel book;

  @override
  State<_Components> createState() => _ComponentsState();
}

class _ComponentsState extends State<_Components> {
  Json? status;
  String? error;
  Timer? timer;
  bool busy = false;
  int request = 0;

  @override
  void initState() {
    super.initState();
    send('status');
  }

  @override
  void dispose() {
    // The host owns the download. Closing this view only stops polling.
    timer?.cancel();
    super.dispose();
  }

  Future<void> send(String action, {String? kind, bool? enabled}) async {
    if (busy) return;
    timer?.cancel();
    // A cancel may supersede an in-flight poll. Ignore its older response.
    final seq = ++request;
    if (action != 'status' || error != null) setState(() => busy = true);
    try {
      final next = await widget.book.tool('components', {
        'action': action,
        'kind': ?kind,
        'enabled': ?enabled,
      });
      if (!mounted || seq != request) return;
      final firstRead = status == null && action == 'status';
      setState(() {
        busy = false;
        status = next;
        error = null;
      });
      if (next['job']['running'] == true) {
        timer = Timer(const Duration(milliseconds: 700), () => send('status'));
      } else if (firstRead &&
          next['update']?['enabled'] == true &&
          next['update']?['due'] == true) {
        // Check once on entry. A completed/cancelled job or a polling
        // response must not immediately trigger another automatic check.
        await send('autoUpdate');
      }
    } catch (e) {
      if (!mounted || seq != request) return;
      setState(() {
        busy = false;
        error = message(e);
      });
    }
  }

  bool get canStart =>
      !busy && status!['job']['running'] != true && error == null;

  bool failed(String kind) =>
      status!['job']['kind'] == kind && status!['job']['state'] == 'failed';

  Widget openFolder(String kind, String label) => Tooltip(
    message: status![kind]['path'],
    child: action(
      label,
      canStart ? () => send('open', kind: kind) : null,
      icon: Icons.folder_open_rounded,
    ),
  );

  Widget issue(Json item) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    spacing: 4,
    children: [
      Text(item['issue'], style: TextStyle(color: bad)),
      SelectableText(item['path'], style: caption),
    ],
  );

  Widget recheck() => action(
    '重新检查',
    canStart ? () => send('status') : null,
    icon: Icons.refresh,
  );

  List<Widget> jobStatus(Json job) {
    if (job['running'] != true) {
      return [
        if (job['state'] == 'failed' || job['state'] == 'cancelled')
          Text(
            job['message'],
            style: TextStyle(color: job['state'] == 'failed' ? bad : muted),
          )
        else if (job['kind'] == 'update' &&
            job['state'] == 'done' &&
            job['message'] != '')
          Text(job['message'], style: strong),
      ];
    }
    final int total = job['total'], received = job['received'];
    // Downloads can finish well before compilation and the startup check.
    final fraction = total > received && total > 0 ? received / total : null;
    final canceling = job['state'] == 'canceling';
    return [
      Text(job['message'], style: strong),
      LinearProgressIndicator(value: fraction, borderRadius: small),
      if (fraction != null)
        Text(
          '${_bytes(received)} / ${_bytes(total)}  ·  ${(fraction * 100).floor()}%',
          style: caption,
        ),
      flow([
        action(
          canceling ? '正在取消' : '取消任务',
          busy || canceling ? null : () => send('cancel'),
          icon: Icons.close_rounded,
        ),
        Text('关闭此窗口后任务会继续，请保持控制台运行。', style: caption),
      ]),
    ];
  }

  Widget sourceUpdates(Json update) {
    final Json job = status!['job'];
    final selected = job['kind'] == 'update';
    final active = selected && job['running'] == true;
    final saved = update['ready'] == true;
    final String tag = update['tag'] ?? '', revision = update['revision'] ?? '';
    final int lastCheck = update['lastCheck'] ?? 0;
    return Material(
      color: sky,
      borderRadius: small,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(14, 4, 14, 12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 6,
          children: [
            SwitchListTile.adaptive(
              contentPadding: EdgeInsets.zero,
              dense: true,
              title: Text('自动更新 Chaldea 源码', style: strong),
              value: update['enabled'] == true,
              onChanged: canStart
                  ? (value) => send('setAutoUpdate', enabled: value)
                  : null,
            ),
            Text(
              '开启后立即检查，此后打开本面板时每天最多自动检查一次。'
              '已适配的版本通过校验后自动编译并启用。未适配的版本只保存 ZIP，保留当前引擎。',
              style: caption,
            ),
            Text('关卡数据单独更新，普通活动本通常无需重新编译。', style: caption),
            if (tag.isNotEmpty)
              Tooltip(
                message: revision,
                child: Text(
                  [
                    '${saved ? '已保存源码' : '检测到版本'} $tag',
                    if (revision.isNotEmpty) _shortRevision(revision),
                    update['compatible'] == true ? '已适配' : '暂未适配',
                  ].join('  ·  '),
                  style: strong,
                ),
              ),
            if (selected) ...jobStatus(job),
            if (!active)
              flow([
                action(
                  '立即更新源码',
                  canStart ? () => send('start', kind: 'update') : null,
                  icon: Icons.cloud_download_outlined,
                ),
                if (saved)
                  action(
                    '打开更新源码目录',
                    canStart ? () => send('open', kind: 'update') : null,
                    icon: Icons.folder_open_rounded,
                  ),
                if (lastCheck > 0)
                  Text('上次检查 ${clockText(lastCheck)}', style: caption),
              ]),
          ],
        ),
      ),
    );
  }

  Widget bridge() {
    final Json item = status!['bridge'], source = status!['source'];
    final Json job = status!['job'];
    final String revision = status!['revision'];
    final bool ready = item['ready'], saved = source['ready'];
    final blocked = item['issue'] != '' || source['issue'] != '';
    final selected = job['kind'] != 'runtime' && job['kind'] != 'update';
    final active = selected && job['running'] == true;
    final title = saved ? '编译并加载' : '下载源码并编译';
    return stack([
      flow([
        Icon(Icons.code_rounded, color: sea),
        Text('Laplace 普通回放', style: heading),
        if (ready)
          const Pill('已启用', dot: true)
        else if (!blocked && !active)
          Text('需下载约 ${_bytes(item['size'])}', style: caption),
      ]),
      Text(
        ready
            ? '自动配队已默认使用本机编译的 Laplace 回放普通关卡。冠位关卡需另装引擎。'
            : 'Enhanced 在本机编译 Chaldea 官方源码，自检通过后自动启用普通关卡配队与回放。冠位关卡需另装引擎。',
      ),
      Tooltip(
        message: revision,
        child: Text(
          '${ready ? '当前引擎' : '编译版本'}  ·  Chaldea ${_shortRevision(revision)}  ·  AGPL-3.0  ·  SHA-256 校验',
          style: caption,
        ),
      ),
      Text(
        saved
            ? '已校验本地源码 ZIP。公开战斗常量来自 GitHub 的 chaldea-center/chaldea-data。'
            : '来源为 GitHub 的 chaldea-center/chaldea 官方源码和 chaldea-data 公开战斗常量。',
        style: caption,
      ),
      if (selected) ...jobStatus(job),
      if (item['issue'] != '') issue(item),
      if (source['issue'] != '') issue(source),
      if (!active)
        flow([
          if (ready)
            openFolder('bridge', '打开编译目录')
          else if (!blocked)
            FilledButton.icon(
              icon: Icon(saved ? Icons.build_outlined : Icons.download_rounded),
              onPressed: canStart ? () => send('start', kind: 'bridge') : null,
              label: Text(failed('bridge') ? '重试$title' : title),
            ),
          if (saved && status!['update']?['ready'] != true)
            openFolder('source', '打开源码目录')
          else if (!saved && source['issue'] == '')
            Tooltip(
              message: '仅保存 ZIP，约 ${_bytes(source['size'])}，不编译。',
              child: TextButton(
                onPressed: canStart
                    ? () => send('start', kind: 'source')
                    : null,
                child: Text(failed('source') ? '重试下载源码' : '仅下载源码'),
              ),
            ),
          if (blocked) recheck(),
        ]),
      Text(
        '首次使用时，请在「自动配队」中关闭「仅用本地资料」，以便从 Atlas Academy 按需获取缺少的公开资料。',
        style: caption,
      ),
    ]);
  }

  Widget compatibility() {
    final Json item = status!['runtime'], job = status!['job'];
    final bool ready = item['ready'];
    final selected = job['kind'] == 'runtime';
    final active = selected && job['running'] == true;
    final origin = defaultTargetPlatform == TargetPlatform.macOS
        ? 'FGO-MAA · GitHub 和 Flutter 官方'
        : 'FGO-MAA · GitHub';
    return group(
      '预编译兼容引擎',
      [
        Text('含适配源码和公开资料，用于普通关卡回放。已启用本地编译版本时优先使用本地版本。'),
        Text('$origin  ·  约 ${_bytes(item['size'])}', style: caption),
        if (selected) ...jobStatus(job),
        if (item['issue'] != '') issue(item),
        if (!active)
          Align(
            alignment: Alignment.centerLeft,
            child: item['issue'] != ''
                ? recheck()
                : ready
                ? openFolder('runtime', '打开兼容引擎目录')
                : action(
                    failed('runtime') ? '重试下载' : '下载并安装',
                    canStart ? () => send('start', kind: 'runtime') : null,
                    icon: Icons.download_rounded,
                  ),
          ),
      ],
      open: active || failed('runtime'),
      note: ready ? '已安装' : null,
    );
  }

  @override
  Widget build(BuildContext context) => stack([
    if (error != null) ...[
      Text(error!, style: TextStyle(color: bad)),
      Align(
        alignment: Alignment.centerLeft,
        child: action(
          '重试读取',
          busy ? null : () => send('status'),
          icon: Icons.refresh,
        ),
      ),
    ],
    if (status == null && error == null) const LinearProgressIndicator(),
    if (status != null) ...[
      if (status!['update'] case final Json update) sourceUpdates(update),
      bridge(),
      compatibility(),
    ],
  ]);
}
