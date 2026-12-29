part of 'monitor.dart';

class HistoryPage extends StatelessWidget {
  const HistoryPage(this.workspace, {required this.confirm, super.key});
  final Workspace workspace;
  final MonitorConfirmation confirm;
  @override
  Widget build(BuildContext context) =>
      _History(workspace, confirm, key: ObjectKey(workspace));
}

class _History extends StatefulWidget {
  const _History(this.workspace, this.confirm, {super.key});
  final Workspace workspace;
  final MonitorConfirmation confirm;
  @override
  State<_History> createState() => _HistoryState();
}

class _HistoryState extends State<_History> {
  Workspace get w => widget.workspace;
  String query = '';
  bool showTickets = false, loading = false;
  List<Json> tickets = [];
  String? error;
  @override
  void initState() {
    super.initState();
    unawaited(reload());
  }

  Future<void> reload() async {
    if (loading) return;
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final history = await w.call('job_history', {'limit': 100});
      if (!mounted) return;
      w.history = rows(history['runs']);
      tickets = rows(history['tickets']);
    } catch (e) {
      error = message(e);
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> receipt([String? id]) async {
    final request =
        id ??
        await prompt(
          context,
          '查启动回执',
          w.lastRequestId ?? '',
          note: '提交结果不明确时可用原请求编号查询，避免重复启动。',
          label: '查询',
        );
    if (request == null || !mounted) return;
    try {
      final result = await w.call('job_history', {'request_id': request});
      if (mounted) await reportDialog(context, '启动回执', result);
    } catch (e) {
      if (mounted) toast(context, message(e));
    }
  }

  Future<void> inspect(Json item) async {
    if (!showTickets) {
      await _showRun(context, w, item, widget.confirm);
      return;
    }
    await sheet<void>(
      context,
      '调度票据',
      (ctx, _) => stack([
        if (item['status'] == 'unconfirmed')
          Text(
            '此票据的最终结果尚未核实。请核对原任务再决定是否重试。',
            style: caption.copyWith(color: amber),
          ),
        reportView(item),
        flow([
          if (item['request_id'] != null)
            action('查启动回执', () => receipt(item['request_id'])),
          if (item['runId'] != null)
            action('查看任务', () {
              Navigator.pop(ctx);
              _showRun(context, w, {'runId': item['runId']}, widget.confirm);
            }),
        ]),
      ]),
    );
  }

  Widget tile(Json item) {
    final status = item['status'],
        color = status == 'completed'
            ? good
            : status == 'failed' || status == 'rejected'
            ? bad
            : amber;
    final duration = elapsed(item);
    final info = [
      clockText(item['startedAt'] ?? item['submittedAt']),
      if (duration.isNotEmpty) duration,
      if (item['requested'] != null)
        '${_v(item['completed'])} / ${item['requested']}',
      if (item['stepName'] != null) item['stepName'],
    ];
    return Tile(
      padding: 10,
      tap: () => inspect(item),
      child: Row(
        children: [
          Container(
            padding: const EdgeInsets.all(8),
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: color.withValues(alpha: .09),
            ),
            child: Icon(
              showTickets
                  ? Icons.confirmation_number_outlined
                  : status == 'completed'
                  ? Icons.check
                  : status == 'failed'
                  ? Icons.priority_high_rounded
                  : Icons.schedule_rounded,
              color: color,
              size: 19,
            ),
          ),
          space,
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  titleOf(item),
                  style: strong,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
                const SizedBox(height: 5),
                Text(info.join('   ·   '), style: caption),
              ],
            ),
          ),
          space,
          Text(
            labelOf(status),
            style: caption.copyWith(color: color, fontWeight: FontWeight.w600),
          ),
          const Icon(Icons.chevron_right_rounded, size: 16),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final items = (showTickets ? tickets : w.history)
        .where(
          (e) =>
              '${titleOf(e)} ${kindName(e['kind'])} ${labelOf(e['status'])} ${e['runId'] ?? ''} ${e['ticketId'] ?? ''} ${e['request_id'] ?? ''} ${e['stepName'] ?? ''}'
                  .toLowerCase()
                  .contains(query),
        )
        .toList();
    return ListView(
      children: [
        flow([
          for (final b in [false, true])
            ChoiceChip(
              label: Text(b ? '调度票据' : '任务记录'),
              selected: b == showTickets,
              showCheckmark: false,
              onSelected: (_) => setState(() => showTickets = b),
            ),
          action('查启动回执', receipt, icon: Icons.receipt_long_outlined),
          IconButton(
            tooltip: '刷新记录',
            onPressed: loading ? null : reload,
            icon: const Icon(Icons.refresh_rounded),
          ),
        ]),
        const SizedBox(height: 10),
        FilterField(
          '搜索最近 100 条记录中的方案、任务或状态',
          (s) => setState(() => query = s.trim().toLowerCase()),
        ),
        if (loading) const LinearProgressIndicator(minHeight: 2),
        if (error != null) _errorText(error!),
        gap,
        if (items.isEmpty && !loading)
          Panel(Blank(showTickets ? '没有匹配的调度票据' : '没有匹配的运行记录')),
        for (final item in items)
          Padding(
            padding: const EdgeInsets.only(bottom: 6),
            child: Panel(tile(item), padding: 4),
          ),
      ],
    );
  }
}

