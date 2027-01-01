import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/project_schema.dart';
import 'package:maafgo_enhanced/project_tasks.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:maafgo_enhanced/widgets.dart';

class _Catalog implements Gateway {
  final calls = <Json>[];
  final tasks = <Json>[
    {
      'name': '未发布任务',
      'available': true,
      'options': ['类型'],
      'description': '示例',
    },
    {'name': '日服限定', 'available': false, 'options': []},
    {'name': '__MXU_SLEEP__', 'label': '倒计时', 'builtin': true},
    {'name': '__MXU_NOTIFY__', 'label': '系统通知', 'builtin': true},
    {'name': '__MXU_KILLPROC__', 'label': '结束进程', 'builtin': true},
    {'name': '__MXU_POWER__', 'label': '电脑操作', 'builtin': true},
    {
      'name': projectEditor,
      'available': true,
      'options': [editorOption],
    },
    for (int i = 0; i < 50; i++)
      {'name': '新任务$i', 'options': [], 'available': true},
  ];
  final options = <String, Json>{
    '类型': {
      'type': 'select',
      'default': 'a',
      'cases': [
        {'name': 'a', 'label': '默认模式'},
        {
          'name': 'b',
          'label': '自定义模式',
          'option': ['二级开关', '候选列表'],
        },
      ],
    },
    '二级开关': {
      'type': 'switch',
      'default': 'No',
      'cases': [
        {
          'name': 'Yes',
          'option': ['输入组', '本机文件'],
        },
        {'name': 'No'},
      ],
    },
    '输入组': {
      'type': 'input',
      'default': {'a': '3', 'b': '5'},
      'cases': [
        {
          'name': 'a',
          'label': '行动次数',
          'pipeline_type': 'int',
          'verify': r'^[1-9]\d*$',
        },
        {'name': 'b', 'label': '角色编号', 'pipeline_type': 'int'},
      ],
    },
    '本机文件': {
      'type': 'scan_select',
      'default': '',
      'cases': [
        {'name': '预设.json'},
      ],
    },
    '候选列表': {
      'type': 'checkbox',
      'default': [],
      'cases': [
        for (int i = 0; i <= 100; i++) {'name': '编号 $i'},
      ],
    },
    editorOption: {
      'type': 'select',
      'default': 'open',
      'cases': [
        {'name': 'open'},
        {'name': 'stop'},
      ],
    },
    '强化从者-全从者列表': {
      'type': 'select',
      'default': '甲',
      'cases': [
        {'name': '甲'},
        {'name': '乙'},
      ],
    },
  };
  final builtins = <String, List<Json>>{
    '__MXU_SLEEP__': [
      {
        'type': 'input',
        'name': '__MXU_SLEEP_OPTION__',
        'description': '等待秒数',
        'default': 5,
        'fields': ['sleep_time'],
      },
    ],
    '__MXU_NOTIFY__': [
      {
        'type': 'input',
        'name': '__MXU_NOTIFY_OPTION__',
        'description': '本机系统通知',
        'default': {'title': '通知', 'body': ''},
        'fields': ['title', 'body'],
      },
    ],
    '__MXU_KILLPROC__': [
      {
        'type': 'switch',
        'name': 'self',
        'default': true,
        'description': '结束当前队列',
        'fields': ['self'],
      },
      {
        'type': 'select',
        'name': 'program',
        'default': null,
        'description': '许可程序',
        'fields': ['program'],
        'cases': [
          {'name': '预设程序'},
        ],
      },
    ],
    '__MXU_POWER__': [
      {
        'name': 'power',
        'type': 'select',
        'default': null,
        'fields': ['action'],
        'allowed': ['mute'],
        'description': '允许的操作',
        'cases': [
          {'name': 'mute'},
          {'name': 'shutdown'},
        ],
      },
    ],
  };
  @override
  Future<Json> call(String name, Json args) async {
    expect(name, 'inspect_mxu_task');
    expect(args['instance_id'], 'native');
    expect(args['page_size'], 50);
    calls.add(args);
    final spec = options[args['option']];
    final list = spec == null
        ? builtins[args['task']] ?? tasks
        : rows(spec['cases']);
    final page = args['page'] as int;
    return {
      'instance': args['instance'],
      'mode': 'native',
      'total': list.length,
      'page': page,
      if (spec != null)
        'option': <String, dynamic>{
          'name': args['option'],
          'type': spec['type'],
          'default': spec['default'],
        },
      'items': list.skip((page - 1) * 50).take(50).toList(),
    };
  }

