import 'dart:async';
import 'dart:convert';

import 'desktop_updates.dart';
import 'update_panel.dart';
import 'jobs.dart';
import 'monitor.dart';
import 'project_tasks.dart';
import 'resources.dart';
import 'run_target.dart';
import 'utilities.dart';

import 'dart:ui' show AppExitResponse, AppExitType;

import 'package:flutter/foundation.dart' show defaultTargetPlatform;
import 'package:flutter/services.dart' show MethodChannel, ServicesBinding;
import 'package:material_ui/material_ui.dart';

import 'adb.dart';
import 'configure.dart';
import 'connection.dart';
import 'landscape.dart';
import 'library.dart';
import 'session.dart';
import 'tasks.dart';
import 'task_hub.dart';
import 'widgets.dart';
import 'workshop/model.dart';
import 'workshop/tools.dart' show farmTeam;
import 'workshop/workshop.dart';

void main(List<String> args) => runApp(
  ConsoleApp(
    () => LocalSession.connect(args),
    startInWorkshop: args.contains('--workshop'),
  ),
);

class ConsoleApp extends StatelessWidget {
  const ConsoleApp(this.connect, {this.startInWorkshop = false, super.key});
  final bool startInWorkshop;
  final Future<Gateway> Function() connect;
  @override
  Widget build(BuildContext context) => ValueListenableBuilder<bool>(
    valueListenable: darkMode,
    builder: (_, _, _) => MaterialApp(
      debugShowCheckedModeBanner: false,
      title: 'MaaFgo Enhanced',
      theme: consoleTheme(),
      supportedLocales: const [Locale('zh', 'CN')],
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: Console(connect, startInWorkshop: startInWorkshop),
    ),
  );
}

enum PageId {
  tasks('任务中心', Icons.dashboard_outlined),
  workshop('编队工坊', Icons.groups_outlined),
  plans('方案库', Icons.folder_open_rounded),
  box('个人 BOX', Icons.inventory_2_outlined),
  monitor('战斗监控', Icons.monitor_heart_outlined),
  resources('资源管理', Icons.savings_outlined),
  history('运行记录', Icons.history_rounded),
  settings('系统设置', Icons.settings_outlined);

  const PageId(this.title, this.icon);
  final String title;
  final IconData icon;
}

enum TaskTab {
  battle('战斗', Icons.sports_esports_outlined),
  daily('日常养成', Icons.spa_outlined),
  sequence('任务编排', Icons.playlist_add_check),
  advanced('活动与高级', Icons.explore_outlined),
  queue('调度队列', Icons.low_priority_rounded);

  const TaskTab(this.label, this.icon);
  final String label;
  final IconData icon;
}

class Console extends StatefulWidget {
  const Console(this.connect, {this.startInWorkshop = false, super.key});
  final bool startInWorkshop;
  final Future<Gateway> Function() connect;
  @override
  State<Console> createState() => _ConsoleState();
}

class _ConsoleState extends State<Console> {
  final scaffold = GlobalKey<ScaffoldState>();
  final scroll = ScrollController();
  late final AppLifecycleListener lifetime;
  late final updates = DesktopUpdates(reserveUpdate);

  Future<UpdatePermit?> reserveUpdate() async {
    final client = api;
    if (client is! LocalSession ||
        !mounted ||
        loading ||
        polling ||
        action ||
        editor ||
        unsaved ||
        error != null ||
        devices.isEmpty ||
        effectiveBusy ||
        ModalRoute.of(context)?.isCurrent != true) {
      return null;
    }
    setState(() => action = true);
    void release() {
      client.releaseUpdate();
      if (mounted) setState(() => action = false);
    }

    var reserved = false;
    try {
      final workers = await client.reserveUpdate();
      if (workers == null) return null;
      final profiles = await idleProfiles(client, [
        for (final d in devices) d.device,
      ], w.multi);
      if (profiles == null ||
          !mounted ||
          unsaved ||
          ModalRoute.of(context)?.isCurrent != true) {
        return null;
      }
      reserved = true;
      return UpdatePermit(profiles, workers, release, () async {
        timer?.cancel();
        await client.close();
        await ServicesBinding.instance.exitApplication(AppExitType.required);
      });
    } finally {
      if (!reserved) release();
    }
  }

  Widget updatePanel() => ListenableBuilder(
    listenable: updates,
    builder: (context, _) => UpdatePanel(
      phase: updates.phase,
      version: updates.version,
      channel: updates.channel,
      automatic: updates.automatic,
      message: updates.phase == UpdatePhase.waiting && unsaved
          ? '请先保存工坊中的修改，保存后会继续等待空闲。'
          : updates.message,
      newVersion: updates.target,
      notes: updates.release?['notes'],
      progress: updates.progress,
      size: updates.release?['size'],
      onCheck: updates.check,
      onInstall: updates.install,
      onCancel: updates.cancel,
      onAutomatic: (enabled) => updates.configure(enabled: enabled),
      onChannel: (source) => updates.configure(source: source),
    ),
  );
  final devices = <Workspace>[];
  final _lastStatus = <Workspace, DateTime>{};
  LiveRun get liveRun => LiveRun(
    w,
    refreshedAt: _lastStatus[w],
    offline: error != null,
  );
  Gateway? api;
  Timer? timer;
  int index = 0;
  int revision = 0, workshopRevision = 0;
  final books = <Workspace, WorkshopModel>{};
  WorkshopModel get book => books.putIfAbsent(w, () => WorkshopModel(w));
  bool get unsaved => books.values.any((model) => model.atRisk);
  bool showEquips = false;
  Workspace get w => devices[index];
  PageId page = PageId.tasks;
  final _tabs = <Workspace, TaskTab>{};
  TaskTab get taskTab => _tabs[w] ?? TaskTab.battle;
  set taskTab(TaskTab tab) => _tabs[w] = tab;
  bool loading = true, action = false, polling = false, editor = false;
  String? error;
  bool get effectiveBusy =>
      devices.any((d) => running(d.device) || pending(d.device));