bool _recoverable(Json data) {
  final progress = data['progress'] as Json? ?? {};
  final reason = '${progress['stopReason'] ?? ''}';
  return data['kind'] == 'battle' &&
      ['stopped', 'unconfirmed', 'failed'].contains(data['status']) &&
      reason != 'drop_goal' &&
      !reason.startsWith('raid_qp_') &&
      (progress['completed'] ?? 0) < (data['requested'] ?? 0);
}

Future<void> _showRun(
  BuildContext context,
  Workspace w,
  Json item,
  MonitorConfirmation confirm,
) async {
  final id = item['runId'];
  try {
    final detail = id == null
        ? item
        : await w.call('job_history', {'runId': id});
    if (!context.mounted) return;
    final progress = detail['progress'] as Json? ?? {};
    final done = progress['completed'] ?? detail['completed'];
    final reason = progress['stopReason'] ?? detail['stopReason'];
    final latest = id != null && w.history.firstOrNull?['runId'] == id;
    final canPreview = latest && _recoverable(detail);
    final showRecovery = await sheet<bool>(
      context,
      kindName(detail['kind']),
      (ctx, _) => stack([
        _section(titleOf(detail), trailing: Pill(labelOf(detail['status']))),
        _facts({
          '开始时间': _time(detail['startedAt']),
          if (detail['endedAt'] != null) '耗时': elapsed(detail),
          if (detail['requested'] != null)
            '已完成': '${_v(done)} / ${detail['requested']}',
          if (progress['settledTurns'] != null)
            '结算回合': progress['settledTurns'],
          if (progress['meanSeconds'] != null)
            '平均用时': _v(progress['meanSeconds'], ' 秒'),
        }),
        if (reason != null) SelectableText('停止原因  $reason', style: caption),
        if (progress['stepName'] != null) Text('当前步骤  ${progress['stepName']}'),
        if (detail['status'] == 'unconfirmed')
          _errorText('中断记录可能不完整，请核对游戏内的实际进度。'),
        if (progress['drops'] != null || progress['spent'] != null)
          group('掉落与消耗', [
            reportView({
              '记录掉落': progress['drops'],
              '掉落目标': detail['dropGoals'],
              '资源消耗': progress['spent'],
            }),
          ]),
        group('任务参数与进度', [reportView(detail)]),
        if (id != null) ...[
          Text('运行编号', style: caption),
          SelectableText(id),
          flow([
            action(
              '查看战斗采样',
              () => sheet<void>(
                ctx,
                '战斗复盘',
                (c, _) => _Monitor(w, runId: id),
                width: 860,
              ),
            ),
            if (canPreview)
              action(
                '核对剩余周回',
                () => Navigator.pop(ctx, true),
                icon: Icons.restore_rounded,
              ),
          ]),
          if (!latest && _recoverable(detail))
            Text('仅最新一次中断的同关周回可以恢复。', style: caption),
        ],
      ]),
      width: 650,
    );
    if (!context.mounted || showRecovery != true) return;
    await _recover(context, w, detail, confirm);
  } catch (e) {
    if (context.mounted) toast(context, message(e));
  }
}

