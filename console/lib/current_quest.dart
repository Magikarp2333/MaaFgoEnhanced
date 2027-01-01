import 'package:material_ui/material_ui.dart';

import 'session.dart';
import 'tasks.dart';
import 'widgets.dart';

bool canReadQuest(Workspace w) =>
    w.device['layer'] == 'cn' &&
    (w.device['device'] != null || w.device['window'] != null) &&
    (w.directory.isEmpty || w.directory.containsKey('capture_quest'));

String questSummary(Json match) => [
  if (match['kind'] == 'event') '活动本',
  if (match['kind'] == 'daily') '日常本',
  if (match['detail'] case final String detail when detail.isNotEmpty) detail,
  '第 ${match['phase']} 小节',
  if (match['ap'] is int) '${match['ap']} AP',
].join('  ·  ');

/// Read a single frame when this view opens. No polling and no saved target.
/// Re-reading invalidates the previous selection before doing any I/O.
class CurrentQuest extends StatefulWidget {
  const CurrentQuest(
    this.workspace, {
    super.key,
    this.onMatch,
    this.onLimits,
    this.onPlan,
    this.enabled = true,
    this.canRefresh = true,
    this.ordinary = false,
  });

  final Workspace workspace;
  final ValueChanged<Json?>? onMatch;
  final ValueChanged<Json>? onLimits;
  final ValueChanged<Json>? onPlan;
  final bool enabled, canRefresh, ordinary;

  @override
  State<CurrentQuest> createState() => _CurrentQuestState();
}

class _CurrentQuestState extends State<CurrentQuest> {
  Workspace get w => widget.workspace;
  Json? match;
  String? note;
  bool busy = false;
  bool offerUpdate = false;
  int attempt = 0;
  bool get canUpdate => widget.canRefresh && w.api is WorkshopGateway;
  bool get available =>
      widget.enabled &&
      canReadQuest(w) &&
      !running(w.device) &&
      !pending(w.device) &&
      w.device['externalBusy'] != true &&
      w.device['lockUnavailable'] != true;
  Object get binding => (
    w,
    w.device['instance'],
    w.device['device'],
    w.device['window'],
    w.device['layer'],
  );

  @override
  void initState() {
    super.initState();
    schedule();
  }

  void schedule() {
    final ticket = attempt;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && ticket == attempt && available) read();
    });
  }

  @override
  void didUpdateWidget(CurrentQuest oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.workspace != w) {
      attempt++;
      busy = false;
      match = null;
      note = null;
      offerUpdate = false;
      schedule();
    } else if (!oldWidget.enabled &&
        widget.enabled &&
        note == null &&
        match == null &&
        !busy) {
      schedule();
    }
  }

  Future<void> read({bool refresh = false}) async {
    if (busy || !available || (refresh && !canUpdate)) return;
    final ticket = ++attempt, target = binding;
    bool current() => mounted && attempt == ticket && binding == target;
    setState(() {
      busy = true;
      match = null;
      offerUpdate = refresh;
      note = refresh ? '正在更新国服关卡目录…' : '正在识别游戏画面…';
    });
    widget.onMatch?.call(null);
    try {
      if (refresh) {
        await (w.api as WorkshopGateway).workshop(
          w.device,
          'refreshQuestIndex',
          {},
        );
        if (!current() || !available) return;
        setState(() => note = '正在重新识别游戏画面…');
      }
      final result = await w.call('capture_quest');
      if (!current() || !available) return;
      if ((!w.multi || result['instance'] == w.alias) &&
          result['screenLimits'] is Json) {
        widget.onLimits?.call(result['screenLimits']);
      }
      final card =
          result['screen'] == 'confirm' || result['screen'] == 'detail';
      // Empty/multi-card captures have no title to look up. A real title
      // miss carries refresh=true, including immediately after an update.
      offerUpdate =
          card &&
          (result['status'] == 'ambiguous' ||
              result['status'] == 'unknown' && result['refresh'] == true);
      if (result['status'] == 'matched' &&
          result['questId'] is int &&
          result['questId'] > 0 &&
          result['phase'] is int &&
          result['phase'] > 0 &&
          result['name'] is String &&
          (result['name'] as String).trim().isNotEmpty &&
          (!w.multi || result['instance'] == w.alias)) {
        match = result;
        note = null;
        widget.onMatch?.call(result);
      } else {
        final selected = const {
          'support',
          'formation',
          'battle',
        }.contains(result['screen']);
        note = selected && widget.ordinary
            ? '已进入副本，可直接周回。若需自动配队，请在游戏里显示关卡名称后重新识别。'
            : result['message'] ?? '请在游戏里打开目标副本，保留确认框或单张关卡卡片。';
      }
    } catch (e) {
      if (current()) note = message(e);
    } finally {
      if (mounted && ticket == attempt) {
        setState(() {
          busy = false;
          if (!current() || !available) note = '画面已变化，请在实例空闲时重新识别。';
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final found = match;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      decoration: BoxDecoration(
        color: found == null ? sky : foam,
        borderRadius: small,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Icon(
                found == null
                    ? Icons.center_focus_strong_rounded
                    : Icons.check_circle_outline,
                size: 20,
                color: sea,
              ),
              space,
              Expanded(
                child: Text(found?['name'] ?? '识别游戏中的副本', style: strong),
              ),
              if (!busy && found != null && canUpdate)
                IconButton(
                  tooltip: '联网更新关卡目录并重新识别',
                  onPressed: available ? () => read(refresh: true) : null,
                  icon: const Icon(Icons.cloud_download_outlined, size: 20),
                ),
              if (!busy)
                IconButton(
                  tooltip: '重新识别当前关卡',
                  onPressed: available ? read : null,
                  icon: const Icon(Icons.refresh_rounded, size: 20),
                ),
            ],
          ),
          if (busy)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 8),
              child: LinearProgressIndicator(minHeight: 2),
            ),
          Text(
            found != null
                ? questSummary(found)
                : note ?? '停在「任务开始」确认框，或只显示目标副本的一张卡片。',
            style: caption,
          ),
          if (!busy &&
              found != null &&
              found['warId'] != 401 &&
              widget.onPlan != null)
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton.icon(
                icon: const Icon(Icons.groups_outlined, size: 18),
                onPressed: available ? () => widget.onPlan!(found) : null,
                label: const Text('按此关卡自动配队'),
              ),
            ),
          if (!busy && offerUpdate && canUpdate)
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton(
                onPressed: available ? () => read(refresh: true) : null,
                child: const Text('联网更新活动关卡并重试'),
              ),
            ),
          if (!busy && offerUpdate && !widget.canRefresh)
            Text('如需更新活动关卡，请先关闭「仅用本地资料」。', style: caption),
        ],
      ),
    );
  }
}