  AdbLink? linkFor(Workspace d) {
    final client = d.api;
    return client is AdbConnections
        ? (client as AdbConnections).linkFor(d.device)
        : null;
  }

  bool idle(Workspace d) =>
      !running(d.device) &&
      !pending(d.device) &&
      d.device['externalBusy'] != true &&
      d.device['lockUnavailable'] != true;

  void checkConnections() {
    if (!mounted || error != null || editor) return;
    // Poll against the current worker state. Each transport has its own
    // debounce and backoff, independent of task status or editor drafts.
    final now = DateTime.now();
    for (final d in devices) {
      final link = linkFor(d);
      if (link != null && idle(d) && link.due(now)) {
        unawaited(reconnect(d, link));
      }
    }
  }

  Future<void> reconnect(
    Workspace d,
    AdbLink link, {
    bool manual = false,
  }) async {
    if (!idle(d) || link.busy) return;
    final check = link.reconnect();
    if (manual && mounted) setState(() {});
    await check;
    if (!mounted || api != d.api || !devices.contains(d)) return;
    setState(() {});
    if (manual && d == w) toast(context, link.detail);
  }

  static const _editing = MethodChannel('maafgo/edit');

  @override
  void initState() {
    super.initState();
    if (defaultTargetPlatform == TargetPlatform.macOS) {
      _editing.setMethodCallHandler((call) async {
        if (call.method == 'checkForUpdates') {
          if (devices.isNotEmpty && !action && !editor) {
            navigate(PageId.settings);
            await updates.check();
          }
          return;
        }
        final context = primaryFocus?.context;
        if (context == null) return;
        const cause = SelectionChangedCause.keyboard;
        final intent = switch (call.method) {
          'cut:' => const CopySelectionTextIntent.cut(cause),
          'copy:' => CopySelectionTextIntent.copy,
          'paste:' => const PasteTextIntent(cause),
          'selectAll:' => const SelectAllTextIntent(cause),
          _ => null,
        };
        if (intent != null) Actions.maybeInvoke(context, intent);
      });
    }
    if (widget.startInWorkshop) page = PageId.workshop;
    lifetime = AppLifecycleListener(onExitRequested: onExit);
    updates.addListener(() {
      if (mounted &&
          updates.phase == UpdatePhase.available &&
          updates.message.isEmpty &&
          page != PageId.settings) {
        toast(context, '发现新版本 ${updates.target}，可在「系统设置」中查看更新。');
      }
    });
    connect();
  }

  Future<AppExitResponse> onExit() async {
    if (action || editor) return AppExitResponse.cancel;
    if (unsaved &&
        !await confirm(
          '工坊中有未保存的修改',
          '退出会丢失尚未保存的编队或回合。可先取消并保存为草稿。',
          '放弃修改并退出',
        )) {
      return AppExitResponse.cancel;
    }
    if (effectiveBusy) {
      final ok = await confirm(
        '仍有任务在运行',
        '关闭控制台会取消本会话的排队任务，并可能中止正在执行的任务。',
        '退出控制台',
      );
      if (!ok) return AppExitResponse.cancel;
    }
    timer?.cancel();
    await api?.close();
    api = null;
    return AppExitResponse.exit;
  }

  @override
  void dispose() {
    if (defaultTargetPlatform == TargetPlatform.macOS) {
      _editing.setMethodCallHandler(null);
    }
    timer?.cancel();
    updates.dispose();
    lifetime.dispose();
    scroll.dispose();
    api?.close();
    super.dispose();
  }

