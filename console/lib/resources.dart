import 'package:material_ui/material_ui.dart';

import 'library.dart';
import 'session.dart';
import 'tasks.dart';
import 'widgets.dart';
import 'workshop/model.dart';
import 'workshop/settings.dart';
import 'workshop/panels.dart';
import 'workshop/fields.dart';

part 'battle_refills.dart';

String _draftKey(Json item) => 'resources-${item['hash']}:${item['name']}';

void clearResourceDraft(Workspace w, Json item) {
  w.transientForms.remove(_draftKey(item));
}

String policySummary(Json policy) {
  final parts = <String>[];
  for (final e in (policy['refills'] as Json? ?? {}).entries) {
    if (e.value != 0) parts.add('${labels[e.key] ?? e.key} × ${e.value}');
  }
  if ((policy['seals'] ?? 0) > 0) parts.add('令咒 × ${policy['seals']}');
  for (final e in (policy['flameLimits'] as Json? ?? {}).entries) {
    if (e.value != 0) parts.add('${e.key} 号位梦火 × ${e.value}');
  }
  if (parts.isEmpty) parts.add('仅用自然 AP');
  if ((policy['recovery'] as Map? ?? {}).isNotEmpty) parts.add('异常恢复已开启');
  for (final e in (policy['drops'] as Json? ?? {}).entries) {
    parts.add('掉落 ${e.key} × ${e.value} 时停止');
  }
  return parts.join('   ·   ');
}

/// Per-run limits are always explicit, even if a saved authorization
/// is later increased. The server independently rechecks the policy.
Json checkLimits(Json policy, Json limits) {
  for (final field in ['refills', 'flameLimits']) {
    final values = limits[field] as Json;
    for (final e in values.entries) {
      if (e.value is! int ||
          e.value < 0 ||
          e.value > (policy[field]?[e.key] ?? 0)) {
        throw FormatException('${labels[e.key] ?? '${e.key} 号位'}超过授权额度');
      }
    }
  }
  if (limits['seals'] < 0 || limits['seals'] > (policy['seals'] ?? 0)) {
    throw const FormatException('令咒超过授权额度');
  }
  if (limits['disableRecovery'] != true && policy['recovery'] == null) {
    throw const FormatException('请先配置异常恢复');
  }
  for (final e in (limits['drops'] as Json? ?? {}).entries) {
    if (e.value is! int ||
        e.value <= 0 ||
        e.value > (policy['drops']?[e.key] ?? 9999)) {
      throw const FormatException('掉落目标不能超过已授权值');
    }
  }
  return copyJson(limits);
}

class Resources extends StatefulWidget {
  const Resources(this.w, this.onUse, {super.key});
  final Workspace w;
  final VoidCallback onUse;
  @override
  State<Resources> createState() => _ResourcesState();
}

class _ResourcesState extends State<Resources> {
  Workspace get w => widget.w;
  Json? item, inspection;
  Json limits = safeLimits();
  bool busy = false;
  String? error;
  @override
  void initState() {
    super.initState();
    item =
        w.selected ??
        w.projects
            .where((p) => w.transientForms.containsKey(_draftKey(p)))
            .firstOrNull;
    if (item != null) load(item!);
  }

  // A draft is input only. Never mutate an allowance already in use by a task.
  void change(VoidCallback update) => setState(() {
    update();
    w.transientForms[_draftKey(item!)] = {
      'mode': battleResources(item).name,
      'binding': inspection!['binding'],
      'policyHash': inspection!['policyHash'],
      'limits': copyJson(limits),
    };
  });

  void discard({bool reset = false}) => setState(() {
    clearResourceDraft(w, item!);
    if (reset && w.limitsFor(item) != null) w.clearLimits();
    limits = copyJson(w.limitsFor(item) ?? safeLimits());
  });

