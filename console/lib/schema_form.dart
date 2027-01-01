import 'package:material_ui/material_ui.dart';

import 'session.dart';
import 'tasks.dart';
import 'widgets.dart';
import 'workshop/fields.dart';
import 'workshop/panels.dart';

const fieldLabels = <String, String>{
  'count': '场次上限',
  'automatic': '自动编队',
  'useCurrentTeam': '沿用当前队伍（未指定成员时）',
  'stopOnBondMax': '检测到满绊时停止',
  'supportRefreshInterval': '每隔几场刷新助战',
  'spectrumAlpha': 'M·光谱追忆战 α',
  'autoEquip': '自动配置礼装',
  'substituteSupport': '允许替换助战',
  'scope': '库存范围',
  'bondOnly': '只识别羁绊礼装',
  'boxStage': '练度扫描阶段',
  'pageLimit': '最多扫描页数',
  'detailLimit': '最多读取详情数',
  'importScope': '扫描范围',
  'limit': '执行次数上限',
  'side': '兑换对象',
  'skip': '跳过剧情',
  'ten': '每批十连',
  'oneClick': '一键领取',
  'items': '素材图标名',
  'bonuses': '加成图标名',
  'probe': '探测',
  'resets': '重置次数上限',
  'costLimit': 'COST 上限',
  'maxAP': '自然 AP 上限',
  'maxStormPods': '冠位强制消耗风暴罐上限',
  'stormPodExchange': '风暴罐兑换上限',
  'questId': '关卡 ID',
  'phase': '关卡小节',
  'maxTrials': '试算次数上限',
  'maxWarId': '最大章节 ID',
  'rotation': '满绊处理',
  'autoStrategy': '周回策略',
  'weeklyStrategy': '周常战斗方式',
  'questIds': '候选关卡 ID',
  'attacker': '主攻手 ID',
  'mysticCodeId': '御主礼装 ID',
  'offline': '仅使用离线数据',
  'exclude': '排除从者 ID',
  'require': '必选从者 ID',
  'jpEnemyHashes': '已核对的日服敌方样本',
  'jpEnemyHash': '已核对的日服样本版本',
  'bondHandling': '关前满绊检查',
  'cards': '普通卡融合',
  'np': '宝具',
  'equip': '礼装融合',
  'limits': '本次资源上限',
  'fusion': '融合识别',
  'project': '作业',
  'name': '名称',
  'kind': '类型',
  'query': '关键词',
  'page': '页码',
  'pageSize': '每页条数',
  'page_size': '每页条数',
  'section': '资料分类',
  'part': '资料类别',
  'topic': '帮助主题',
  'key': '关卡标识',
  'id': '条目 ID',
  'teamId': '队伍 ID',
  'servantId': '从者 ID',
  'svtId': '从者 ID',
  'skills': '技能等级',
  'level': '等级',
  'maxTurns': '回合上限',
  'servant': '从者',
  'equipId': '礼装 ID',
  'mysticCode': '御主礼装',
  'team': '队伍',
  'turn': '回合',
  'turns': '回合计划',
  'actions': '行动',
  'action': '行动',
  'skill': '技能序号',
  'actor': '执行者',
  'choice': '技能选项',
  'target': '目标',
  'targets': '目标列表',
  'enemy': '敌方目标',
  'support': '助战',
  'slot': '编队位置',
  'in': '换入',
  'out': '换出',
  'mode': '模式',
  'ownedOnly': '仅限持有',
  'excludeServants': '排除从者',
  'scopes': '羁绊加成范围',
  'ascension': '灵基阶段',
  'questKey': '关卡标识',
  'confirmedMlbOnly': '只采用已确认满破的加成',
  'ownedServantsOnly': '仅限持有从者',
  'ownedEquipsOnly': '仅限持有礼装',
  'modifyEquips': '允许调整现有礼装',
  'reservedSupportSlot': '预留助战位置',
  'instance_id': 'MXU 标签 ID',
  'option': '选项键',
  'task': '任务名',
  'tasks': '任务列表',
  'options': '任务选项',
  'run_id': 'MXU 运行 ID',
  'changes': '修改列表',
  'expected': '最终任务顺序',
  'op': '操作',
  'step': '任务步骤',
  'bondBase': '基础羁绊',
  'runs': '场次',
  'amount': '数量',
  'value': '值',
  'index': '序号',
  'text': '文本',
  'source': '来源',
  'config': '配置',
  'data': '内容',
  'equipAtk': '礼装攻击力',
  'npLevel': '宝具等级',
  'buffs': '增益',
  'appendLvs': '追加技能等级',
  'tdLv': '宝具等级',
  'skillLvs': '技能等级',
  'limitCount': '灵基阶段',
  'equips': '礼装',
  'color': '卡色',
  'requiredConfirmations': '需要确认的风险',
  'refills': '补体额度',
  'seals': '令咒',
  'flameLimits': '梦火上限',
  'disableRecovery': '禁用自动恢复',
  'drops': '掉落目标',
};
const enumLabels = <String, String>{
  'both': '从者与礼装',
  'servants': '仅从者',
  'equips': '概念礼装',
  'female': '女性',
  'male': '男性',
  'native': '原生战斗',
  'laplace': 'Laplace 验证',
  'servant': '从者',
  'equip': '概念礼装',
  'mysticCode': '御主礼装',
  'mystic_code': '御主礼装',
  'quest': '关卡',
  'skills': '技能',
  'np': '宝具',
  'traits': '特性',
  'stats': '属性',
  'owned': '持有情况',
  'summary': '概览',
  'restrictions': '出战限制',
  'enemies': '各波敌人',
  'all': '全部满足',
  'any': '满足任一',
  'bond': '羁绊',
  'weekly': '周常',
  'vision': '视觉识别',
  'data_import': '数据导入',
  'farm': '自动配队',
  'tactics': '战术',
  'cards': '指令卡',
  'state': '战斗状态',
  'modules': '增强模块',
  'mcp': '本地服务',
  'append': '追加',
  'replace': '替换',
  'retire': '退场',
  'swap': '换人',
  'skill': '从者技能',
  'master': '御主技能',
  'auto': '自动',
  'card': '指令卡',
  'quick': '绿卡',
  'arts': '蓝卡',
  'buster': '红卡',
  'add': '添加',
  'remove': '移除',
  'update': '修改',
  'move': '移动',
};
const boxStageLabels = {
  'bind': '核验账号',
  'bind_legacy': '绑定旧库存',
  'full': '全量扫描',
  'repair': '修复缺失项',
  'resume': '继续扫描',
  'levels': '等级与再临',
  'np_list': '宝具等级',
  'atkFou': '攻击芙芙',
  'hpFou': '生命芙芙',
  'skills': '主动技能',
  'append': '追加技能',
  'np': '宝具等级',
  'mystic': '御主礼装',
  'equips': '概念礼装',
  'details': '从者详情',
  'rank': '强化本进度',
  'interlude': '幕间进度',
};
String valueLabel(String key, dynamic v) {
  if (key == 'importScope') return scopes[v] ?? '$v';
  if (key == 'boxStage') return boxStageLabels[v] ?? '$v';
  if (key == 'rotation') return rotations[v] ?? '$v';
  if (key == 'autoStrategy') return farmStrategies[v] ?? '$v';
  if (key == 'bondHandling') return bonds[v] ?? '$v';
  if (v is bool) return v ? '开启' : '关闭';
  return enumLabels[v] ?? '$v';
}

