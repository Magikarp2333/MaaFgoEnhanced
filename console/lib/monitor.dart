import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'session.dart';
import 'tasks.dart';
import 'widgets.dart';
import 'workshop/fields.dart';
import 'workshop/model.dart';
import 'workshop/panels.dart';

part 'monitor_damage.dart';
part 'monitor_history.dart';

typedef MonitorConfirmation = Future<void> Function(Json request, Json plan);
const _scenes = {
  'latest': '最新画面',
  'main_battle': '战斗主界面',
  'command_selection': '选卡画面',
};
const _sceneNames = {
  ..._scenes,
  'order_change': '换人',
  'animation': '动画中',
  'victory': '胜利',
  'defeat': '战败',
  'dialog': '对话框',
  'unknown': '未识别',
};
const _icons = {
  'attack_up': '攻击提升图标',
  'sword_minus': '剑形减号',
  'up_arrow': '上箭头',
  'down_arrow': '下箭头',
};
const _colors = {'B': '红卡', 'A': '蓝卡', 'Q': '绿卡'};
String _v(dynamic value, [String suffix = '']) =>
    value == null ? '—' : '$value$suffix';
int? _id(dynamic value) => int.tryParse('$value');
Json? _slot(dynamic entries, int slot, [String key = 'slot']) =>
    rows(entries).where((row) => row[key] == slot).firstOrNull;
String _time(dynamic value) {
  if (value is! num) return '—';
  final seconds = DateTime.fromMillisecondsSinceEpoch((value * 1000).round())
      .second
      .toString()
      .padLeft(2, '0');
  return '${clockText(value)}:$seconds';
}

Widget _section(String title, {String? note, Widget? trailing}) => Row(
  children: [
    Expanded(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title, style: heading),
          if (note != null) Text(note, style: caption),
        ],
      ),
    ),
    ?trailing,
  ],
);
Widget _facts(Map<String, dynamic> values) => Wrap(
  spacing: 24,
  runSpacing: 10,
  children: [
    for (final e in values.entries)
      Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(e.key, style: caption),
          Text(_v(e.value), style: heading),
        ],
      ),
  ],
);
Widget _grid(List<Widget> items) => LayoutBuilder(
  builder: (_, c) {
    final cols = (c.maxWidth / 240).floor().clamp(1, 3);
    return Wrap(
      spacing: 10,
      runSpacing: 10,
      children: [
        for (final item in items)
          SizedBox(width: (c.maxWidth - (cols - 1) * 10) / cols, child: item),
      ],
    );
  },
);
Widget _errorText(String text) =>
    SelectableText(text, style: caption.copyWith(color: bad));

/// The normal monitor is read-only and never calls capture_battle on a timer.
/// An archived view stays pinned to exactly the selected run and scene.
class MonitorPage extends StatelessWidget {
  const MonitorPage(
    this.workspace, {
    required this.confirm,
    this.run,
    super.key,
  });
  final Workspace workspace;
  final MonitorConfirmation confirm;
  final LiveRun? run;
  @override
  Widget build(BuildContext context) => SingleChildScrollView(
    key: ObjectKey(workspace),
    child: _Monitor(workspace, confirm: confirm, run: run),
  );
}

class _Monitor extends StatefulWidget {
  const _Monitor(this.workspace, {this.runId, this.confirm, this.run});
  final Workspace workspace;
  final String? runId;
  final MonitorConfirmation? confirm;
  final LiveRun? run;
  @override
  State<_Monitor> createState() => _MonitorState();
}

class _MonitorState extends State<_Monitor> {
  Workspace get w => widget.workspace;
  bool get archived => widget.runId != null;
  bool get blocked =>
      running(w.device) ||
      pending(w.device) ||
      w.device['externalBusy'] == true ||
      w.device['lockUnavailable'] == true;
  String scene = 'latest';
  int maxAge = 10;
  Json? frame;
  String? error;
  bool busy = false, auto = true;
  Timer? timer, ageTimer;
  num? ageAtRead;
  num? get age => ageAtRead == null ? null : ageAtRead! + (ageTimer?.tick ?? 0);
  late final book = WorkshopModel(w);

  @override
  void initState() {
    super.initState();
    unawaited(read());
    if (!archived) {
      timer = Timer.periodic(const Duration(seconds: 3), (_) {
        if (auto &&
            !busy &&
            ModalRoute.of(context)?.isCurrent == true &&
            (running(w.device) || frame?['status'] == 'running')) {
          unawaited(read(background: true));
        }
      });
    }
    unawaited(_loadCatalog());
  }