  Future<void> connect({String? preferredAlias}) async {
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final client = await widget.connect();
      if (!mounted) {
        await client.close();
        return;
      }
      api = client;
      final cap = await client.call('capabilities', {});
      if (!mounted) return;
      if (cap['instances'] != null) {
        for (final d in rows(cap['instances'])) {
          devices.add(Workspace(client, true, d));
        }
      } else {
        devices.add(
          Workspace(client, false, {
            'instance': '本地工程',
            'projectRoot': cap['projectRoot'],
            'layer': cap['layer'],
            ...cap['native'] as Json,
          }),
        );
      }
      if (devices.isEmpty) throw const FormatException('没有可用的实例');
      if (preferredAlias != null) {
        index = devices.indexWhere((d) => d.alias == preferredAlias);
      }
      if (index < 0 || index >= devices.length) index = 0;
      await w.load();
      await loadAppearance();
      if (!mounted) return;
      if (effectiveBusy) await poll();
      if (!mounted) return;
      if (client is LocalSession) {
        updates.start(client.programRoot, client.dataRoot);
      }
      timer = Timer.periodic(const Duration(seconds: 4), (_) => poll());
      checkConnections();
    } catch (e) {
      error = message(e);
      await api?.close();
      api = null;
      devices.clear();
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> loadAppearance() async {
    if (w.api is! LocalSession) return;
    try {
      final m = book;
      await m.loadPreferences();
      if (mounted && m == book) darkMode.value = m.preferences['dark'] ?? false;
    } catch (_) {
      /* A preference failure cannot block task access. */
    }
  }

  Future<void> poll() async {
    if (api == null || devices.isEmpty) return;
    if (polling || action) {
      if (mounted && running(w.device) && liveRun.stale) setState(() {});
      return;
    }
    polling = true;
    try {
      final list = w.multi
          ? rows((await api!.call('instances', {}))['instances'])
          : [await w.call('status')];
      for (final d in devices) {
        final before =
            running(d.device) ||
            pending(d.device) ||
            d.device['externalBusy'] == true;
        final latest = d.multi
            ? list.firstWhere((e) => e['instance'] == d.alias)
            : list.single;
        final scope = d.draftScope;
        d.device = d.multi
            ? latest
            : {
                ...d.device,
                'externalBusy': false,
                'lockUnavailable': false,
                'cleanupPending': false,
                'farmRunning': false,
                ...latest,
              };
        if (scope != d.draftScope) d.resetInputs();
        if (running(d.device)) {
          if (d.device['runId'] != d.progress['runId'] ||
              scope != d.draftScope) {
            d.progress = {};
            _lastStatus.remove(d);
          }
          final status = d.multi ? await d.call('status') : latest;
          if (status['runId'] != d.device['runId'] ||
              status['instance'] != null && status['instance'] != d.alias) {
            d.progress = {};
            _lastStatus.remove(d);
          } else {
            d.progress = status;
            _lastStatus[d] = DateTime.now();
          }
        } else {
          d.progress = {};
          _lastStatus.remove(d);
          if (before && d.device['externalBusy'] != true) {
            await d.load();
            revision++;
          }
        }
      }
      error = null;
      if (!action) checkConnections();
    } catch (e) {
      error = message(e);
    } finally {
      polling = false;
      if (mounted) setState(() {});
    }
  }

  Future<void> select(int i, {bool refresh = false}) async {
    if (loading || action || editor) return;
    if (scroll.hasClients) scroll.jumpTo(0);
    setState(() {
      if (i != index || refresh) w.clearExchange();
      index = i;
      loading = true;
      if (refresh) {
        revision++;
        workshopRevision++;
        book.catalog = null;
        book.details = null;
        final client = w.api;
        if (client is LocalSession) client.invalidateSchemas();
        w.directory = {};
        w.runtime = {};
      }
    });
    try {
      await poll();
      if (mounted) {
        await w.load();
        await loadAppearance();
      }
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<bool> confirm(String title, String text, String button) async =>
      await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          scrollable: true,
          title: Text(title),
          content: Text(text),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('取消'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: Text(button),
            ),
          ],
        ),
      ) ??
      false;

  Future<void> perform(Future<void> Function(Workspace) operation) async {
    if (action || loading) return;
    setState(() => action = true);
    try {
      await operation(w);
    } catch (e) {
      if (mounted) toast(context, message(e));
    } finally {
      if (mounted) {
        setState(() => action = false);
        await poll();
      }
    }
  }

  Future<void> preview() =>
      perform((target) => preflight(target, target.quickRequest()));
  Future<void> previewRequest(Json request) =>
      perform((target) => preflight(target, request));
  Future<void> preflight(Workspace target, Json raw) async {
    final request = copyJson(raw);
    if (target.fusion.isNotEmpty) request['fusion'] = Map.of(target.fusion);
    final options = request['options'] ??= <String, dynamic>{};
    options.remove('confirmRisks');
    if (request['kind'] == 'project' &&
        rows(options['tasks']).any(
          (e) =>
              e['name'] == '打开编队与战斗编辑器' && e['options']?['编队编辑器操作'] != 'stop',
        )) {
      throw const FormatException('请直接从左侧进入编队工坊。');
    }
    final plan = await target.call('preview_job', request);
    if (request['hash'] != null &&
        plan['hash'] != null &&
        request['hash'] != plan['hash']) {
      throw const FormatException('方案版本发生变化，请刷新后重新预检');
    }
    if (plan['kind'] != null && plan['kind'] != request['kind']) {
      throw const FormatException('预检返回的任务类型不符，请重新预检');
    }
    await decide(target, request, plan);
  }