String fieldName(String key, Json spec) =>
    spec['title'] ?? fieldLabels[key] ?? key;

List<Json> alternatives(Json spec) {
  final variants = spec['anyOf'] ?? spec['oneOf'];
  if (variants is List) return rows(variants).expand(alternatives).toList();
  if (spec['type'] is List) {
    return [
      for (final type in spec['type']) {...spec, 'type': type},
    ];
  }
  return [spec];
}

Object? seedValue(Json spec) {
  if (spec.containsKey('default')) return _copyField(spec['default']);
  final choices = alternatives(spec);
  if (choices.any((v) => v['type'] == 'null')) return null;
  final s = choices.first;
  if (s.containsKey('const')) return s['const'];
  if (s['enum'] is List && s['enum'].isNotEmpty) return s['enum'].first;
  return switch (s['type']) {
    'object' => initialValues(s),
    'array' => <dynamic>[],
    'boolean' => false,
    'integer' || 'number' => s['minimum'] ?? 0,
    'null' => null,
    _ => '',
  };
}

// A partially typed number is immutable but not JSON-serializable. Only the
// mutable containers need to be copied while the form stays in memory.
dynamic _copyField(dynamic value) => switch (value) {
  Json map => <String, dynamic>{
    for (final e in map.entries) e.key: _copyField(e.value),
  },
  List list => <dynamic>[for (final item in list) _copyField(item)],
  _ => value,
};