  Future<void> _loadCatalog() async {
    try {
      await book.loadCatalog();
      if (mounted) setState(() {});
    } catch (_) {
      // Recognition IDs and readings remain useful without the portrait index.
    }
  }

  @override
  void dispose() {
    timer?.cancel();
    ageTimer?.cancel();
    super.dispose();
  }

  // The host reports age at the time of its response. Keep counting locally
  // even when auto-refresh is off, without probing the game or polling the host.
  void showFrame(Json? value) {
    ageTimer?.cancel();
    ageTimer = null;
    frame = value;
    final reported = value?['ageSeconds'];
    final observed = value?['sample']?['observedAt'];
    ageAtRead = reported is num
        ? reported
        : observed is num
        ? (DateTime.now().millisecondsSinceEpoch / 1000 - observed).clamp(
            0,
            double.infinity,
          )
        : null;
    if (!archived && ageAtRead != null) {
      ageTimer = Timer.periodic(const Duration(seconds: 1), (_) {
        if (ModalRoute.of(context)?.isCurrent == true) setState(() {});
      });
    }
  }

  String? historyReason(LiveRun run) {
    if (archived) return '已归档的采样仅供复盘。';
    final device = w.device;
    if (frame?['runId'] != null &&
        device['runId'] != null &&
        frame!['runId'] != device['runId']) {
      return '任务已切换，以下是上一次任务的采样。';
    }
    if (run.stale || device['status'] == 'unreachable') {
      return '当前任务状态待核实，以下是上次读取的采样。';
    }
    if (error != null) return '刷新失败，以下是上次读取的采样。';
    if (!running(device) || run.ending || frame?['status'] != 'running') {
      return '任务已结束或正在结束，以下采样仅供复盘。';
    }
    if (frame?['battleResult'] != null ||
        run.data['progress']?['battleResult'] != null) {
      return '该场战斗已结束，以下采样仅供复盘。';
    }
    if (age == null) return '无法核对采样时间，仅供复盘。';
    if (age! > maxAge) return '采样已超过有效期，仅供复盘。';
    final observed = frame?['sample']?['observedAt'];
    final latest = run.data['progress']?['observedAt'];
    if (observed is num && latest is num && latest > observed) {
      return '任务已有更新的采样，以下是先前画面。';
    }
    if (frame?['stale'] == true || frame?['latest'] == false) {
      return '采样已过期或当前场景已变化，仅供复盘。';
    }
    return null;
  }

