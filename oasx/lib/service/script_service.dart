import 'dart:convert';

import 'package:get/get.dart';
import 'package:oasx/core/store/app_storage.dart';
import 'package:oasx/api/api_client.dart';
import 'package:oasx/core/logging/log_store.dart';
import 'package:oasx/model/script_model.dart';
import 'package:oasx/service/websocket_service.dart';
import 'package:oasx/views/overview/overview_view.dart';

class ScriptService extends GetxService {
  // ignore: unused_field
  final _storage = AppStorage.instance;
  final wsService = Get.find<WebSocketService>();
  final scriptModelMap = <String, ScriptModel>{}.obs;
  bool _bootstrapped = false;

  /// 后端配置列表 + 每个配置的 WS 连接：**不阻塞注册**，由 LayoutBinding 调用。
  /// 任何一步失败只记日志（以前 onInit 里 await，失败会让 ScriptService 注册不上，
  /// 桌面布局 Get.find 直接抛异常 → 白屏）。
  Future<void> bootstrap() async {
    if (_bootstrapped) return;
    _bootstrapped = true;
    try {
      final scriptList = await ApiClient().getScriptList();
      if (scriptList.isNotEmpty) {
        await Future.wait(scriptList.map((name) => connectScript(name)));
      }
    } catch (e) {
      printError(info: 'ScriptService bootstrap failed: $e');
    }
  }

  @override
  void onInit() {
    super.onInit();
    bootstrap();
  }

  @override
  Future<void> onClose() async {
    await Future.wait([
      ...scriptModelMap.keys.map((e) => Future.wait([
            wsService.close(e),
            Get.delete<OverviewController>(tag: e, force: true)
          ])),
    ]);
    scriptModelMap.clear();
    super.onClose();
  }

  Future<void> connectScript(String name) async {
    if (!scriptModelMap.containsKey(name)) {
      addScriptModel(name);
    }
    wsService.removeAllListeners(name);
    final profileId = ApiClient().profile.id;
    await wsService.connect(
        name: name,
        listener: (message) {
          if (ApiClient().profile.id == profileId) wsListener(message, name);
        });
  }

  Future<void> disconnectForProfileChange() async {
    await wsService.closeAll();
    scriptModelMap.clear();
    _bootstrapped = false;
  }

  Future<void> startScript(String name) async {
    await connectScript(name);
    await wsService.send(name, 'start');
    await wsService.send(name, 'get_state');
  }

  void wsListener(dynamic message, String name) {
    if (message is! String) return;
    final store =
        ScriptLogStores.instance.forScript(ApiClient().profile.id, name);
    final model = scriptModelMap[name];
    try {
      final data = jsonDecode(message);
      if (data is Map && data['state'] is int && model != null) {
        model.update(state: ScriptState.getState(data['state']));
        return;
      }
      if (data is Map && data['schedule'] is Map && model != null) {
        final schedule = data['schedule'] as Map;
        TaskItemModel? item(Object? value) {
          if (value is! Map ||
              value['name'] is! String ||
              value['next_run'] is! String) return null;
          return TaskItemModel(
              value['name'] as String, value['next_run'] as String);
        }

        List<TaskItemModel> items(Object? value) => value is List
            ? value.map(item).whereType<TaskItemModel>().toList()
            : [];
        model.update(
            runningTask: item(schedule['running']) ?? TaskItemModel.empty(),
            pendingTaskList: items(schedule['pending']),
            waitingTaskList: items(schedule['waiting']));
        return;
      }
    } on FormatException {/* Keep non-JSON and malformed records in history. */}
    store.append(message);
  }

  Future<void> stopScript(String name) async {
    if (!scriptModelMap.containsKey(name)) return;
    await wsService.send(name, 'stop');
  }

  void addScriptModel(dynamic sm) {
    if (sm is String) {
      sm = ScriptModel(sm);
    }
    if (scriptModelMap.containsKey(sm.name)) return;
    scriptModelMap[sm.name] = sm;
  }

  void updateScriptModel(ScriptModel sm) {
    if (!scriptModelMap.containsKey(sm.name)) return;
    scriptModelMap[sm.name] = sm;
  }

  void addOrUpdateScriptModel(ScriptModel sm) {
    if (scriptModelMap.containsKey(sm.name)) {
      updateScriptModel(sm);
    } else {
      addScriptModel(sm);
    }
  }

  void deleteScriptModel(String name) {
    if (!scriptModelMap.containsKey(name)) return;
    scriptModelMap.remove(name);
    wsService.close(name);
  }

  ScriptModel? findScriptModel(String name) {
    return scriptModelMap[name];
  }
}