Json copyFormFields(Json values) => _copyField(values) as Json;

Json initialValues(Json schema) {
  final fields = schema['properties'] as Json? ?? {};
  return {
    for (final e in fields.entries)
      if ((schema['required'] as List? ?? []).contains(e.key) ||
          e.value.containsKey('default'))
        e.key: seedValue(e.value),
  };
}

bool schemaType(Json spec, dynamic value) {
  if (spec.containsKey('const') && spec['const'] != value) return false;
  if (spec['enum'] is List && !spec['enum'].contains(value)) return false;
  return switch (spec['type']) {
    'string' => value is String,
    'integer' => value is int,
    'number' => value is num,
    'object' => value is Json,
    'array' => value is List,
    'boolean' => value is bool,
    'null' => value == null,
    _ => true,
  };
}

/// Validate required, typed and bounded values before transport. The server
/// remains authoritative for conditional rules, file bindings and risks.
void checkInput(Json spec, dynamic value, [String label = '参数']) {
  final candidates = alternatives(spec);
  if (candidates.length > 1) {
    for (final s in candidates) {
      try {
        checkInput(s, value, label);
        return;
      } on FormatException {
        continue;
      }
    }
    throw FormatException('$label 的内容与可选类型不符');
  }
  final s = candidates.single;
  if (!schemaType(s, value)) throw FormatException('请检查「$label」的格式');
  if (value is Json) {
    final props = s['properties'] as Json? ?? {};
    for (final key in s['required'] ?? []) {
      if (!value.containsKey(key)) {
        throw FormatException('请填写「${fieldName(key, props[key] ?? {})}」');
      }
    }
    for (final e in value.entries) {
      final field = props[e.key] ?? s['additionalProperties'];
      if (field == false) throw FormatException('未声明的选项 ${e.key}');
      if (field is Json) checkInput(field, e.value, fieldName(e.key, field));
    }
  } else if (value is List) {
    if (value.length < (s['minItems'] ?? 0) ||
        value.length > (s['maxItems'] ?? double.infinity)) {
      throw FormatException('$label 的条目数量超限');
    }
    if (s['uniqueItems'] == true && value.toSet().length != value.length) {
      throw FormatException('$label 存在重复值');
    }
    if (s['items'] is Json) {
      for (final (i, v) in value.indexed) {
        checkInput(s['items'], v, '$label · 第 ${i + 1} 项');
      }
    }
  } else if (value is num) {
    if (!value.isFinite ||
        value < (s['minimum'] ?? double.negativeInfinity) ||
        value > (s['maximum'] ?? double.infinity)) {
      throw FormatException('$label 超出范围');
    }
  } else if (value is String) {
    if (value.length < (s['minLength'] ?? 0) ||
        value.length > (s['maxLength'] ?? double.infinity)) {
      throw FormatException('$label 的长度不符');
    }
    if (s['pattern'] is String && !RegExp(s['pattern']).hasMatch(value)) {
      throw FormatException('$label 的格式不符');
    }
  }
}

String _typeName(Json s) {
  final tag =
      (s['properties'] as Json?)?['op'] ?? (s['properties'] as Json?)?['kind'];
  if (tag?['enum'] is List && tag['enum'].length == 1) {
    if (tag['enum'][0] == 'skill' && s['properties']['choice'] != null) {
      return '从者技能（带选项）';
    }
    return valueLabel('op', tag['enum'][0]);
  }
  return s['title'] ??
      const {
        'string': '文本',
        'integer': '整数',
        'object': '按字段填写',
        'number': '数值',
        'boolean': '开关',
        'array': '列表',
        'null': '不指定',
      }[s['type']] ??
      '选项';
}

