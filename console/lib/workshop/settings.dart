import 'package:material_ui/material_ui.dart';

import '../session.dart';
import '../tasks.dart';
import '../widgets.dart';
import 'fields.dart';
import 'model.dart';
import 'panels.dart';

Future<void> vision(BuildContext context, WorkshopModel m) async {
  final state = await m.tool('vision');
  if (!context.mounted) return;
  final cfg = copyJson(state['config']), profiles = rows(state['profiles']);
  Json? result;
  await panel<void>(context, 'AI 视觉兜底', (ctx, update, run) {
    final manual = cfg['provider'] != 'opencode';
    void reset() {
      cfg['allow_remote'] = false;
      cfg['use_env_key'] = false;
      result = null;
    }

    Future<void> submit(bool test) async {
      final args = {'config': cfg, 'revision': state['revision']};
      if (test) {
        if (!await ask(ctx, '测试视觉连接？', '向所选服务发送合成色卡，可能产生调用费用。', '发送色卡')) return;
        result = await m.tool('testVision', args);
      } else {
        if (cfg['enabled'] == true &&
            !await ask(
              ctx,
              '开启实战兜底？',
              '下一场普通战斗起，必要时向 ${cfg['endpoint']} 发送游戏画面。',
              '保存并启用',
            )) {
          return;
        }
        await m.tool('saveVision', args);
        if (ctx.mounted) Navigator.pop(ctx);
        if (context.mounted) toast(context, '视觉配置已保存');
      }
    }

    return stack([
      toggle(
        '实战中允许视觉兜底',
        cfg['enabled'],
        (v) => update(() => cfg['enabled'] = v),
      ),
      chooseField<String>(
        '模型连接',
        manual ? '' : cfg['endpoint'],
        {
          '': '手动 · OpenAI 兼容接口',
          for (final p in profiles)
            p['id']: 'OpenCode · ${p['model']} · ${p['network']}',
        },
        (v) => update(() {
          final p = profiles.where((p) => p['id'] == v).firstOrNull;
          reset();
          cfg.addAll({
            'provider': p == null ? 'openai_compatible' : 'opencode',
            'endpoint': v,
            'model': p?['model'] ?? '',
            if (p != null) 'timeout_s': 12,
          });
        }),
      ),
      if (manual) ...[
        line(
          '接口地址',
          cfg['endpoint'],
          (v) => update(() {
            reset();
            cfg['endpoint'] = v.trim();
          }),
        ),
        line('模型名称', cfg['model'], (v) => cfg['model'] = v.trim()),
        toggle(
          '使用环境变量 MAAFGO_VISION_API_KEY',
          cfg['use_env_key'],
          (v) => update(() => cfg['use_env_key'] = v),
        ),
        Text(
          state['keyAvailable'] == true
              ? '已检测到环境密钥'
              : '未检测到环境密钥。请勿把密钥填进地址或模型名。',
          style: caption,
        ),
      ],
      toggle(
        '允许向远程服务发送图像，可能产生费用',
        cfg['allow_remote'],
        (v) => update(() => cfg['allow_remote'] = v),
      ),
      if (!manual) Text('OpenCode 的局域网 HTTP 连接未加密，请仅在可信网络使用。', style: caption),
      flow([
        for (final e in const {
          'timeout_s': '超时（0.1–30 秒）',
          'min_confidence': '最低置信度（0.9–1）',
          'max_calls_per_turn': '每回合上限（1–4）',
          'max_calls_per_battle': '每场上限（1–20）',
        }.entries)
          SizedBox(
            width: 210,
            child: line(
              e.value,
              cfg[e.key],
              (v) => cfg[e.key] = num.tryParse(v),
              key: ValueKey((e.key, cfg['provider'])),
            ),
          ),
      ]),
      if (result != null) reportView(result),
      footer(
        ctx,
        '保存设置',
        () => run(() => submit(false)),
        extra: action('测试连接', () => run(() => submit(true))),
      ),
    ]);
  }, width: 590);
}