  Future<void> read({bool background = false, bool capture = false}) async {
    if (busy) return;
    if (capture) {
      final ok = await ask(
        context,
        archived ? '复核前排身份？' : '读取当前画面？',
        '将连接 ${w.name} 的绑定设备，采集一帧用于本地识别。不会点击游戏或保存这张截图。'
            '${archived ? '仅核对最近一次中断战斗的身份，不能恢复战斗内动作。' : ''}',
        '确认采集',
      );
      if (!mounted || !ok || busy) return;
      if (blocked) {
        toast(context, '设备正在运行或占用，请改看任务采样');
        return;
      }
      auto = false;
    }
    if (!background) {
      setState(() {
        busy = true;
        error = null;
      });
    } else {
      busy = true;
    }
    try {
      final value = await w.call(capture ? 'capture_battle' : 'battle_state', {
        if (widget.runId != null) 'runId': widget.runId,
        if (!capture) ...{'scene': scene, 'maxAgeSeconds': maxAge},
      });
      if (!mounted) return;
      showFrame(value);
      error = null;
    } catch (e) {
      if (!mounted) return;
      // A temporary polling error does not invalidate the last observation.
      // Never show a previous scene for a failed manual scene change.
      if (!background) showFrame(null);
      error = message(e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> ageLimit() async {
    final answer = await prompt(
      context,
      '采样有效期',
      '$maxAge',
      note: '填写 0 到 86400 秒。已结束任务的采样始终只供复盘。',
    );
    if (!mounted || answer == null) return;
    final n = int.tryParse(answer);
    if (n == null || n < 0 || n > 86400) {
      toast(context, '请填写 0 到 86400 之间的整数');
      return;
    }
    maxAge = n;
    await read();
  }

  Future<void> templates() async {
    try {
      final v = await w.call('status_templates');
      if (!mounted) return;
      final names = v['templates'] as List? ?? [];
      await sheet<void>(
        context,
        '状态模板诊断',
        (ctx, _) => stack([
          _facts({
            '本机模板': names.length,
            '读取上限': v['limit'],
            '超出上限': v['overLimit'],
          }),
          Text('内置图形', style: strong),
          flow([
            for (final tag in v['builtins'] ?? [])
              Pill(_icons[tag] ?? tag, color: sea),
          ]),
          if (names.isNotEmpty) ...[
            Text('已加载模板', style: strong),
            SelectableText(names.join('  ·  ')),
          ],
          if ((v['ignored'] as List? ?? []).isNotEmpty)
            _errorText('未加载  ${v['ignored'].join('、')}'),
          if (v['valueProfileError'] != null)
            _errorText(v['valueProfileError']),
          for (final p in rows(v['profiles']))
            group('${p['name']} · ${p['size']} px', [
              if (p['hasIcon'] != true) _errorText('未找到图标'),
              reportView(p['readings']),
            ]),
          Text('这里只检查本机模板配置。图标为空无法证明效果不存在。', style: caption),
        ]),
      );
    } catch (e) {
      if (mounted) toast(context, message(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final frame = this.frame, single = frame?['source'] == 'single_frame';
    final run = widget.run ?? LiveRun(w);
    final sample = frame?['sample'] as Json?;
    final reason = single || sample == null ? null : historyReason(run);
    final status = single
        ? '独立采样'
        : sample == null
        ? '暂无采样'
        : reason != null
        ? '历史采样'
        : !auto
        ? '已暂停刷新'
        : '最新采样';
    return stack([
      Panel(
        stack([
          _section(
            single
                ? '单帧识别'
                : archived
                ? '任务采样'
                : '战斗观察',
            note: single
                ? '本帧仅用于核对现场'
                : archived
                ? '按指定运行记录查看'
                : '仅读取任务已有的观测结果',
            trailing: Pill(
              status,
              dot: true,
              color: sample == null
                  ? muted
                  : single || reason != null || !auto
                  ? amber
                  : good,
            ),
          ),
          if (!archived && running(w.device)) ...[
            Text(run.label, style: strong),
            if (run.stale)
              Text(run.refreshNote, style: caption.copyWith(color: amber)),
          ],
          if (!archived && StormProgress.applies(run.data))
            StormProgress(run.data),
          flow([
            for (final e in _scenes.entries)
              ChoiceChip(
                label: Text(e.value),
                selected: !single && scene == e.key,
                showCheckmark: false,
                onSelected: busy
                    ? null
                    : (_) {
                        scene = e.key;
                        read();
                      },
              ),
            IconButton(
              tooltip: '刷新任务采样',
              onPressed: busy ? null : read,
              icon: const Icon(Icons.refresh_rounded),
            ),
            TextButton(
              onPressed: busy ? null : ageLimit,
              child: Text('有效期 $maxAge 秒'),
            ),
            if (!archived)
              FilterChip(
                label: const Text('任务中自动刷新'),
                selected: auto,
                onSelected: busy
                    ? null
                    : (b) {
                        setState(() => auto = b);
                        if (b) read();
                      },
              ),
          ]),
          if (!auto && !archived)
            Text(
              '已暂停刷新。可手动刷新任务采样，或重新开启「任务中自动刷新」。',
              style: caption.copyWith(color: amber),
            ),
          if (busy && sample == null)
            const LinearProgressIndicator(minHeight: 2),
          if (error != null) _errorText(error!),
          if (sample != null) ...[
            _facts({
              '场景':
                  _sceneNames[sample['state']?['scene']] ??
                  sample['state']?['scene'],
              '观察时间': _time(sample['observedAt']),
              if (age != null)
                archived ? '读取时帧龄' : '当前帧龄': '${age!.toStringAsFixed(1)} 秒',
              if (frame?['battleResult'] != null)
                '战斗结果':
                    _sceneNames[frame?['battleResult']] ??
                    frame?['battleResult'],
            }),
            if (reason != null)
              Text(reason, style: caption.copyWith(color: amber)),
            if (single && frame?['recovery'] != null) ...[
              Text(
                frame?['recovery']['restored'] == true ? '前排身份已核实' : '未沿用原前排身份',
                style: strong,
              ),
              reportView(frame?['recovery']),
            ],
          ],
          flow([
            action(
              archived ? '单帧复核身份' : '单帧识别',
              busy || blocked ? null : () => read(capture: true),
              icon: Icons.camera_alt_outlined,
            ),
            if (!archived) ...[
              action(
                '伤害预估',
                () => damageCalculator(context, w, book),
                icon: Icons.calculate_outlined,
              ),
              action('状态模板', templates, icon: Icons.fact_check_outlined),
              if (frame?['runId'] != null)
                action(
                  '任务详情',
                  () => showRun(context, w, {
                    'runId': frame!['runId'],
                  }, widget.confirm!),
                ),
            ],
          ]),
          if (blocked) Text('当前设备有任务或状态待核实，不能单独采集。', style: caption),
        ]),
        padding: 16,
      ),
      if (sample == null && error == null && !busy)
        Panel(
          Blank(
            archived
                ? '此记录没有所选场景的采样'
                : !auto
                ? '暂无所选场景的采样，请手动刷新任务采样。'
                : '暂无所选场景的采样。任务运行时会自动更新，也可在设备空闲时读取一帧。',
            icon: Icons.monitor_heart_outlined,
          ),
        ),
      if (sample != null) _Observation(sample, book),
    ]);
  }
}

class _Observation extends StatelessWidget {
  const _Observation(this.sample, this.book);
  final Json sample;
  final WorkshopModel book;
  Json get hud => sample['hud'] as Json? ?? {};
  Json get state => sample['state'] as Json? ?? {};
  Json get identity => sample['identity'] as Json? ?? {};
  Json get icons => sample['icons'] as Json? ?? {};

  Widget skills(dynamic value) => flow([
    for (final s in rows(value))
      Pill(
        '${s['index']} · ${s['blockedReason'] == 'skill_seal'
            ? '封印'
            : s['available'] == true
            ? '就绪'
            : s['cooldown'] != null
            ? '冷却 ${s['cooldown']}'
            : s['available'] == false
            ? '不可用'
            : '未知'}',
        color: s['available'] == true
            ? good
            : s['available'] == false
            ? amber
            : muted,
      ),
  ]);

  List<Widget> statuses(Json? icon) => [
    if (rows(icon?['statuses']).isNotEmpty)
      Text(
        [
          for (final s in rows(icon?['statuses']))
            '${_icons[s['name']] ?? s['name']}${s['stacks'] != null ? ' ×${s['stacks']}' : ''}${s['remainingTurns'] != null ? ' · 剩 ${s['remainingTurns']} 回合' : ''}',
        ].join('   '),
        style: caption,
      ),
  ];

  Widget servant(BuildContext context, int slot) {
    final actor = _slot(identity['members'], slot, 'currentSlot');
    final front = _slot(hud['servants'], slot);
    final id = _id(
      actor == null
          ? (_slot(state['servants'], slot)?['servant_id'])
          : actor['servantId'],
    );
    final name =
        book.catalog?.byId[id]?['name'] ?? (id == null ? '身份未知' : '#$id');
    final icon = _slot(icons['servants'], slot);
    final np = _slot(state['np_cards'], slot, 'servant_slot');
    final pct = front?['npPercent'];
    return Tile(
      border: true,
      tap: () => reportDialog(context, '前排 $slot · 识别依据', {
        '身份': actor,
        '面板': front,
        '状态图标': icon,
        '宝具卡': np,
      }),
      child: stack([
        Row(
          children: [
            Portrait(book.workspace.api, id, size: 36),
            space,
            Expanded(
              child: Text(
                '$slot · $name',
                style: strong,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
              ),
            ),
            if (actor?['isSupport'] == true) Pill('助战', color: sea),
          ],
        ),
        flow([
          Text('HP  ${_v(front?['hp'])}', style: strong),
          Text('NP  ${_v(pct, '%')}', style: strong.copyWith(color: sea)),
        ]),
        ClipRRect(
          borderRadius: small,
          child: LinearProgressIndicator(
            value: pct is num ? (pct / 100).clamp(0.0, 1.0) : 0,
            minHeight: 5,
            color: sea,
            backgroundColor: edge,
          ),
        ),
        if (rows(front?['skills']).isNotEmpty) skills(front?['skills']),
        if (np != null)
          Text(
            np['available'] == true
                ? '宝具卡可选'
                : np['available'] == false
                ? '宝具卡不可选'
                : '宝具卡状态未知',
            style: caption,
          ),
        ...statuses(icon),
      ]),
    );
  }

  Widget enemy(BuildContext context, Json row) {
    final slot = row['slot'] as int, icon = _slot(icons['enemies'], slot);
    final charge = icon?['charge'];
    final target = row['targeted'] == true || hud['targetSlot'] == slot;
    return Tile(
      border: true,
      selected: target,
      tap: () =>
          reportDialog(context, '敌方 $slot · 识别依据', {'面板': row, '状态图标': icon}),
      child: stack([
        flow([
          Text('敌方 $slot', style: strong),
          if (target) Pill('目标', color: sea),
        ]),
        Text('HP  ${_v(row['hp'])}', style: heading),
        Text(
          '充能  ${_v(charge?['current'])} / ${_v(charge?['maximum'])}   ·   可见血条标记 ${_v(icon?['breakBars']?['visible'])}',
          style: caption,
        ),
        if (row['secondaryRemaining'] != null)
          Text('剩余  ${row['secondaryRemaining']}', style: caption),
        ...statuses(icon),
      ]),
    );
  }

  @override
  Widget build(BuildContext context) {
    final errors = sample['samplingErrors'] as List? ?? [];
    final cards = rows(state['cards']), nps = rows(state['np_cards']);
    final enemies = rows(hud['enemies']);
    return stack([
      Panel(
        stack([
          _facts({
            '波次': '${_v(hud['wave'])} / ${_v(hud['totalWaves'])}',
            '回合': hud['turn'],
            '剩余敌人': hud['remainingEnemies'],
            '暴击星': hud['criticalStars'],
            '当前目标': hud['targetSlot'],
          }),
          if (identity['conflict'] != null &&
              identity['conflict'] != false &&
              identity['conflict'] != '')
            _errorText('前排身份存在冲突，请核对身份记录。'),
          if (rows(hud['servants']).isNotEmpty ||
              rows(identity['members']).isNotEmpty) ...[
            _section('我方前排', note: '点击成员查看身份依据、技能和状态。未识别的数值显示为 —。'),
            _grid([for (int i = 1; i <= 3; i++) servant(context, i)]),
          ],
          if (rows(hud['masterSkills']).isNotEmpty)
            flow([Text('御主技能', style: strong), skills(hud['masterSkills'])]),
          if (enemies.isNotEmpty) ...[
            _section('敌方编成'),
            _grid([
              for (final row in enemies)
                if (row['slot'] is int) enemy(context, row),
            ]),
          ],
          if (cards.isNotEmpty || nps.isNotEmpty) ...[
            _section('当前手牌'),
            flow([
              for (final c in nps)
                Pill(
                  '宝具 · ${_v(c['servant_slot'])} 位  ${c['available'] == true
                      ? '可选'
                      : c['available'] == false
                      ? '不可选'
                      : '未知'}',
                  color: c['available'] == true ? sea : amber,
                ),
              for (final c in cards)
                Tile(
                  border: true,
                  tap: () => reportDialog(context, '面卡识别详情', c),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        '${c['ui_slot']} · ${_colors[c['color']] ?? '未知'}',
                        style: strong.copyWith(
                          color: switch (c['color']) {
                            'B' => bad,
                            'A' => const Color(0xff397ed4),
                            'Q' => good,
                            _ => muted,
                          },
                        ),
                      ),
                      Text(
                        '${_v(c['owner_slot'])} 位   ·   ${c['can_attack'] == false ? '不可攻击' : _v(c['crit_percent'], '%')}',
                        style: caption,
                      ),
                    ],
                  ),
                ),
            ]),
          ],
        ]),
        padding: 16,
      ),
      Panel(
        Material(
          color: Colors.transparent,
          child: stack([
            _section('识别明细', note: '采样用时 ${_v(sample['samplingMs'], ' ms')}'),
            if (errors.isNotEmpty) _errorText('识别异常  ${errors.join('、')}'),
            group('战斗身份与卡牌归属', [reportView(identity)]),
            group('识别来源与未知项', [
              reportView({
                '面板来源': hud['sources'],
                '未知原因': hud['unknownReasons'],
                '未读数值': hud['unknownFields'],
                '未知战斗字段': state['unknown_fields'],
              }),
            ]),
            group('完整采样', [reportView(sample)]),
          ]),
        ),
        padding: 16,
      ),
    ]);
  }
}