class SchemaFields extends StatelessWidget {
  const SchemaFields(
    this.schema,
    this.values,
    this.changed, {
    this.exclude = const {},
    this.compact = false,
    super.key,
  });
  final Json schema, values;
  final VoidCallback changed;
  final Set<String> exclude;
  final bool compact;
  @override
  Widget build(BuildContext context) {
    final props = schema['properties'] as Json? ?? {};
    final required = (schema['required'] as List? ?? []).toSet();
    return stack([
      for (final e in props.entries)
        if (!exclude.contains(e.key))
          KeyedSubtree(
            key: ValueKey(e.key),
            child: Builder(
              builder: (_) {
                final k = e.key, spec = e.value as Json;
                final present = values.containsKey(k);
                final title = fieldName(k, spec);
                if (!present && !required.contains(k)) {
                  return Align(
                    alignment: Alignment.centerLeft,
                    child: TextButton.icon(
                      onPressed: () {
                        values[k] = seedValue(spec);
                        changed();
                      },
                      icon: const Icon(Icons.add_circle_outline, size: 18),
                      label: Text(title),
                    ),
                  );
                }
                return Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(
                      child: _FormValue(k, spec, values[k], (v) {
                        values[k] = v;
                        changed();
                      }, compact: compact),
                    ),
                    if (!required.contains(k))
                      IconButton(
                        tooltip: '恢复默认',
                        onPressed: () {
                          values.remove(k);
                          changed();
                        },
                        icon: const Icon(Icons.close_rounded, size: 17),
                      ),
                  ],
                );
              },
            ),
          ),
    ]);
  }
}

// Preserve the chosen number type while the user is editing an empty or partial number.
class _IncompleteNumber {
  const _IncompleteNumber(this.text, this.type);
  final String text, type;
  @override
  String toString() => text;
}

int variantIndex(List<Json> variants, dynamic value) =>
    variants.indexWhere((s) {
      if (value is _IncompleteNumber) return s['type'] == value.type;
      if (!schemaType(s, value)) return false;
      if (value is Json) {
        final ps = s['properties'] as Json? ?? {};
        if (s['additionalProperties'] == false &&
            value.keys.any((k) => !ps.containsKey(k))) {
          return false;
        }
        if ((s['required'] as List? ?? []).any((k) => !value.containsKey(k))) {
          return false;
        }
        for (final key in ['op', 'kind']) {
          if (ps[key] != null &&
              value[key] != null &&
              !schemaType(ps[key], value[key])) {
            return false;
          }
        }
      }
      return true;
    });

class _FormValue extends StatelessWidget {
  const _FormValue(
    this.name,
    this.spec,
    this.value,
    this.onChanged, {
    this.compact = false,
  });
  final String name;
  final Json spec;
  final dynamic value;
  final ValueChanged<dynamic> onChanged;
  final bool compact;
  @override
  Widget build(BuildContext context) {
    final variants = alternatives(spec);
    final selected = variantIndex(variants, value);
    final index = selected < 0 ? 0 : selected, s = variants[index];
    final title = fieldName(name, spec);
    final help = s['description'] ?? spec['description'];
    return stack([
      if (variants.length > 1)
        chooseField<int>('$title · 类型', index, {
          for (final (i, v) in variants.indexed) i: _typeName(v),
        }, (i) => onChanged(seedValue(variants[i]))),
      if (s['type'] != 'null')
        KeyedSubtree(
          key: ValueKey((name, index)),
          child: field(context, s, title),
        ),
      if (!compact && help is String && help.isNotEmpty && s['type'] != 'null')
        Text(help, style: caption),
    ]);
  }

