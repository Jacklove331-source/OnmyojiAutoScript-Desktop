part of server;

class ServerController extends GetxController with LogMixin {
  final rootPathServer = ''.obs;
  final rootPathAuthenticated = true.obs;
  final showDeploy = true.obs;

  final log = ''.obs;
  final deployContent = ''.obs;
  LocalBackendHost? _host;
  final hostState = BackendHostState.stopped.obs;

  @override
  void onInit() {
    rootPathServer.value =
        Get.find<SettingsController>().storage.read('rootPathServer') ??
            'Please set OAS root path';
    rootPathAuthenticated.value = authenticatePath(rootPathServer.value);
    if (rootPathAuthenticated.value) {
      readDeploy();
    }
    super.onInit();
  }

  void updateRootPathServer(String value) {
    if (hostState.value == BackendHostState.starting ||
        hostState.value == BackendHostState.probing) return;
    _host?.detach();
    _host = null;
    if (authenticatePath(value)) {
      rootPathAuthenticated.value = true;
    } else {
      rootPathAuthenticated.value = false;
    }
    // value = value.replaceAll('\\', '\\\\');
    rootPathServer.value = value;
    Get.find<SettingsController>()
        .storage
        .write('rootPathServer', rootPathServer.value);
    if (rootPathAuthenticated.value) {
      readDeploy();
    }
  }

  bool authenticatePath(String root) {
    root.replaceAll('\\', '/');
    try {
      // 先是判断根目录
      Directory rootDir = Directory(root);
      if (!rootDir.existsSync()) {
        return false;
      }
      // 然后是判断python是否存在
      File python = File('${rootDir.path}/toolkit/python.exe');
      if (!python.existsSync()) {
        return false;
      }
      File entrypoint = File('${rootDir.path}/server.py');
      if (!entrypoint.existsSync()) {
        return false;
      }
      // 然后判断deploy是否存在
      File deploy = File('${rootDir.path}/config/deploy.yaml');
      if (!deploy.existsSync()) {
        return false;
      }
    } catch (e) {
      printError(info: e.toString());
      return false;
    }

    return true;
  }

  Future<void> run() async {
    clearLog();
    final match = RegExp(r'^\s*WebuiPort:\s*(\d+)', multiLine: true)
        .firstMatch(deployContent.value);
    final port = int.tryParse(match?.group(1) ?? '') ?? 22288;
    _host ??= LocalBackendHost(
        root: rootPathServer.value,
        port: port,
        log: addLog,
        onState: (state) => hostState.value = state);
    try {
      await _host!.start();
    } on Object catch (error) {
      addLog('ERROR: $error');
    }
  }

  Future<void> stopOwnedBackend() async => _host?.stop();

  @override
  void onClose() {
    _host?.detach();
    super.onClose();
  }

  void readDeploy() {
    String filePath = '${rootPathServer.value}\\config\\deploy.yaml';
    try {
      File file = File(filePath);
      if (file.existsSync()) {
        deployContent.value = file.readAsStringSync();
        return;
      } else {
        deployContent.value = 'File not found';
        return;
      }
    } catch (e) {
      deployContent.value = 'Error reading file: $e';
      return;
    }
  }

  void writeDeploy(String value) {
    String filePath = '${rootPathServer.value}\\config\\deploy.yaml';
    deployContent.value = value;
    try {
      File file = File(filePath);
      if (file.existsSync()) {
        file.copySync('$filePath.bak.${DateTime.now().millisecondsSinceEpoch}');
        final temporary = File('$filePath.tmp');
        temporary.writeAsStringSync(deployContent.value, flush: true);
        temporary.renameSync(filePath);
        return;
      } else {
        deployContent.value = 'File not found';
        return;
      }
    } catch (e) {
      deployContent.value = 'Error writing file: $e';
      return;
    }
  }
}
