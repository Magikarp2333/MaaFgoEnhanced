part of 'resources.dart';

/// A quick choice replaces only the refill map for this run. The saved
/// project policy is consulted on demand, never used as an automatic opt-in.
class BattleRefills extends StatelessWidget {
  const BattleRefills(this.w, {required this.onChanged, super.key});

  final Workspace w;
  final VoidCallback onChanged;

  static const choices = {
    '': '不使用',
    'gold': '金苹果',
    'silver': '银苹果',
    'copper': '铜苹果',
    'blue': '蓝苹果',
  };

  Future<void> choose(BuildContext context, Json item, String key) async {
    final mode = battleResources(item);
    if (mode == BattleResources.naturalOnly || !choices.containsKey(key)) {
      return;
    }
    final scope = w.draftScope;
    final limits = w.limitsFor(item) ?? safeLimits();
    if (key.isEmpty) {
      if ((limits['refills'] as Map).isEmpty) return;
      final disabled = {...limits, 'refills': <String, int>{}};
      if ((disabled['flameLimits'] as Map).isEmpty &&
          disabled['seals'] == 0 &&
          disabled['disableRecovery'] == true &&
          (disabled['drops'] as Map? ?? {}).isEmpty) {
        w.clearLimits();
      } else {
        w.setLimits(item, disabled);
      }
      if (mode == BattleResources.applesOnly) clearResourceDraft(w, item);
      onChanged();
      return;
    }
    final identity = {'name': item['name'], 'expectedHash': item['hash']};
    final model = WorkshopModel(w);
    Future<Json>? inspection;
    ({String ticket, int count, Json limits})? approval;
    final apple = choices[key]!;
    int count = limits['refills'][key] ?? 1;
    bool current() =>
        context.mounted &&
        w.draftScope == scope &&
        battleResources(w.selected) == mode &&
        w.draft.task == Task.battle &&
        w.selected?['name'] == identity['name'] &&
        w.selected?['hash'] == identity['expectedHash'];

    final result = await panel<Json>(context, '$apple · 自动补体', (
      ctx,
      update,
      run,
    ) {
      return FutureBuilder<Json>(
        future: inspection ??= model.tool('inspect', identity),
        builder: (context, snapshot) {
          if (snapshot.hasError) {
            return Text(message(snapshot.error!), style: TextStyle(color: bad));
          }
          final info = snapshot.data;
          if (info == null) return const LinearProgressIndicator();
          if (info['binding'] != 'current' && info['binding'] != 'none') {
            return Text(
              '方案已更新或额度文件无效，请先在「本次额度」中核对授权。',
              style: TextStyle(color: amber),
            );
          }
          final Json policy = info['binding'] == 'current'
              ? info['policy'] ?? {}
              : {};
          final int max = policy['refills']?[key] ?? 0;
          final Json reserves = policy['refillReserves'] ?? {};
          final raise = count > max;

          Future<void> apply() async {
            if (!current()) throw const FormatException('方案已更改，请重新选择。');
            final requested = {
              ...limits,
              'refills': {key: count},
            };
            if (!raise) {
              Navigator.pop(ctx, checkLimits(policy, requested));
              return;
            }
            // Preserve all other permissions, priority and stock floors.
            final next = copyJson(policy)..remove('sha256');
            (next['refills'] ??= <String, dynamic>{})[key] = count;
            if (reserves.isNotEmpty) next['refillReserves'][key] ??= 0;
            final checked = checkLimits(next, requested);
            final proposed = count;
            final preview = await model.tool('previewPolicy', {
              ...identity,
              'expectedPolicyHash': info['policyHash'],
              'policy': next,
            });
            if (!ctx.mounted) return;
            if (preview['ready'] != true || preview['ticket'] is! String) {
              throw FormatException(
                (preview['blockers'] as List?)?.join('\n') ?? '本机额度预检未通过',
              );
            }
            approval = (
              ticket: preview['ticket'] as String,
              count: proposed,
              limits: checked,
            );
          }

          final pending = approval;
          if (pending != null) {
            Future<void> confirm() async {
              if (!current()) throw const FormatException('方案已更改，请重新选择。');
              approval = null;
              final saved = await model.tool('confirmPolicy', {
                'ticket': pending.ticket,
                'confirm': true,
              });
              if (saved['binding'] != 'current' ||
                  saved['hash'] != identity['expectedHash'] ||
                  saved['name'] != identity['name']) {
                throw const FormatException('未确认当前方案授权，请重新核对。');
              }
              if (ctx.mounted) Navigator.pop(ctx, pending.limits);
            }

            return stack([
              Text('${w.name}  ·  ${titleOf(item)}', style: strong),
              Text(
                mode == BattleResources.applesOnly
                    ? '固定冠位只用普通苹果。$apple上限从 $max 次改为 ${pending.count} 次，其他授权不变。'
                    : '为当前方案版本保存$apple额度，从 $max 次改为 ${pending.count} 次，其他授权不变。',
                style: TextStyle(color: amber),
              ),
              Text(
                '本次只用$apple，最多补体 ${pending.count} 次。保存后仍需预检并确认启动。',
                style: caption,
              ),
              footer(
                ctx,
                '授权并选用',
                () => run(confirm),
                extra: TextButton(
                  onPressed: () => update(() => approval = null),
                  child: const Text('返回修改'),
                ),
              ),
            ]);
          }

          return stack([
            Text('${w.name}  ·  ${titleOf(item)}', style: strong),
            Text('AP 不足时只用$apple。次数按补体确认计算，耗尽后不切换其他种类。', style: caption),
            digits(
              '本次最多补体（次）',
              count,
              (n) => update(() => count = n ?? 0),
              length: 4,
            ),
            if (reserves.isNotEmpty)
              Text('库存至少保留 ${reserves[key] ?? 0} 个', style: caption),
            if (count < 1)
              Text('请输入 1 到 9999 次', style: TextStyle(color: bad))
            else if (raise)
              Text('本机上限为 $max 次，继续将先核对新额度。', style: TextStyle(color: amber))
            else
              Text('本机上限 $max 次，本次选择不会更改授权。', style: caption),
            footer(
              ctx,
              raise ? '核对额度' : '本次使用',
              count > 0 ? () => run(apply) : null,
            ),
          ]);
        },
      );
    }, width: 440);
    if (result != null && current()) {
      w.setLimits(item, result);
      if (mode == BattleResources.applesOnly) clearResourceDraft(w, item);
      onChanged();
    }
  }