  Widget field(BuildContext context, Json s, String title) {
    if (s['enum'] is List) {
      return chooseField<Object>(title, value ?? s['enum'].first, {
        for (final item in s['enum']) ?item: valueLabel(name, item),
      }, onChanged);
    }
    switch (s['type']) {
      case 'boolean':
        return toggle(title, value == true, onChanged);
      case 'object':
        final obj = value is Json ? value as Json : <String, dynamic>{};
        if (s['properties'] != null) {
          return group(title, [
            SchemaFields(s, obj, () => onChanged(obj)),
          ], open: true);
        }
        final type = s['additionalProperties'] is Json
            ? s['additionalProperties'] as Json
            : <String, dynamic>{'type': 'string'};
        return group(title, [
          for (final key in obj.keys)
            Row(
              key: ValueKey(key),
              children: [
                Expanded(
                  child: _FormValue(key, type, obj[key], (v) {
                    obj[key] = v;
                    onChanged(obj);
                  }),
                ),
                IconButton(
                  tooltip: '删除',
                  onPressed: () {
                    obj.remove(key);
                    onChanged(obj);
                  },
                  icon: const Icon(Icons.remove_circle_outline),
                ),
              ],
            ),
          action('添加条目', () async {
            final k = await prompt(
              context,
              '添加$title',
              '',
              note: name == 'jpEnemyHashes' ? '填写已核对的关卡 ID' : '输入选项名称',
            );
            if (k == null || !context.mounted) return;
            obj.putIfAbsent(k, () => seedValue(type));
            onChanged(obj);
          }),
        ], open: true);
      case 'array':
        final item = s['items'] as Json? ?? {'type': 'string'};
        final items = value is List ? value as List : <dynamic>[];
        if (['integer', 'number', 'string'].contains(item['type']) &&
            item['enum'] == null) {
          return line('$title（逗号分隔）', items.join(', '), (text) {
            onChanged([
              for (final part
                  in text
                      .split(RegExp(r'[,，、\n]'))
                      .map((t) => t.trim())
                      .where((t) => t.isNotEmpty))
                switch (item['type']) {
                  'integer' => int.tryParse(part) ?? part,
                  'number' => num.tryParse(part) ?? part,
                  _ => part,
                },
            ]);
          });
        }
        return group('$title · ${items.length}', [
          for (final (i, v) in items.indexed)
            Row(
              key: ObjectKey(v is Map || v is List ? v : i),
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(
                  child: _FormValue('第 ${i + 1} 项', item, v, (next) {
                    items[i] = next;
                    onChanged(items);
                  }),
                ),
                Column(
                  children: [
                    if (i > 0)
                      IconButton(
                        tooltip: '上移',
                        onPressed: () {
                          items.insert(i - 1, items.removeAt(i));
                          onChanged(items);
                        },
                        icon: const Icon(Icons.arrow_upward, size: 17),
                      ),
                    IconButton(
                      tooltip: '删除',
                      onPressed: () {
                        items.removeAt(i);
                        onChanged(items);
                      },
                      icon: const Icon(Icons.delete_outline, size: 17),
                    ),
                  ],
                ),
              ],
            ),
          if (items.length < (s['maxItems'] ?? double.infinity))
            action('添加$title', () {
              items.add(seedValue(item));
              onChanged(items);
            }, icon: Icons.add),
        ], open: true);
      case 'integer':
      case 'number':
        final range = [
          if (s['minimum'] != null) '${s['minimum']}',
          if (s['maximum'] != null) '${s['maximum']}',
        ];
        final note = range.length == 2 ? ' (${range.join('–')})' : '';
        return line(
          '$title$note',
          value,
          (v) => onChanged(
            (s['type'] == 'integer' ? int.tryParse(v) : num.tryParse(v)) ??
                _IncompleteNumber(v, s['type']),
          ),
        );
      default:
        return line(title, value, (v) => onChanged(v));
    }
  }
}

Future<Json?> schemaDialog(
  BuildContext context,
  String title,
  Json schema,
  Json initial, {
  String? note,
  String submit = '应用',
  List<Widget> extra = const [],
}) {
  var values = copyJson(initial);
  String? problem;
  int revision = 0;
  return sheet<Json>(
    context,
    title,
    (ctx, update) => stack([
      if (note != null) Text(note, style: caption),
      ...extra,
      SchemaFields(
        schema,
        values,
        () => update(() {
          problem = null;
        }),
        key: ValueKey(revision),
      ),
      if (problem != null) Text(problem!, style: TextStyle(color: bad)),
      footer(
        ctx,
        submit,
        () {
          try {
            checkInput(schema, values);
            Navigator.pop(ctx, values);
          } catch (e) {
            update(() => problem = message(e));
          }
        },
        extra: TextButton(
          onPressed: () => update(() {
            values = initialValues(schema);
            revision++;
            problem = null;
          }),
          child: const Text('恢复默认'),
        ),
      ),
    ]),
    width: 610,
  );
}