  Future<void> load(Json row, {bool edit = false}) async {
    if (busy) return;
    setState(() {
      item = row;
      busy = true;
      error = null;
      inspection = null;
    });
    try {
      if (row['name'] == null || row['hash'] == null) {
        throw const FormatException('请重新选择可用方案');
      }
      final m = WorkshopModel(w);
      if (edit) {
        await m.loadCatalog();
        await m.open(row['name']);
        if (!mounted) return;
        if (m.hash != row['hash']) throw const FormatException('方案已修改，请刷新方案库');
        await policy(
          context,
          m,
          onSaved: () => clearResourceDraft(m.workspace, row),
        );
        if (!mounted) return;
      }
      final info = await m.tool('inspect', {
        'name': row['name'],
        'expectedHash': row['hash'],
      });
      if (!mounted) return;
      inspection = info;
      final key = _draftKey(row);
      final draft = w.transientForms[key];
      final mode = battleResources(row);
      if (draft != null &&
          (mode == BattleResources.naturalOnly ||
              draft['mode'] != mode.name ||
              draft['binding'] != info['binding'] ||
              draft['policyHash'] != info['policyHash'])) {
        clearResourceDraft(w, row);
      }
      limits = copyJson(
        w.transientForms[key]?['limits'] ?? w.limitsFor(row) ?? safeLimits(),
      );
      if (mode == BattleResources.applesOnly) {
        limits = {...safeLimits(), 'refills': applePolicy(limits)['refills']};
      }
    } catch (e) {
      error = message(e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> choose() async {
    final row = await pickProject(context, w, purpose: '资源管理', initial: item);
    if (mounted && row != null) await load(row);
  }

  @override
  Widget build(BuildContext context) {
    final info = inspection;
    final mode = battleResources(item);
    final fixed = mode == BattleResources.naturalOnly;
    final applesOnly = mode == BattleResources.applesOnly;
    final valid = !fixed && info?['binding'] == 'current';
    final Json raw = valid ? info!['policy'] ?? {} : {};
    final policy = applesOnly ? applePolicy(raw) : raw;
    final Json drops = applesOnly
        ? {}
        : (limits['drops'] ??= <String, dynamic>{});
    final canEdit = !fixed && !busy && item != null && w.api is WorkshopGateway;
    return ListView(
      children: [
        Panel(
          stack([
            Row(
              children: [
                Expanded(child: Text('同关周回额度', style: heading)),
                Pill('默认仅自然 AP', color: sea),
              ],
            ),
            Text(
              applesOnly
                  ? '固定冠位方案仅可使用金、银、铜、蓝苹果。先编辑本机授权，再为本次任务填写补体次数。'
                  : '每个方案独立授权。这里可以收紧下一次周回的用量，启动前仍需核对预检结果。',
              style: caption,
            ),
            flow([
              action(
                item == null ? '选择方案' : titleOf(item!),
                busy ? null : choose,
                icon: Icons.folder_open_rounded,
              ),
              if (item != null) ...[
                action(
                  '编辑本机授权',
                  canEdit ? () => load(item!, edit: true) : null,
                  icon: Icons.tune_rounded,
                ),
                IconButton(
                  tooltip: '重新读取',
                  onPressed: busy ? null : () => load(item!),
                  icon: const Icon(Icons.refresh),
                ),
              ],
            ]),
            if (busy && ModalRoute.of(context)?.isCurrent == true)
              const LinearProgressIndicator(),
            if (error != null) Text(error!, style: TextStyle(color: bad)),
            if (info != null) ...[
              Text(
                fixed
                    ? '此验证方案只使用自然 AP，不能追加资源。'
                    : valid
                    ? '已绑定当前版本  ·  ${policySummary(policy)}'
                    : info['binding'] == 'stale'
                    ? '方案已更新，原授权已失效'
                    : '当前方案没有有效授权',
                style: strong,
              ),
              if ((info['blockers'] as List? ?? []).isNotEmpty)
                Text(
                  info['blockers'].join('\n'),
                  style: TextStyle(color: amber),
                ),
              if ((info['templates'] as List? ?? []).isNotEmpty)
                group('识别模板检查', [reportView(info['templates'])]),
            ],
          ]),
        ),
        if (info != null && !fixed) ...[
          gap,
          Panel(
            KeyedSubtree(
              key: ObjectKey(limits),
              child: stack([
                Text('本次任务', style: heading),
                if (valid)
                  Text('数量留空即为 0。补体按已授权的优先级执行，不能突破库存底线。', style: caption),
                for (final key in ['refills', 'flameLimits'])
                  if ((policy[key] as Map? ?? {}).isNotEmpty) ...[
                    Text(key == 'refills' ? '补充 AP' : '使用梦火', style: strong),
                    flow([
                      for (final e in (policy[key] as Json).entries)
                        if (e.value > 0)
                          digits(
                            '${key == 'refills' ? labels[e.key] ?? e.key : '${e.key} 号位'}  /  ${e.value}',
                            limits[key][e.key],
                            (v) =>
                                change(() => optional(limits[key], e.key, v)),
                            width: 160,
                            length: 4,
                          ),
                    ]),
                    if (key == 'refills' &&
                        (policy['refillReserves'] as Map? ?? {}).isNotEmpty)
                      Text(
                        '保留  ${[for (final e in (policy['refillReserves'] as Json).entries) '${labels[e.key] ?? e.key} × ${e.value}'].join('、')}',
                        style: caption,
                      ),
                    if (key == 'flameLimits') reportView(policy['flames']),
                  ],
                if ((policy['seals'] ?? 0) > 0)
                  digits(
                    '令咒 / ${policy['seals']}',
                    limits['seals'],
                    (v) => change(() => limits['seals'] = v ?? 0),
                  ),
                if (policy['recovery'] != null)
                  toggle(
                    '允许按已保存的设置恢复游戏',
                    limits['disableRecovery'] != true,
                    (v) => change(() => limits['disableRecovery'] = !v),
                  ),
                if (!applesOnly)
                  group('掉落停止目标', [
                    Text('保留原方案的掉落目标，可额外添加或提前停止。', style: caption),
                    for (final k in {
                      ...(policy['drops'] as Json? ?? {}).keys,
                      ...drops.keys,
                    })
                      Row(
                        key: ValueKey(k),
                        children: [
                          Expanded(child: Text(k)),
                          digits(
                            '数量',
                            drops[k] ?? policy['drops']?[k],
                            (v) => change(() => optional(drops, k, v)),
                            length: 4,
                          ),
                          if (policy['drops']?[k] == null)
                            IconButton(
                              onPressed: () => change(() => drops.remove(k)),
                              icon: const Icon(Icons.close),
                            ),
                        ],
                      ),
                    action('添加图标', () async {
                      final k = await prompt(
                        context,
                        '掉落图标名',
                        '',
                        note: '填写本地掉落模板名称，不含 .png 后缀',
                      );
                      if (k != null && mounted) {
                        change(() => drops.putIfAbsent(k, () => 1));
                      }
                    }),
                  ]),
                if (w.transientForms.containsKey(_draftKey(item!)))
                  flow([
                    Text('已在本次会话暂存，尚未带入任务中心。', style: caption),
                    TextButton(
                      onPressed: () => discard(),
                      child: const Text('放弃暂存'),
                    ),
                  ]),
                flow([
                  FilledButton.icon(
                    icon: const Icon(Icons.arrow_forward_rounded),
                    onPressed: () {
                      try {
                        final latest = w.projects
                            .where(
                              (p) =>
                                  p['name'] == item!['name'] &&
                                  p['hash'] == item!['hash'],
                            )
                            .firstOrNull;
                        if (latest == null || battleResources(latest) != mode) {
                          throw const FormatException('方案已变化，请重新选择并核对额度。');
                        }
                        w.setLimits(item!, checkLimits(policy, limits));
                        clearResourceDraft(w, item!);
                        w.draft
                          ..task = Task.battle
                          ..chooseProject(item!['name'])
                          ..automatic = applesOnly
                          ..useCurrent = false;
                        w.battleEntry = Task.battle;
                        widget.onUse();
                      } catch (e) {
                        toast(context, message(e));
                      }
                    },
                    label: const Text('带入任务中心'),
                  ),
                  TextButton(
                    onPressed: () => discard(reset: true),
                    child: const Text('恢复仅自然 AP'),
                  ),
                ]),
              ]),
            ),
          ),
        ],
        gap,
        Panel(
          stack([
            Text('额度何时生效', style: strong),
            Text(
              '本机授权不会自动启用补体。带入任务中心只影响当前方案版本的下一次同关周回，提交后清除本次选择。',
              style: caption,
            ),
          ]),
        ),
      ],
    );
  }
}
