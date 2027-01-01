import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/collection.dart';
import 'package:maafgo_enhanced/library.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:maafgo_enhanced/widgets.dart';
import 'package:maafgo_enhanced/workshop/box.dart';
import 'package:maafgo_enhanced/workshop/model.dart';

class _Box implements Gateway, WorkshopGateway {
  _Box([this.delay = Duration.zero]);
  final Duration delay;
  final routes = <String>[];
  int reads = 0, level = 70;

  @override
  Future<Json> catalog(Json device) async => {
    'defaults': {
      'newBattle': {'team': <String, dynamic>{}, 'actions': []},
      'servant': {'supportType': 'none'},
    },
    'servants': [
      for (int i = 1; i <= 45; i++)
        {
          'id': i,
          'aliases': [i + 1000],
          'name': i == 45 ? '弓手' : '剑士$i',
          'classKey': i == 45 ? 'archer' : 'saber',
          'rarity': 4,
        },
    ],
  };

  @override
  Future<Json> call(String name, Json args) async {
    expect(name, 'inventory');
    reads++;
    if (delay != Duration.zero) await Future<void>.delayed(delay);
    return {
      'total': 45,
      'items': [
        for (int i = 1; i <= 45; i++) {'id': i, 'level': level},
      ],
    };
  }

  @override
  Future<Json> workshop(Json device, String method, Json args) async {
    expect(method, 'box');
    routes.add(args['route']);
    if (routes.last.endsWith('-preview')) return {'previewId': 'temporary'};
    if (args['route'] == 'edit') level = args['body']['fields']['lv'];
    return {
      'revision': '$level',
      'fields': {
        'servants': ['lv'],
      },
      'servants': [
        {
          'id': 1,
          'name': '剑士1',
          'values': {'lv': level},
          'manual': [],
        },
      ],
    };
  }

  @override
  Future<void> close() async {}
  @override
  String? portrait(int id, bool equip) => null;
}