/// The backend validates the original binding, plan hash, and monotonic counters.
/// Never construct a fresh preview_job from this archived task.
Future<void> _recover(
  BuildContext context,
  Workspace w,
  Json item,
  MonitorConfirmation confirm,
) async {
  final progress = item['progress'] as Json,
      goals = item['dropGoals'] as Json? ?? {};
  final done = progress['completed'] as int? ?? 0,
      total = item['requested'] as int;
  final minimum = {
    for (final k in goals.keys) k: progress['drops']?[k] as int? ?? 0,
  };
  int? completed = done;
  final counts = <String, int?>{...minimum};
  bool checked = false;
  final args = await sheet<Json>(context, '核对剩余周回', (ctx, update) {
    final valid =
        completed != null &&
        completed! >= done &&
        completed! < total &&
        goals.keys.every(
          (k) =>
              counts[k] != null &&
              counts[k]! >= minimum[k]! &&
              counts[k]! < goals[k],
        );
    return stack([
      Text('${w.name} · ${titleOf(item)}', style: strong),
      Text(
        '只从同关入口重新开始，消耗自然 AP。不会继续上一场战斗的动作，不补体、不用令咒或梦火，也不自动重启。',
        style: caption,
      ),
      flow([
        digits(
          '累计已完成',
          done,
          (v) => update(() {
            completed = v;
            checked = false;
          }),
          width: 144,
        ),
        Text('已记录 $done 场，目标 $total 场', style: caption),
      ]),
      for (final k in goals.keys)
        flow([
          digits(
            '累计掉落',
            minimum[k],
            (v) => update(() {
              counts[k] = v;
              checked = false;
            }),
            length: 6,
            width: 144,
          ),
          Text('$k   ·   已记录 ${minimum[k]} / ${goals[k]}', style: caption),
        ]),
      if (!valid)
        _errorText('累计值必须至少达到记录值并小于原目标。')
      else
        Text('剩余 ${total - completed!} 场', style: strong),
      CheckboxListTile(
        contentPadding: EdgeInsets.zero,
        value: checked,
        title: const Text('我已返回同一关卡入口，并核对以上累计值'),
        onChanged: valid ? (v) => update(() => checked = v == true) : null,
      ),
      footer(
        ctx,
        '预检剩余场次',
        valid && checked
            ? () => Navigator.pop(ctx, <String, dynamic>{
                'runId': item['runId'],
                'confirmedCompleted': completed,
                'confirmedDrops': counts,
              })
            : null,
      ),
    ]);
  });
  if (args == null || !context.mounted) return;
  final plan = await w.call('preview_recovery', args);
  if (!context.mounted) return;
  if (plan['recoveryFrom'] != item['runId'] ||
      plan['kind'] != 'battle' ||
      plan['count'] != total - completed! ||
      plan['confirmedCompleted'] != completed ||
      (w.multi && plan['instance'] != w.alias)) {
    throw const FormatException('恢复预览与本次核对的任务不符，请刷新记录。');
  }
  await confirm({
    'kind': 'battle',
    'name': plan['name'],
    'hash': plan['hash'],
    'recovery': args,
    'options': {
      'automatic': false,
      'useCurrentTeam': false,
      ...?plan['options'] as Json?,
    },
  }, plan);
}