  @override
  Future<void> close() async {}
  @override
  Future<Json> catalog(Json _) async =>
      throw StateError('unexpected collection request');
  @override
  String? portrait(int id, bool equip) => null;
}

class _Bundled extends _Catalog implements WorkshopGateway {
  bool fail = false;
  @override
  Future<Json> workshop(Json device, String method, Json args) async {
    expect(method, 'projectMetadata');
    if (fail) throw const FormatException('旧版服务');
    return {
      'task': args['task'],
      'roots': ['新增开关'],
      'fields': {
        '新增开关': <String, dynamic>{
          'option': <String, dynamic>{
            'name': '新增开关',
            'type': 'switch',
            'default': 'Yes',
          },
          'items': [
            {
              'name': 'Yes',
              'option': ['本机文件'],
            },
            {'name': 'No'},
          ],
        },
      },
    };
  }
}

Future<void> _click(WidgetTester t, String label) async {
  final f = find.text(label).last;
  await t.ensureVisible(f);
  await t.tap(f);
  await t.pumpAndSettle();
}

void main() {
  late _Catalog api;
  late ProjectCatalog catalog;
  late Workspace workspace;
  setUp(() {
    api = _Catalog();
    workspace = Workspace(api, true, {'instance': 'profile-a', 'layer': 'cn'});
    catalog = ProjectCatalog(workspace);
  });
  test(
    'catalogue follows live edges and pagination, strips inactive branches',
    () async {
      final all = await catalog.tasks();
      expect(all.last['name'], '新任务49');
      final form = ProjectForm(catalog, all.first);
      await form.resolve();
      expect(form.fields.map((f) => f.key), ['类型']);
      form.values['类型'] = 'b';
      await form.resolve();
      expect(form.fields.last.cases.length, 101);
      expect(form.fields.map((e) => e.key), ['类型', '二级开关', '候选列表']);
      form.values.addAll({
        '二级开关': 'Yes',
        '候选列表': ['编号 100'],
        '本机文件': '预设.json',
        '输入组': {'a': 'x', 'b': '6'},
      });
      await form.resolve();
      expect(form.issues().keys, ['输入组']);
      form.values['输入组']['a'] = '2';
      final step = form.save();
      expect(step['options']['输入组']['b'], '6');
      expect(step['options']['候选列表'], ['编号 100']);
      form.values['类型'] = 'a';
      await form.resolve();
      expect(form.save()['options'], {'类型': 'a'});
      expect(api.calls.every((a) => a['instance'] == 'profile-a'), true);
    },
  );
  test('sensitive default target must be explicit and omitted permissions stay blocked', () async {
    final f = ProjectForm(catalog, {
      'name': '强化从者',
      'options': ['强化从者-全从者列表'],
    });
    await f.resolve();
    expect(f.save, throwsFormatException);
    f.values['强化从者-全从者列表'] = '乙';
    expect(f.save()['options'], {'强化从者-全从者列表': '乙'});
    final power = ProjectForm(catalog, api.tasks[5]);
    await power.resolve();
    power.values['power'] = 'shutdown';
    expect(power.save, throwsFormatException);
    power.values['power'] = 'mute';
    expect(power.save()['options'], {'power': 'mute'});
    final kill = ProjectForm(catalog, api.tasks[4]);
    await kill.resolve();
    expect(kill.fields.length, 1);
    kill.values['self'] = false;
    await kill.resolve();
    expect(kill.fields.length, 2);
    expect(kill.save, throwsFormatException);
    kill.values['program'] = '预设程序';
    kill.values['self'] = true;
    await kill.resolve();
    expect(kill.save()['options'].containsKey('program'), false);
  });
  test(
    'project preview is detached and never includes saved authorization',
    () {
      final steps = <Json>[
        {
          'name': '未发布任务',
          'options': {'类型': 'a'},
          'confirmRisks': ['sell'],
          'planId': 'old',
        },
      ];
      final preview = projectRequest(steps, api.tasks);
      steps.first['options']['类型'] = 'b';
      expect(preview, {
        'kind': 'project',
        'options': {
          'tasks': [
            {
              'name': '未发布任务',
              'options': {'类型': 'a'},
            },
          ],
        },
      });
      expect(
        () => projectRequest([
          {'name': '日服限定', 'options': {}},
        ], api.tasks),
        throwsFormatException,
      );
      expect(
        () => projectRequest([
          {'name': projectEditor, 'options': {}},
        ], api.tasks),
        throwsFormatException,
      );
      expect(
        () => projectRequest(List.filled(101, steps.first), api.tasks),
        throwsFormatException,
      );
    },
  );
  test(
    'bundled fields use live file scans and fall back to the native inspector',
    () async {
      final backend = _Bundled();
      final directory = ProjectCatalog(
        Workspace(backend, true, {'instance': 'new', 'layer': 'cn'}),
      );
      final form = ProjectForm(directory, backend.tasks.first);
      await form.resolve();
      expect(form.fields.map((f) => f.key), ['新增开关', '本机文件']);
      expect(backend.calls.single['option'], '本机文件');
      backend.fail = true;
      final fallback = ProjectForm(directory, backend.tasks.first);
      await fallback.resolve();
      expect(fallback.fields.single.key, '类型');
    },
  );
  testWidgets(
    'level-up mode remains explicit and custom levels expand dynamically',
    (t) async {
      const mode = '从者技能强化模式';
      api.tasks.insert(0, {
        'name': '技能升级',
        'options': [mode],
      });
      api.options[mode] = {
        'type': 'select',
        'default': 'all',
        'cases': [
          {'name': 'all', 'label': '强化全部技能到满级'},
          {
            'name': 'custom',
            'label': '强化指定技能到指定级',
            'option': ['技能1等级', '技能2等级', '技能3等级'],
          },
        ],
      };
      for (final i in [1, 2, 3]) {
        api.options['技能$i等级'] = {
          'type': 'select',
          'default': '1',
          'cases': [
            for (int j = 1; j <= 10; j++) {'name': '$j'},
          ],
        };
      }
      await t.pumpWidget(
        MaterialApp(
          theme: consoleTheme(),
          home: Scaffold(body: ProjectTasks(workspace, preview: (_) async {})),
        ),
      );
      await t.pumpAndSettle();
      await _click(t, '技能升级');
      await _click(t, '加入组合');
      expect(workspace.projectDraft, isEmpty);
      await t.tap(find.byType(DropdownButtonFormField<String>).first);
      await t.pumpAndSettle();
      await _click(t, '强化指定技能到指定级');
      for (final i in [1, 2, 3]) {
        expect(find.text('技能$i等级'), findsOneWidget);
      }
      await _click(t, '加入组合');
      expect(workspace.projectDraft.single['options'], {mode: 'custom'});
    },
  );
  testWidgets(
    'Closing a step preserves a detached draft that follows the original step',
    (t) async {
      await t.pumpWidget(
        MaterialApp(
          theme: consoleTheme(),
          home: Scaffold(body: ProjectTasks(workspace, preview: (_) async {})),
        ),
      );
      await t.pumpAndSettle();
      Future<void> close() async {
        await t.tap(find.byType(CloseButton).last);
        await t.pumpAndSettle();
      }

      String field() =>
          t.widget<TextField>(find.byType(TextField).last).controller!.text;
      await _click(t, '倒计时');
      await t.enterText(find.byType(TextFormField).last, '20');
      await close();
      expect(workspace.projectDraft, isEmpty);
      await _click(t, '倒计时');
      expect(field(), '20');
      await _click(t, '加入组合');
      final original = workspace.projectDraft.single;
      expect(workspace.stepInputs, isEmpty);
      Future<void> operate(int index, String action) async {
        await t.tap(find.byTooltip('操作第 $index 步'));
        await t.pumpAndSettle();
        await _click(t, action);
      }

      await operate(1, '修改参数');
      await t.enterText(find.byType(TextFormField).last, '7');
      await close();
      expect(original['options']['__MXU_SLEEP_OPTION__'], '20');
      await operate(1, '复制步骤');
      expect(workspace.projectDraft.length, 1);
      expect(find.textContaining('20 → 7'), findsOneWidget);
      await _click(t, '复制已保存值');
      await operate(2, '上移');
      await operate(1, '修改参数');
      expect(field(), '20');
      await _click(t, '取消');
      await operate(2, '修改参数');
      expect(field(), '7');
      await _click(t, '取消');
      expect(workspace.stepInputs, isEmpty);
      expect(original['options']['__MXU_SLEEP_OPTION__'], '20');
    },
  );

  testWidgets('search and list agree across layouts and clear together', (
    t,
  ) async {
    t.view.devicePixelRatio = 1;
    t.view.physicalSize = const Size(1180, 780);
    addTearDown(t.view.reset);
    await t.pumpWidget(
      MaterialApp(
        theme: consoleTheme(),
        home: Scaffold(body: ProjectTasks(workspace, preview: (_) async {})),
      ),
    );
    await t.pumpAndSettle();
    final field = find.widgetWithText(TextField, '搜索任务或用途');
    await t.enterText(field, '  新任务49 ');
    for (final width in [600.0, 1180.0, 600.0]) {
      t.view.physicalSize = Size(width, 780);
      await t.pumpAndSettle();
      expect(t.widget<TextField>(field).controller!.text, '  新任务49 ');
      expect(find.text('新任务49'), findsOneWidget);
      expect(find.text('未发布任务'), findsNothing);
    }
    await t.tap(find.byTooltip('清除筛选'));
    await t.pumpAndSettle();
    expect(t.widget<TextField>(field).controller!.text, isEmpty);
    expect(find.text('未发布任务'), findsOneWidget);
  });

  testWidgets(
    'Multiple drafts are reviewed together and stale confirmation cannot apply',
    (t) async {
      final first = <String, dynamic>{
        'name': '未发布任务',
        'options': {'类型': 'b', '二级开关': 'Yes'},
      };
      final second = <String, dynamic>{
        'name': '__MXU_SLEEP__',
        'options': {'__MXU_SLEEP_OPTION__': '2'},
      };
      workspace.projectDraft.addAll([first, second]);
      workspace.stepInputs[first] = {'类型': 'a', '二级开关': 'Yes'};
      workspace.stepInputs[second] = {'__MXU_SLEEP_OPTION__': '3'};
      final requests = <Json>[];
      await t.pumpWidget(
        MaterialApp(
          theme: consoleTheme(),
          home: Scaffold(
            body: ProjectTasks(
              workspace,
              preview: (r) async => requests.add(r),
            ),
          ),
        ),
      );
      await t.pumpAndSettle();
      await _click(t, '预检组合');
      expect(find.textContaining('自定义模式 → 默认模式'), findsOneWidget);
      expect(find.textContaining('不再生效'), findsOneWidget);
      expect(find.textContaining('2 → 3'), findsOneWidget);
      await t.tap(find.byType(CloseButton).last);
      await t.pumpAndSettle();
      expect(workspace.stepInputs, hasLength(2));
      expect(requests, isEmpty);
      await _click(t, '预检组合');
      workspace.device['layer'] = 'jp';
      await _click(t, '应用暂存并预检');
      expect(workspace.stepInputs, hasLength(2));
      expect(workspace.projectDraft.first['options']['类型'], 'b');
      expect(requests, isEmpty);
    },
  );

  for (final width in [360.0, 1180.0]) {
    testWidgets('Review closed edits before previewing or copying at $width', (
      t,
    ) async {
      t.view.devicePixelRatio = 1;
      t.view.physicalSize = Size(width, 640);
      addTearDown(t.view.reset);
      const key = '__MXU_SLEEP_OPTION__';
      final requests = <Json>[];
      final original = <String, dynamic>{
        'name': '__MXU_SLEEP__',
        'options': {key: '20'},
      };
      workspace.projectDraft.add(original);
      workspace.stepInputs[original] = {key: '7'};
      await t.pumpWidget(
        MaterialApp(
          theme: consoleTheme(),
          home: Scaffold(
            body: ProjectTasks(
              workspace,
              preview: (r) async => requests.add(r),
            ),
          ),
        ),
      );
      await t.pumpAndSettle();
      if (width < 730) await _click(t, '组合  1');
      await _click(t, '预检组合');
      expect(find.text('第 1 步 · 倒计时'), findsOneWidget);
      expect(find.textContaining('20 → 7'), findsOneWidget);
      expect(requests, isEmpty);
      await _click(t, '继续修改');
      await t.enterText(find.byType(TextFormField).last, 'invalid');
      await t.tap(find.byType(CloseButton).last);
      await t.pumpAndSettle();
      await _click(t, '预检组合');
      expect(find.textContaining('请输入整数'), findsOneWidget);
      expect(
        t
            .widget<FilledButton>(find.widgetWithText(FilledButton, '应用暂存并预检'))
            .onPressed,
        isNull,
      );
      await _click(t, '按已保存值预检');
      expect(requests.single['options']['tasks'][0]['options'][key], '20');
      expect(workspace.stepInputs[original]![key], 'invalid');
      await _click(t, '预检组合');
      await _click(t, '继续修改');
      await t.enterText(find.byType(TextFormField).last, '15');
      await t.tap(find.byType(CloseButton).last);
      await t.pumpAndSettle();
      await _click(t, '预检组合');
      await _click(t, '应用暂存并预检');
      expect(requests.last['options']['tasks'][0]['options'][key], '15');
      expect(workspace.stepInputs, isEmpty);
      expect(workspace.projectDraft.single['options'][key], '15');
      workspace.stepInputs[workspace.projectDraft.single] = {key: '9'};
      await t.tap(find.byTooltip('操作第 1 步'));
      await t.pumpAndSettle();
      await _click(t, '复制步骤');
      await _click(t, '应用暂存并复制');
      expect(workspace.stepInputs, isEmpty);
      expect(workspace.projectDraft.map((s) => s['options'][key]), ['9', '9']);
      expect(requests, hasLength(2));
      expect(t.takeException(), isNull);
    });
    testWidgets('compose, clone, reorder, edit and preview at $width', (
      t,
    ) async {
      t.view.devicePixelRatio = 1;
      t.view.physicalSize = Size(width, 780);
      addTearDown(t.view.reset);
      Json? request;
      var workshop = false;
      await t.pumpWidget(
        MaterialApp(
          theme: consoleTheme(),
          home: Scaffold(
            body: ProjectTasks(
              workspace,
              preview: (r) async {
                request = r;
              },
              openWorkshop: () {
                workshop = true;
              },
            ),
          ),
        ),
      );
      await t.pumpAndSettle();
      await _click(t, '未发布任务');
      await _click(t, '默认模式');
      await _click(t, '自定义模式');
      await _click(t, '二级开关');
      expect(find.text('行动次数'), findsOneWidget);
      await _click(t, '选择（可多选）');
      await t.enterText(find.byType(TextField).last, '100');
      await t.pumpAndSettle();
      await _click(t, '编号 100');
      await _click(t, '应用选择');
      await _click(t, '加入组合');
      expect(workspace.projectDraft.first['options']['候选列表'], ['编号 100']);
      if (width < 730) await _click(t, '任务库');
      await _click(t, '倒计时');
      await t.enterText(find.byType(TextFormField).last, '20');
      await _click(t, '加入组合');
      expect(workspace.projectDraft.length, 2);
      await t.tap(find.byTooltip('操作第 2 步'));
      await t.pumpAndSettle();
      await _click(t, '上移');
      await t.tap(find.byTooltip('操作第 1 步'));
      await t.pumpAndSettle();
      await _click(t, '复制步骤');
      await t.tap(find.byTooltip('操作第 1 步'));
      await t.pumpAndSettle();
      await _click(t, '修改参数');
      await t.enterText(find.byType(TextFormField).last, '7');
      await _click(t, '保存更改');
      await _click(t, '预检组合');
      final steps = rows(request!['options']['tasks']);
      expect(steps.length, 3);
      expect(steps[0]['options']['__MXU_SLEEP_OPTION__'], '7');
      expect(steps[1]['options']['__MXU_SLEEP_OPTION__'], '20');
      if (width < 730) await _click(t, '任务库');
      await _click(t, '编队工坊');
      await _click(t, '进入工坊');
      expect(workshop, true);
      expect(workspace.projectDraft.length, 3);
      expect(t.takeException(), isNull);
    });
  }
}