void main() {
  testWidgets(
    'BOX previews a full login by default and lets users keep the roster',
    (t) async {
      final api = _Box();
      final book = WorkshopModel(Workspace(api, true, {'layer': 'cn'}));
      final messenger = t.binding.defaultBinaryMessenger;
      messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
        if (call.method == 'Clipboard.getData') return {'text': '{}'};
        return null;
      });
      addTearDown(
        () => messenger.setMockMethodCallHandler(SystemChannels.platform, null),
      );
      await t.pumpWidget(
        MaterialApp(theme: consoleTheme(), home: const Scaffold()),
      );
      final result = boxImport(t.element(find.byType(Scaffold)), book, {
        'dataImport': {'scopes': []},
      });
      await t.pumpAndSettle();
      Future<void> tap(String label) async {
        await t.tap(find.text(label).last);
        await t.pumpAndSettle();
      }

      expect(find.textContaining('保留手动修正'), findsOneWidget);
      await tap('粘贴 JSON');
      expect(api.routes, ['snapshot-preview']);
      expect(find.text('确认导入当前实例'), findsOneWidget);
      await tap('导入完整账号快照');
      await tap('补充 BOX 练度');
      expect(find.text('确认导入当前实例'), findsNothing);
      expect(find.textContaining('保留手动修正'), findsNothing);
      await tap('粘贴 JSON');
      await t.tap(find.byType(CloseButton));
      await t.pumpAndSettle();
      expect(await result, isFalse);
      expect(api.routes, ['snapshot-preview', 'import-preview']);
    },
  );

  test(
    'Changing a servant removes personal criteria and is fully undoable',
    () async {
      final book = WorkshopModel(Workspace(_Box(), false, {}));
      final cat = await book.loadCatalog();
      final original = <String, dynamic>{
        'svtId': 1001,
        'maaCopyFace': 'old.png',
        'grandSvt': true,
        'maaVerifyGrand': true,
        'grandStarMapLevel': 4,
        'classBoardData': {'grandBondEquipSkillChange': true},
        'skillIds': [11, 12, 13],
        'equip1': {'id': 100, 'lv': 20},
        'equip2': {'id': 200},
        'equip3': {'id': 300},
        'custom': 42,
      };
      setMember(book.document, 4, original);
      final before = copyJson(book.document);
      expect(replaceServant(original, cat.byId[1]!, cat), {
        ...original,
        'svtId': 1,
      });
      book.edit((d) {
        setMember(d, 4, replaceServant(members(d)[4], cat.byId[2]!, cat));
      });
      expect(members(book.document)[4], {
        'svtId': 2,
        'equip1': original['equip1'],
        'custom': 42,
      });
      book.undo();
      expect(book.document, before);
      final support = <String, dynamic>{
        'supportType': 'friend',
        'grandSvt': true,
      };
      expect(replaceServant(support, cat.byId[1]!, cat)['grandSvt'], isTrue);
    },
  );

  for (final ms in [0, 80]) {
    testWidgets(
      'BOX keeps its view across inspection and corrections ($ms ms)',
      (t) async {
        t.view.devicePixelRatio = 1;
        t.view.physicalSize = const Size(1280, 920);
        addTearDown(t.view.reset);
        final api = _Box(Duration(milliseconds: ms));
        final w = Workspace(api, false, {'instance': 'one', 'layer': 'cn'});
        Future<void> show(String tag) async {
          w.inventory = {
            'account': {'tag': tag},
          };
          await t.pumpWidget(
            MaterialApp(
              theme: consoleTheme(),
              home: Scaffold(body: BoxBrowser(w, () {})),
            ),
          );
          await t.pumpAndSettle(const Duration(milliseconds: 16));
        }

        ScrollController scroll() => t
            .widget<CustomScrollView>(
              find.descendant(
                of: find.byType(CollectionBrowser),
                matching: find.byType(CustomScrollView),
              ),
            )
            .controller!;
        Future<void> tap(Finder finder) async {
          await t.ensureVisible(finder);
          await t.tap(finder);
          await t.pumpAndSettle(const Duration(milliseconds: 16));
        }

        await show('A');
        await t.enterText(find.byType(TextField), '剑士');
        await t.pumpAndSettle();
        await tap(find.text('剑').first);
        await tap(find.byTooltip('切换为升序'));
        scroll().jumpTo(140);
        await t.pumpAndSettle();
        expect(scroll().offset, 140);
        final first = scroll();
        for (final edit in [false, true]) {
          await tap(find.text('BOX 管理'));
          expect(first.offset, 140);
          if (edit) {
            // The manager's progress indicator stays active behind the editor.
            final button = find.byIcon(Icons.edit_outlined);
            await t.ensureVisible(button);
            await t.tap(button);
            await t.pump();
            await t.pump(const Duration(milliseconds: 350));
            await t.enterText(find.byType(TextFormField).last, '85');
            await tap(find.text('保存修正'));
          }
          await tap(find.byType(CloseButton));
          if (edit && ms != 0) {
            for (var elapsed = 0; elapsed <= ms; elapsed += 16) {
              await t.pump(const Duration(milliseconds: 16));
            }
          }
          expect(api.reads, edit ? 2 : 1);
          expect(find.text('剑士'), findsOneWidget);
          expect(scroll(), same(first));
          expect(scroll().offset, 140);
          final view = t.widget<CollectionBrowser>(
            find.byType(CollectionBrowser),
          );
          expect(view.records.first['level'], edit ? 85 : 70);
        }
        await show('B');
        expect(find.text('剑士'), findsNothing);
        expect(scroll().offset, 0);
        await t.enterText(find.byType(TextField), '弓手');
        await show('A');
        expect(find.text('剑士'), findsOneWidget);
        expect(scroll().offset, 140);
        scroll().jumpTo(0);
        await t.pumpAndSettle();
        expect(find.byTooltip('切换为降序'), findsOneWidget);
        await t.enterText(find.byType(TextField), '弓手');
        await t.pumpAndSettle();
        // Only the search field matches while A still filters by class.
        expect(find.text('弓手'), findsOneWidget);
        await show('B');
        expect(find.text('弓手'), findsNWidgets(2));
      },
    );
  }
}
