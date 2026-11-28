import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get/get.dart';
import 'package:oasx/model/script_model.dart';
import 'package:oasx/service/script_service.dart';
import 'package:oasx/service/websocket_service.dart';
import 'package:oasx/views/args/args_view.dart';
import 'package:oasx/views/nav/view_nav.dart';
import 'package:oasx/views/overview/overview_view.dart';

class StubScriptService extends GetxService implements ScriptService {
  @override
  final scriptModelMap = <String, ScriptModel>{}.obs;
  @override
  final wsService = WebSocketService();
  final connected = <String>[];

  @override
  Future<void> onInit() async {
    super.onInit();
  }

  @override
  Future<void> onClose() async {
    super.onClose();
  }

  @override
  ScriptModel? findScriptModel(String name) => scriptModelMap[name];
  @override
  void addScriptModel(dynamic model) {
    final script = model is String ? ScriptModel(model) : model as ScriptModel;
    scriptModelMap[script.name] = script;
  }

  @override
  void deleteScriptModel(String name) => scriptModelMap.remove(name);
  @override
  Future<void> connectScript(String name) async => connected.add(name);
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Map<String, dynamic> taskData(String value) => {
      'general': [
        {'name': 'path', 'type': 'string', 'value': value}
      ]
    };

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => Get.testMode = true);
  tearDown(() async => Get.reset());

  test('selected-account rename retains its model and reconnects the new name',
      () async {
    final service = StubScriptService()..addScriptModel('oas1');
    Get.put<ScriptService>(service);
    Get.put<OverviewController>(OverviewController(name: 'oas1'), tag: 'oas1');
    final nav = NavCtrl(renameOnServer: (_, __) async => true);
    nav.navNameList.assignAll(['Home', 'oas1']);
    nav.selectedIndex.value = 1;
    nav.selectedScript.value = 'oas1';
    await nav.renameConfig('oas1', 'renamed');
    expect(nav.selectedScript.value, 'renamed');
    expect(service.findScriptModel('oas1'), isNull);
    expect(service.findScriptModel('renamed'), isNotNull);
    expect(Get.find<OverviewController>(tag: 'renamed').scriptModel.name,
        'renamed');
    expect(service.connected, ['renamed']);
  });

  test('renaming another account does not change the selected account',
      () async {
    final service = StubScriptService()
      ..addScriptModel('oas1')
      ..addScriptModel('oas3');
    Get.put<ScriptService>(service);
    final nav = NavCtrl(renameOnServer: (_, __) async => true);
    nav.navNameList.assignAll(['Home', 'oas1', 'oas3']);
    nav.selectedIndex.value = 2;
    nav.selectedScript.value = 'oas3';
    await nav.renameConfig('oas1', 'renamed');
    expect(nav.selectedScript.value, 'oas3');
    expect(service.findScriptModel('renamed'), isNotNull);
    expect(service.connected, ['renamed']);
  });

  test('failed rename leaves all local account bindings intact', () async {
    final service = StubScriptService()..addScriptModel('oas1');
    Get.put<ScriptService>(service);
    final nav = NavCtrl(renameOnServer: (_, __) async => false);
    nav.navNameList.assignAll(['Home', 'oas1']);
    nav.selectedIndex.value = 1;
    nav.selectedScript.value = 'oas1';
    await nav.renameConfig('oas1', 'renamed');
    expect(nav.navNameList, ['Home', 'oas1']);
    expect(nav.selectedScript.value, 'oas1');
    expect(service.findScriptModel('oas1'), isNotNull);
    expect(service.connected, isEmpty);
  });

  test('late task response cannot replace a newer task and account', () async {
    final first = Completer<Map<String, dynamic>>();
    final second = Completer<Map<String, dynamic>>();
    final controller = ArgsController(
        loader: (config, task) =>
            config == 'oas1' ? first.future : second.future);
    final oldLoad = controller.loadGroups(config: 'oas1', task: 'TaskA');
    final newLoad = controller.loadGroups(config: 'oas3', task: 'TaskB');
    second.complete(taskData('new task'));
    await newLoad;
    first.complete(taskData('old task'));
    await oldLoad;
    expect(controller.loadedConfig, 'oas3');
    expect(controller.loadedTask, 'TaskB');
    expect(controller.groupsData.value['general']!.members.first.value,
        'new task');
  });

  test('controller close ignores a later parameter response', () async {
    final response = Completer<Map<String, dynamic>>();
    final controller = ArgsController(loader: (_, __) => response.future);
    final loading = controller.loadGroups(config: 'oas1', task: 'TaskA');
    controller.onClose();
    response.complete(taskData('late'));
    await loading;
    expect(controller.groupsName.value, isEmpty);
  });

  test(
      'legacy empty targets bind to the loaded form rather than global navigation',
      () async {
    final writes = <List<dynamic>>[];
    final controller = ArgsController(
      loader: (_, __) async => taskData('old'),
      writer: (config, task, group, argument, type, value) async {
        writes.add([config, task, group, argument, type, value]);
        return true;
      },
    );
    await controller.loadGroups(config: 'oas1', task: 'TaskA');
    await controller.setArgument('', '', 'general', 'path', 'string', 'edited');
    expect(writes.single.take(2), ['oas1', 'TaskA']);
  });

  test('no loaded context cannot issue an unbound parameter write', () async {
    var writes = 0;
    final controller =
        ArgsController(writer: (_, __, ___, ____, _____, ______) async {
      writes++;
      return true;
    });
    await controller.setArgument('', '', 'general', 'path', 'string', 'edited');
    expect(writes, 0);
  });

  Future<ArgsController> formController(List<List<dynamic>> writes) async {
    final controller = ArgsController(
      loader: (_, task) async => taskData(task),
      writer: (config, task, group, argument, type, value) async {
        writes.add([config, task, group, argument, type, value]);
        return true;
      },
    );
    await controller.loadGroups(config: 'oas1', task: 'TaskA');
    Get.put<ArgsController>(controller);
    return controller;
  }

  Widget form(ArgsController controller, String config, String task) =>
      GetMaterialApp(
        home: Scaffold(
          body: ArgumentView(
            key: ValueKey('$config/$task/general/path'),
            config: config,
            task: task,
            argument: controller.groupsData.value['general']!.members.first
                as ArgumentModel,
            index: 0,
            getGroupName: () => 'general',
            setArgument: controller.setArgument,
          ),
        ),
      );

  testWidgets(
      'pending edit survives account/task switch and saves only to its origin',
      (tester) async {
    final writes = <List<dynamic>>[];
    final controller = await formController(writes);
    await tester.pumpWidget(form(controller, 'oas1', 'TaskA'));
    await tester.enterText(find.byType(TextFormField), 'edited A');
    await tester.pump(const Duration(milliseconds: 300));
    await controller.loadGroups(config: 'oas3', task: 'TaskB');
    await tester.pumpWidget(form(controller, 'oas3', 'TaskB'));
    await tester.pump();
    expect(writes, [
      ['oas1', 'TaskA', 'general', 'path', 'string', 'edited A']
    ]);
    await tester.pump(const Duration(seconds: 2));
    expect(writes.length, 1);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('leaving a form flushes the last edit once and removes its timer',
      (tester) async {
    final writes = <List<dynamic>>[];
    final controller = await formController(writes);
    await tester.pumpWidget(form(controller, 'oas1', 'TaskA'));
    await tester.enterText(find.byType(TextFormField), 'final edit');
    await tester.pump(const Duration(milliseconds: 200));
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump(const Duration(seconds: 2));
    expect(writes.single.last, 'final edit');
    expect(writes.single.take(2), ['oas1', 'TaskA']);
    expect(tester.takeException(), isNull);
  });

  testWidgets('rapid typing coalesces and preserves the final value on leave',
      (tester) async {
    final writes = <List<dynamic>>[];
    final controller = await formController(writes);
    await tester.pumpWidget(form(controller, 'oas1', 'TaskA'));
    await tester.enterText(find.byType(TextFormField), 'first');
    await tester.pump(const Duration(milliseconds: 200));
    await tester.enterText(find.byType(TextFormField), 'latest');
    await tester.pump(const Duration(milliseconds: 200));
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump(const Duration(seconds: 2));
    expect(writes.length, 1);
    expect(writes.single.last, 'latest');
  });
}