Future<void> policy(
  BuildContext context,
  WorkshopModel m, {
  VoidCallback? onSaved,
}) async {
  if (m.dirty || m.source == null || m.hash == null) {
    throw const FormatException('请先保存方案，再为已保存的版本配置额度。');
  }
  final identity = {'name': m.source, 'expectedHash': m.hash};
  final scope = m.workspace.draftScope;
  Json? project() => m.workspace.projects
      .where(
        (row) =>
            row['name'] == identity['name'] &&
            row['hash'] == identity['expectedHash'],
      )
      .firstOrNull;
  final mode = battleResources(project());
  if (mode == BattleResources.naturalOnly ||
      m.generated && mode != BattleResources.applesOnly) {
    throw const FormatException('此验证方案仅用自然 AP，不能追加资源。');
  }
  final applesOnly = mode == BattleResources.applesOnly;
  void checkProject() {
    if (m.workspace.draftScope != scope ||
        m.source != identity['name'] ||
        m.hash != identity['expectedHash'] ||
        battleResources(project()) != mode) {
      throw const FormatException('当前实例或方案已变化，请重新核对授权。');
    }
  }

  final inspect = await m.tool('inspect', identity);
  if (!context.mounted) return;
  checkProject();
  if (inspect['binding'] == 'invalid') {
    return reportDialog(context, '额度文件无效', inspect['blockers']);
  }
  final raw = copyJson(inspect['policy'] ?? {})..remove('sha256');
  final cfg = applesOnly ? applePolicy(raw) : raw;
  final preserve = applesOnly && inspect['binding'] == 'current';
  for (final k in [
    'refills',
    'refillReserves',
    if (!applesOnly) ...['flames', 'flameLimits', 'drops'],
  ]) {
    cfg[k] ??= <String, dynamic>{};
  }
  final apples = cfg['refills'] as Json;
  final order = {
    ...apples.keys,
    ...ordinaryApples,
    if (!applesOnly) 'colorful',
  }.toList();
  await panel<void>(context, '本机资源额度 · ${m.source}', (ctx, update, run) {
    Widget values(String key, String title, bool servant) {
      final table = cfg[key] as Json;
      return group(title, [
        for (final k in table.keys)
          flow([
            Text(
              servant ? m.catalog!.member({'svtId': int.tryParse(k)}) : k,
              style: strong,
            ),
            digits(
              servant ? '目标绊 11–15' : '掉落目标',
              table[k],
              (n) => table[k] = n,
              length: 4,
              key: ValueKey((key, k)),
            ),
            IconButton(
              tooltip: '移除',
              onPressed: () => update(() => table.remove(k)),
              icon: const Icon(Icons.remove_circle_outline),
            ),
          ]),
        action(servant ? '选择自有从者' : '添加掉落图标', () async {
          String? id;
          if (servant) {
            final selected = await catalogPicker(ctx, m, EntryKind.servant);
            id = selected?['id']?.toString();
          } else {
            id = await prompt(ctx, '掉落图标名', '', note: '填写本机模板名，保存前核对匹配结果。');
          }
          if (id != null && ctx.mounted) {
            update(() => table.putIfAbsent(id!, () => servant ? 11 : 1));
          }
        }),
      ]);
    }

    Future<void> preview() async {
      checkProject();
      // Restrict edits to apples without reauthorizing stale capabilities
      // or overwriting hidden entries and their position in a current policy.
      final keys = order.where(apples.containsKey).toList();
      final Json prior = preserve ? raw['refills'] ?? {} : {};
      if ((prior['colorful'] ?? 0) > 0 &&
          (cfg['refillReserves'] as Json).isNotEmpty) {
        throw const FormatException('已有圣晶石授权与库存底线互斥，请清空库存底线后再保存。');
      }
      for (final (i, key) in prior.keys.indexed) {
        if (!ordinaryApples.contains(key)) {
          keys.insert(i.clamp(0, keys.length), key);
        }
      }
      final submitted = {
        if (preserve) ...raw,
        ...cfg,
        'refills': {for (final k in keys) k: apples[k] ?? prior[k]},
      };
      final result = await m.tool('previewPolicy', {
        ...identity,
        'expectedPolicyHash': inspect['policyHash'],
        'policy': submitted,
      });
      if (!ctx.mounted) return;
      final accepted = await sheet<bool>(
        ctx,
        '确认本机额度',
        (c, _) => stack([
          Text('${m.workspace.name}  ·  ${m.source}', style: strong),
          Text('保存会授权使用下列资源。仅绑定此文件当前版本，不会启动任务。', style: TextStyle(color: bad)),
          if (preserve) Text('其他本机授权保持不变，固定冠位只允许本次明确选择的普通苹果。', style: caption),
          for (final k in order)
            Text(
              '${labels[k]}   最多 ${apples[k] ?? 0}   ${k == 'colorful' ? '' : '保留 ${cfg['refillReserves'][k] ?? 0}'}',
              style: k == 'colorful' ? TextStyle(color: bad) : strong,
            ),
          if (!applesOnly) ...[
            Text(
              '令咒 ${cfg['seals'] ?? 0}   ·   梦火额度 ${cfg['flameLimits']}   ·   目标 ${cfg['flames']}',
            ),
            Text('掉落 ${cfg['drops']}   ·   异常恢复 ${cfg['recovery'] ?? '关闭'}'),
          ],
          if (result['ready'] != true) reportView(result['blockers']),
          group('模板检查', [reportView(result['templates'])]),
          footer(
            c,
            '确认授权并保存',
            result['ready'] == true ? () => Navigator.pop(c, true) : null,
          ),
        ]),
        width: 650,
      );
      if (accepted != true || !ctx.mounted) return;
      checkProject();
      final saved = await m.tool('confirmPolicy', {
        'ticket': result['ticket'],
        'confirm': true,
      });
      if (saved['binding'] != 'current' ||
          saved['name'] != identity['name'] ||
          saved['hash'] != identity['expectedHash']) {
        throw const FormatException('未确认当前方案授权，请重新核对。');
      }
      if (m.workspace.limitsFor(project()) != null) m.workspace.clearLimits();
      onSaved?.call();
      if (ctx.mounted) Navigator.pop(ctx);
      if (context.mounted) toast(context, '已绑定到当前方案版本');
    }

    return stack([
      Text(
        applesOnly
            ? '固定冠位方案仅授权普通苹果。上限按补体确认次数计算，留空或填 0 表示不使用。保存后还需单独选择本次额度。'
            : '按从上到下的顺序补充 AP。额度留空或填 0 表示不允许使用。任务中心仍按自身的预检限制执行。',
        style: caption,
      ),
      if (applesOnly)
        Text(
          '默认自上而下补体。设置库存底线后，按金、银、蓝、铜顺序补体，每种启用的苹果都需填写底线，可填 0。',
          style: caption,
        ),
      if (inspect['binding'] == 'stale')
        Text(
          applesOnly ? '原额度已过期，请核对苹果额度。保存时不沿用旧版本的其他授权。' : '原额度绑定已过期，请逐项核对。',
          style: TextStyle(color: bad),
        ),
      for (final (i, k) in order.indexed)
        flow([
          IconButton(
            tooltip: '提高优先级',
            onPressed: i == 0
                ? null
                : () => update(() => order.insert(i - 1, order.removeAt(i))),
            icon: const Icon(Icons.arrow_upward_rounded),
          ),
          digits(
            '${labels[k]}上限',
            apples[k],
            (v) => optional(apples, k, v),
            length: 4,
            key: ValueKey('qty$k'),
          ),
          if (k != 'colorful')
            digits(
              '库存底线',
              cfg['refillReserves'][k],
              (v) => optional(cfg['refillReserves'], k, v),
              length: 6,
              key: ValueKey('min$k'),
            )
          else
            Text('消耗圣晶石', style: TextStyle(color: bad)),
        ]),
      if (!applesOnly) ...[
        digits(
          '令咒上限（0–3）',
          cfg['seals'],
          (v) => optional(cfg, 'seals', v),
          width: 175,
        ),
        group('梦火 · 位置上限', [
          flow([
            for (int i = 1; i <= 6; i++)
              digits(
                '$i 号位',
                cfg['flameLimits']['$i'],
                (v) => optional(cfg['flameLimits'], '$i', v),
              ),
          ]),
        ]),
        values('flames', '梦火 · 目标羁绊', true),
        values('drops', '掉落目标', false),
        toggle(
          '允许异常恢复',
          cfg['recovery'] != null,
          (v) => update(
            () => optional(
              cfg,
              'recovery',
              v
                  ? {'layer': m.workspace.device['layer'], 'launcher': false}
                  : null,
            ),
          ),
        ),
        if (cfg['recovery'] != null) ...[
          chooseField('恢复区服', cfg['recovery']['layer'], const {
            'cn': '国服',
            'jp': '日服',
          }, (v) => update(() => cfg['recovery']['layer'] = v)),
          toggle(
            '允许从启动器恢复',
            cfg['recovery']['launcher'] == true,
            (v) => update(() => cfg['recovery']['launcher'] = v),
          ),
          digits(
            '卡死检测（45–600 秒）',
            cfg['recovery']['frozenSeconds'],
            (v) => optional(cfg['recovery'], 'frozenSeconds', v),
            width: 220,
          ),
        ],
      ],
      footer(ctx, '检查并预览', () => run(preview)),
    ]);
  }, width: 632);
}