  @override
  Widget build(BuildContext context) {
    final item = w.selected;
    final fixed = battleResources(item) == BattleResources.naturalOnly;
    final Json refills = w.limitsFor(item)?['refills'] ?? {};
    final active = refills.entries.where((e) => e.value > 0).toList();
    final note = fixed
        ? '此验证方案仅用自然 AP'
        : item == null
        ? '请先选择方案'
        : w.api is! WorkshopGateway
        ? '本地工坊不可用'
        : null;
    Widget choice(String key, String name) {
      final selected = key.isEmpty ? active.isEmpty : (refills[key] ?? 0) > 0;
      final color = note != null
          ? muted
          : selected
          ? sea
          : ink;
      return Expanded(
        child: Tile(
          tap: note == null ? () => choose(context, item!, key) : null,
          selected: selected,
          border: true,
          padding: 0,
          child: SizedBox(
            height: 38,
            child: Center(
              child: FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(name, style: strong.copyWith(color: color)),
              ),
            ),
          ),
        ),
      );
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      spacing: 8,
      children: [
        Row(
          children: [
            Text('AP 不足时', style: strong),
            space,
            Expanded(
              child: Text(
                note ??
                    (active.isEmpty
                        ? '停止周回'
                        : active
                              .map((e) => '${labels[e.key]}最多 ${e.value} 次')
                              .join('、')),
                style: active.isEmpty ? caption : strong.copyWith(color: sea),
                textAlign: TextAlign.end,
              ),
            ),
          ],
        ),
        Row(
          spacing: 6,
          children: [for (final e in choices.entries) choice(e.key, e.value)],
        ),
      ],
    );
  }
}