  Future<void> decide(Workspace target, Json request, Json plan) async {
    if (!mounted || target != w) return;
    if (target.multi && plan['instance'] != target.alias) {
      throw const FormatException('实例已变化，请重新预检');
    }
    final decision = await confirmPreview(context, target, plan, request);
    if (decision == null || !mounted || w != target) return;
    if (decision == Decision.review) {
      if (request['kind'] != 'project' ||
          request['options']['confirmRisks'] != null) {
        return;
      }
      final reviewed = copyJson(request);
      reviewed['options']['confirmRisks'] = confirmationCodes(plan);
      final next = await target.call('preview_job', reviewed);
      if (jsonEncode(plan['validation']?['steps']) !=
              jsonEncode(next['validation']?['steps']) ||
          jsonEncode(plan['risks']) != jsonEncode(next['risks']) ||
          jsonEncode(confirmationCodes(plan)) !=
              jsonEncode(confirmationCodes(next))) {
        throw const FormatException('步骤、文件或风险发生变化，请重新核对任务。');
      }
      return decide(target, reviewed, next);
    }
    if (request['kind'] == 'battle' && request['recovery'] == null) {
      target.clearLimits();
    }
    try {
      final result = await target.submit(plan, decision == Decision.queue);
      final kind = request['kind'] as String;
      if (request['recovery'] == null) {
        if (kind == 'project' &&
            (taskTab == TaskTab.battle || taskTab == TaskTab.daily)) {
          for (final step in rows(request['options']?['tasks'])) {
            final name = step['name'] as String;
            final inputs = target.taskInputs.remove(name);
            if (step['options']?['原生自动战斗次数'] == RunTarget.batchSize) {
              target.rememberBatch(
                name,
                RunTarget('${inputs?['原生自动战斗次数']}'),
                result,
              );
            }
          }
        } else if (request['options']?['stormPodExchange'] == null) {
          if (kind == 'battle' &&
              taskTab == TaskTab.battle &&
              target.battleKey == (request['name'], request['hash'])) {
            target.rememberBatch(target.battleKey, target.draft.target, result);
          }
          clearJobDrafts(
            target,
            kind,
            project: request['name'] == null ? null : request,
          );
        }
        if (kind == 'battle') clearResourceDraft(target, request);
      }
      if (mounted) {
        toast(context, '${target.name}  ·  ${labelOf(result['status'])}');
        setState(() {
          taskTab = TaskTab.battle;
          page = PageId.tasks;
        });
      }
    } catch (e) {
      if (mounted) toast(context, '${message(e)} 请先核对设备与记录，切勿重复下发。');
    }
    await target.loadHistory();
  }

  Future<void> recover(Json request, Json plan) =>
      perform((target) => decide(target, request, plan));

  Future<void> control(
    Workspace owner,
    String op,
    Object? id,
  ) => perform((target) async {
    final cancel = op == 'cancel_queued';
    final currentId = cancel
        ? (target.device['ticket']?['ticketId'])
        : target.device['runId'];
    if (owner != target ||
        id == null ||
        currentId != id ||
        !cancel && (liveRun.unavailable || liveRun.ending)) {
      throw const FormatException('任务已变化，请刷新');
    }
    if (cancel || op == 'stop') {
      if (!await confirm(
        cancel ? '取消排队' : '停止任务',
        '将结束 ${target.name} 的本次任务，已经消耗的资源无法恢复。',
        '确定',
      )) {
        return;
      }
    }
    await target.call(op, {if (cancel) 'ticketId': id else 'runId': id});
  });

  Future<void> settings() async {
    if (editor) return;
    if (unsaved) {
      toast(context, '连接变更会重置工坊，请先保存各实例的编队或草稿。');
      return;
    }
    if (action || loading || effectiveBusy) return;
    if (polling) {
      toast(context, '正在同步实例，请稍后重试');
      return;
    }
    setState(() => action = true);
    try {
      final previousAlias = w.alias;
      if (await editConnection(context, w) && mounted) {
        timer?.cancel();
        await api?.close();
        if (!mounted) return;
        api = null;
        devices.clear();
        books.clear();
        _tabs.clear();
        page = PageId.tasks;
        await connect(preferredAlias: previousAlias);
      }
    } catch (e) {
      if (mounted) toast(context, message(e));
    } finally {
      if (mounted) setState(() => action = false);
    }
  }

  Future<void> workshop([Json? item]) async {
    if (loading || action || editor) return;
    if (item != null && book.source != item['name']) {
      if (book.atRisk &&
          !await confirm('工坊有未保存的修改', '继续打开此方案将替换当前编辑内容。可取消后先保存草稿。', '继续打开')) {
        return;
      }
      if (!mounted) return;
      setState(() => action = true);
      try {
        final target = book;
        await target.loadCatalog();
        await target.open(item['name']);
      } catch (e) {
        if (mounted) toast(context, message(e));
        return;
      } finally {
        if (mounted) setState(() => action = false);
      }
    }
    if (mounted) navigate(PageId.workshop);
  }

  Future<void> planQuest(Json match) async {
    if (loading || action || editor) return;
    final selected = w, target = book;
    setState(() => action = true);
    Json? request;
    try {
      await target.loadCatalog();
      await target.loadPreferences();
      if (!mounted || selected != w) return;
      request = await farmTeam(context, target, step: match);
    } catch (e) {
      if (mounted) toast(context, message(e));
    } finally {
      if (mounted) setState(() => action = false);
    }
    if (!mounted || selected != w || request == null) return;
    if (request['name'] != null) {
      await workshop(request);
    } else {
      openPrepared(request);
    }
  }

  void usePlan() {
    final draft = w.draft;
    w.clearLimits();
    w.battleEntry = Task.battle;
    draft.task = Task.battle;
    draft.project = book.source;
    draft.useCurrent = members(book.document).every((m) => m == null);
    draft.automatic = book.document.containsKey('_maaFarm');
    final farm = book.document['_maaFarm'];
    if (farm is Json && farm['grandStage'] != null) {
      final count = farm['count'];
      if (count is int && count >= 1 && count <= 999) draft.count = count;
    }
    navigate(PageId.tasks, tab: TaskTab.battle);
  }

  void navigate(PageId target, {TaskTab? tab}) {
    if (editor || action) return;
    if (scroll.hasClients) scroll.jumpTo(0);
    setState(() {
      if (target != PageId.tasks || tab != null && tab != TaskTab.battle) {
        w.clearExchange();
      }
      if (tab != null) taskTab = tab;
      page = target;
    });
  }

  Widget navigation(bool drawer) {
    void close() {
      if (drawer) scaffold.currentState?.closeDrawer();
    }

    final link = linkFor(w);
    final canConfigure = !loading && !action && !editor && !effectiveBusy;
    final canReconnect =
        !loading && !action && !editor && idle(w) && error == null;
    return Container(
      width: 206,
      decoration: BoxDecoration(
        color: surface,
        border: Border(right: BorderSide(color: edge)),
      ),
      child: SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(14, 26, 14, 18),
          child: Column(
            children: [
              Padding(
                padding: EdgeInsets.only(left: 10),
                child: Row(
                  children: [
                    _Logo(),
                    SizedBox(width: 11),
                    Flexible(
                      child: FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              'MaaFgo',
                              style: TextStyle(
                                fontSize: 21,
                                fontWeight: FontWeight.w800,
                                letterSpacing: -.6,
                                height: 1.1,
                              ),
                            ),
                            Text(
                              'ENHANCED',
                              style: TextStyle(
                                fontSize: 10.5,
                                fontWeight: FontWeight.w700,
                                color: sea,
                                letterSpacing: 2,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 30),
              Expanded(
                child: ListView(
                  padding: EdgeInsets.zero,
                  children: [
                    for (final p in PageId.values.where(
                      (p) => p != PageId.settings,
                    ))
                      Padding(
                        padding: const EdgeInsets.only(bottom: 6),
                        child: Tile(
                          selected: page == p,
                          padding: 11,
                          tap: () {
                            close();
                            navigate(p);
                          },
                          child: Row(
                            children: [
                              Icon(
                                p.icon,
                                color: page == p ? sea : muted,
                                size: 21,
                              ),
                              const SizedBox(width: 14),
                              Text(
                                p.title,
                                style: strong.copyWith(
                                  color: page == p ? sea : muted,
                                  fontSize: 15,
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                    const Divider(height: 36),
                    Padding(
                      padding: EdgeInsets.only(left: 14, bottom: 12),
                      child: Text('实例切换', style: caption),
                    ),
                    for (final (i, d) in devices.indexed)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 6),
                        child: Tile(
                          color: index == i ? sky : null,
                          selected: index == i,
                          tap: loading || action
                              ? null
                              : () {
                                  close();
                                  select(i);
                                },
                          child: Row(
                            children: [
                              Icon(
                                Icons.devices_rounded,
                                size: 19,
                                color: index == i ? sea : muted,
                              ),
                              space,
                              Expanded(
                                child: Text(
                                  d.name,
                                  overflow: TextOverflow.ellipsis,
                                  style: strong.copyWith(
                                    color: index == i ? sea : muted,
                                  ),
                                ),
                              ),
                              if (running(d.device) || pending(d.device))
                                Icon(
                                  Icons.bolt_rounded,
                                  size: 16,
                                  color: amber,
                                ),
                              if (i == index)
                                Icon(Icons.check_rounded, size: 18, color: sea),
                            ],
                          ),
                        ),
                      ),
                  ],
                ),
              ),
              if (link != null ||
                  (api is LocalSession &&
                      w.device['window'] == null &&
                      w.device['pairingConfigured'] != true))
                Padding(
                  padding: const EdgeInsets.only(bottom: 6),
                  child: Row(
                    children: [
                      Expanded(
                        child: Tooltip(
                          message: link == null
                              ? '查找模拟器并配置 ADB'
                              : '${link.detail}\n点击查看连接设置或查找模拟器',
                          child: Tile(
                            border: true,
                            padding: 9,
                            tap: canConfigure
                                ? () {
                                    close();
                                    settings();
                                  }
                                : null,
                            child: Row(
                              children: [
                                Icon(
                                  Icons.usb_rounded,
                                  size: 18,
                                  color:
                                      link == null || link.state == 'unchecked'
                                      ? muted
                                      : link.online
                                      ? good
                                      : amber,
                                ),
                                space,
                                Expanded(
                                  child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Text(
                                        link?.label ?? 'ADB 连接设置',
                                        style: strong,
                                        overflow: TextOverflow.ellipsis,
                                        maxLines: 1,
                                      ),
                                      if (link != null)
                                        Text(
                                          link.avd ?? link.serial,
                                          style: caption,
                                          overflow: TextOverflow.ellipsis,
                                          maxLines: 1,
                                        ),
                                    ],
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      ),
                      if (link != null)
                        IconButton(
                          tooltip: '重连当前 ADB 设备',
                          icon: const Icon(Icons.sync_rounded, size: 20),
                          onPressed: !canReconnect || link.busy
                              ? null
                              : () => reconnect(w, link, manual: true),
                        ),
                    ],
                  ),
                ),
              Tile(
                tap: () {
                  close();
                  navigate(PageId.settings);
                },
                selected: page == PageId.settings,
                child: Row(
                  children: [
                    const Icon(Icons.settings_outlined),
                    space,
                    Text('系统设置', style: strong),
                    ListenableBuilder(
                      listenable: updates,
                      builder: (context, _) => updates.target == null
                          ? const SizedBox.shrink()
                          : Padding(
                              padding: const EdgeInsets.only(left: 8),
                              child: Tooltip(
                                message: '新版本 ${updates.target}',
                                child: Icon(
                                  Icons.system_update_alt,
                                  size: 18,
                                  color: sea,
                                ),
                              ),
                            ),
                    ),
                  ],
                ),
              ),
              const Divider(height: 20),
              Padding(
                padding: const EdgeInsets.only(left: 12),
                child: Row(
                  children: [
                    Icon(
                      Icons.circle,
                      size: 8,
                      color: error == null ? good : bad,
                    ),
                    space,
                    Text(error == null ? '本地服务已连接' : '本地服务异常', style: caption),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget banner() => ClipRRect(
    borderRadius: radius,
    child: CustomPaint(
      painter: const Skyline(),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 14),
        constraints: const BoxConstraints(minHeight: 112),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Row(
              children: [
                Flexible(
                  child: Text(
                    w.name,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      color: Color(0xff192d42),
                      fontSize: 26,
                      fontWeight: FontWeight.w700,
                      letterSpacing: -.5,
                    ),
                  ),
                ),
                space,
                Pill(
                  running(w.device)
                      ? liveRun.label
                      : error == null
                      ? stateOf(w.device)
                      : '状态未知',
                  dot: true,
                  color: error == null && stateOf(w.device) == '空闲'
                      ? good
                      : amber,
                ),
              ],
            ),
            const SizedBox(height: 4),
            Text(
              '${region(w.device)}    ·    ${w.device['device'] ?? (w.device['window'] == null ? '未绑定设备 · 仅预览' : '窗口 ${w.device['window']}')}',
              style: caption.copyWith(color: const Color(0xff446578)),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
            const SizedBox(height: 10),
            Wrap(
              spacing: 18,
              runSpacing: 4,
              children: [
                for (final (icon, name, count) in [
                  (
                    Icons.folder_open_rounded,
                    '方案',
                    w.loaded ? w.projects.length : null,
                  ),
                  (
                    Icons.person_outline_rounded,
                    '从者',
                    w.inventory['servants']?['count'],
                  ),
                  (Icons.photo_outlined, '礼装', w.inventory['equips']?['count']),
                ])
                  Tile(
                    padding: 0,
                    tap: () {
                      showEquips = name == '礼装';
                      navigate(name == '方案' ? PageId.plans : PageId.box);
                    },
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(icon, size: 17, color: const Color(0xff007f83)),
                        const SizedBox(width: 5),
                        Text(
                          '$name ',
                          style: caption.copyWith(
                            color: const Color(0xff192d42),
                          ),
                        ),
                        Text(
                          '${count ?? '—'}',
                          style: strong.copyWith(
                            color: const Color(0xff192d42),
                          ),
                        ),
                      ],
                    ),
                  ),
              ],
            ),
          ],
        ),
      ),
    ),
  );

  Widget live() {
    final owner = w, run = liveRun;
    final data = run.data;
    final queue = pending(w.device);
    final id = queue ? (w.device['ticket']?['ticketId']) : w.device['runId'];
    final locked =
        action ||
        loading ||
        id == null ||
        (queue ? error != null : run.unavailable || run.ending);
    final completed = data['progress']?['completed'];
    final total = data['requested'];
    final storm = StormProgress.applies(data);
    final state = run.label;
    return Panel(
      Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            queue
                ? '等待调度  ·  ${runKind(w.device['ticket'])}'
                : data.isEmpty
                ? '当前任务'
                : titleOf(data),
            style: heading,
          ),
          if (!queue) ...[
            gap,
            LinearProgressIndicator(
              value: completed is num && total is num && total > 0
                  ? (completed / total).clamp(0, 1)
                  : null,
              color: sea,
            ),
            const SizedBox(height: 8),
            if (storm) ...[
              Text(state, style: caption),
              StormProgress(data),
            ] else
              Text(
                '$state    ${completed ?? '—'} / ${total ?? '—'}    ${data['progress']?['stepName'] ?? ''}',
                style: caption,
              ),
            if (run.stale)
              Text(run.refreshNote, style: caption.copyWith(color: amber)),
          ],
          gap,
          Wrap(
            spacing: 12,
            runSpacing: 8,
            children: [
              if (!queue && run.canPause)
                OutlinedButton(
                  onPressed: locked || run.resuming
                      ? null
                      : () => control(
                          owner,
                          run.requested ? 'resume' : 'pause',
                          id,
                        ),
                  child: Text(run.button),
                ),
              FilledButton(
                onPressed: locked
                    ? null
                    : () => control(owner, queue ? 'cancel_queued' : 'stop', id),
                style: FilledButton.styleFrom(backgroundColor: bad),
                child: Text(queue ? '取消排队' : '停止任务'),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget recent() => Panel(
    Column(
      children: [
        Row(
          children: [
            Expanded(child: Text('最近运行', style: heading)),
            TextButton(
              onPressed: () => navigate(PageId.history),
              child: const Text('查看全部'),
            ),
          ],
        ),
        const SizedBox(height: 6),
        if (w.history.isEmpty)
          const Blank('还没有运行记录', icon: Icons.history_rounded),
        for (final (i, item) in w.history.take(5).indexed) ...[
          if (i > 0) const Divider(height: 14),
          Builder(
            key: ValueKey((w, w.draftScope, item['runId'], i)),
            builder: (ctx) => RunTile(
              item,
              onOpen: () => showRun(ctx, w, item, recover),
            ),
          ),
        ],
      ],
    ),
  );

  Widget dashboard() => SingleChildScrollView(
    controller: scroll,
    child: Column(
      children: [
        banner(),
        const SizedBox(height: 20),
        if (w.warning != null) ...[
          Text(w.warning!, style: TextStyle(color: amber)),
          gap,
        ],
        if (w.device['busyReason'] != null) ...[
          Row(
            children: [
              Icon(Icons.info_outline_rounded, size: 18, color: amber),
              space,
              Expanded(
                child: Text(
                  w.device['busyReason'],
                  style: caption.copyWith(color: amber),
                ),
              ),
            ],
          ),
          gap,
        ],
        if (running(w.device) || pending(w.device))
          live()
        else
          TaskHub(
            w,
            key: ValueKey((w, w.lastRequestId, taskTab, w.device['layer'])),
            daily: taskTab == TaskTab.daily,
            disabled: loading || action || error != null,
            preview: preview,
            previewProject: previewRequest,
            planQuest: planQuest,
            resources: () => navigate(PageId.resources),
          ),
        gap,
        recent(),
        gap,
      ],
    ),
  );

  Widget taskCenter() {
    final current = taskTab == TaskTab.queue && !w.multi
        ? TaskTab.battle
        : taskTab;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: Row(
            children: [
              for (final tab in TaskTab.values)
                if (tab != TaskTab.queue || w.multi)
                  Padding(
                    padding: const EdgeInsets.only(right: 6),
                    child: Tile(
                      tap: action
                          ? null
                          : () {
                              if (tab == current) return;
                              if (scroll.hasClients) scroll.jumpTo(0);
                              if (current == TaskTab.battle) {
                                w.clearLimits();
                                w.clearExchange();
                              }
                              setState(() => taskTab = tab);
                            },
                      padding: 10,
                      selected: current == tab,
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          if (MediaQuery.sizeOf(context).width > 670) ...[
                            Icon(
                              tab.icon,
                              size: 17,
                              color: current == tab ? sea : muted,
                            ),
                            const SizedBox(width: 6),
                          ],
                          Text(
                            tab.label,
                            style: strong.copyWith(
                              color: current == tab ? sea : muted,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
            ],
          ),
        ),
        const SizedBox(height: 14),
        Expanded(
          child: switch (current) {
            TaskTab.sequence => ProjectTasks(
              w,
              preview: previewRequest,
              openWorkshop: () => workshop(),
              key: ValueKey(revision),
            ),
            TaskTab.advanced => NativeJobs(
              w,
              previewRequest,
              () => setState(() => taskTab = TaskTab.sequence),
            ),
            TaskTab.queue => QueuePanel(w, poll),
            TaskTab.battle || TaskTab.daily => dashboard(),
          },
        ),
      ],
    );
  }

  Future<void> importCompiled(Json doc) async {
    if (book.atRisk &&
        !await confirm('替换当前工坊内容？', '当前编辑尚未存为草稿，请核对后继续。', '确认替换')) {
      return;
    }
    if (!mounted) return;
    await book.loadCatalog();
    if (mounted) {
      book.reset(doc, imported: true);
      navigate(PageId.workshop);
    }
  }

  void openPrepared(Json request) {
    final kind = request['kind'] as String;
    clearJobDrafts(w, kind, project: request['name'] == null ? null : request);
    w.forms['job-$kind'] = copyJson(request['options']);
    navigate(PageId.tasks, tab: TaskTab.advanced);
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (!mounted || page != PageId.tasks || taskTab != TaskTab.advanced) {
        return;
      }
      final selected = w;
      final req = await configureJob(context, selected, kind);
      if (req != null && mounted && w == selected) {
        await previewRequest(req);
      }
    });
  }

  void openSuggestedFarm(FarmSuggestion suggestion) {
    if (!mounted || action || editor || !w.applyFarmSuggestion(suggestion)) {
      return;
    }
    navigate(PageId.tasks, tab: TaskTab.battle);
    toast(context, '已带入刷本建议，请核对关卡、场数和自然 AP 上限。');
  }

  void chooseLibraryPlan(Json item, Task target) {
    if (w.limitsFor(item) == null) w.clearLimits();
    w.draft
      ..task = target
      ..chooseProject(item['name']);
    w.battleEntry = target;
    navigate(PageId.tasks, tab: TaskTab.battle);
  }

  Widget body() => switch (page) {
    PageId.tasks => taskCenter(),
    PageId.workshop => Workshop(
      book,
      key: ValueKey(workshopRevision),
      onUse: usePlan,
      onPrepared: openPrepared,
      onFarm: openSuggestedFarm,
      lock: (b) {
        if (mounted) setState(() => editor = b);
      },
    ),
    PageId.plans => Library(
      w,
      (item) => chooseLibraryPlan(item, Task.battle),
      formation: (item) => chooseLibraryPlan(item, Task.formation),
      edit: (item) => workshop(item),
    ),
    PageId.box => BoxBrowser(
      w,
      () {
        w.clearLimits();
        w.draft.task = Task.scan;
        w.battleEntry = Task.scan;
        navigate(PageId.tasks, tab: TaskTab.battle);
      },
      initialEquip: showEquips,
      onFarm: openSuggestedFarm,
      book: book,
      key: ValueKey(revision),
    ),
    PageId.monitor => MonitorPage(w, confirm: recover, run: liveRun),
    PageId.history => HistoryPage(w, confirm: recover),
    PageId.resources => Resources(
      w,
      () => navigate(PageId.tasks, tab: TaskTab.battle),
    ),
    PageId.settings => Utilities(
      navigate: (label) {
        if (label == '调度队列') {
          navigate(PageId.tasks, tab: TaskTab.queue);
        } else {
          navigate(
            PageId.values.where((p) => p.title == label).firstOrNull ??
                PageId.tasks,
          );
        }
      },
      w,
      book,
      updatePanel: api is LocalSession ? updatePanel() : null,
      connections: effectiveBusy || loading || action ? null : settings,
      importPlan: importCompiled,
    ),
  };

  @override
  Widget build(BuildContext context) {
    if (devices.isEmpty) {
      return Scaffold(
        body: Center(
          child: loading
              ? const CircularProgressIndicator()
              : SingleChildScrollView(
                  padding: const EdgeInsets.all(20),
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 450),
                    child: Panel(
                      Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          const _Logo(),
                          gap,
                          Text('本地服务未连接', style: heading),
                          gap,
                          Text(error ?? '请检查 Python 环境与实例配置'),
                          gap,
                          FilledButton(
                            onPressed: connect,
                            child: const Text('重新连接'),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
        ),
      );
    }
    final width = MediaQuery.sizeOf(context).width,
        narrow = width < 970,
        compact = width < 600;
    return Scaffold(
      key: scaffold,
      drawer: narrow ? Drawer(width: 224, child: navigation(true)) : null,
      body: SafeArea(
        child: Row(
          children: [
            if (!narrow) navigation(false),
            Expanded(
              child: Center(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 1340),
                  child: Padding(
                    padding: EdgeInsets.symmetric(
                      horizontal: compact ? 12 : 28,
                    ),
                    child: Column(
                      children: [
                        SizedBox(
                          height: compact ? 66 : 80,
                          child: Row(
                            children: [
                              if (narrow)
                                IconButton(
                                  tooltip: '打开菜单',
                                  onPressed: () =>
                                      scaffold.currentState?.openDrawer(),
                                  icon: const Icon(Icons.menu_rounded),
                                ),
                              Expanded(
                                child: Text(
                                  page.title,
                                  style: heading.copyWith(
                                    fontSize: compact ? 20 : 24,
                                  ),
                                ),
                              ),
                              if (page != PageId.tasks) ...[
                                ConstrainedBox(
                                  constraints: BoxConstraints(
                                    maxWidth: compact ? 68 : 190,
                                  ),
                                  child: Text(
                                    w.name,
                                    style: compact ? caption : strong,
                                    overflow: TextOverflow.ellipsis,
                                  ),
                                ),
                                space,
                              ],
                              IconButton(
                                tooltip: '刷新当前实例',
                                onPressed: action || loading || editor
                                    ? null
                                    : () => select(index, refresh: true),
                                icon: const Icon(Icons.refresh_rounded),
                              ),
                              if (page != PageId.workshop) ...[
                                if (!compact) space,
                                if (compact)
                                  IconButton(
                                    tooltip: '编队工坊',
                                    onPressed: () => workshop(
                                      page == PageId.tasks ? w.selected : null,
                                    ),
                                    icon: const Icon(Icons.groups_outlined),
                                  )
                                else
                                  Tile(
                                    padding: 10,
                                    border: true,
                                    color: surface,
                                    tap: () => workshop(
                                      page == PageId.tasks ? w.selected : null,
                                    ),
                                    child: Row(
                                      children: [
                                        Icon(
                                          Icons.groups_outlined,
                                          size: 18,
                                          color: sea,
                                        ),
                                        space,
                                        Text(
                                          page == PageId.tasks &&
                                                  w.selected != null
                                              ? '编辑当前方案'
                                              : '编队工坊',
                                          style: strong,
                                        ),
                                      ],
                                    ),
                                  ),
                              ],
                            ],
                          ),
                        ),
                        if (loading ||
                            action && ModalRoute.of(context)?.isCurrent == true)
                          LinearProgressIndicator(minHeight: 2, color: sea),
                        if (error != null)
                          Text(error!, style: TextStyle(color: bad)),
                        Expanded(
                          child: Padding(
                            padding: const EdgeInsets.only(bottom: 12),
                            child: !w.loaded
                                ? const Center(
                                    child: CircularProgressIndicator(),
                                  )
                                : KeyedSubtree(
                                    key: ValueKey((w, w.draftScope)),
                                    child: AbsorbPointer(
                                      absorbing: action,
                                      child: body(),
                                    ),
                                  ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _Logo extends StatelessWidget {
  const _Logo();
  @override
  Widget build(BuildContext context) => Container(
    width: 40,
    height: 40,
    decoration: const BoxDecoration(
      borderRadius: BorderRadius.all(Radius.circular(12)),
      gradient: LinearGradient(
        begin: Alignment.topLeft,
        end: Alignment.bottomRight,
        colors: [Color(0xff1ebfb3), Color(0xff007781)],
      ),
    ),
    child: const Icon(Icons.explore_outlined, color: Colors.white, size: 29),
  );
}
