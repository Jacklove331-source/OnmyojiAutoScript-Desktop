import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'windows_job_process.dart';

enum BackendHostState {
  stopped,
  checkingEnvironment,
  starting,
  probing,
  ready,
  attached,
  error
}

class LocalBackendHost {
  final String root;
  final int port;
  final String? pythonExecutable;
  final Duration startupTimeout;
  final bool manageProcessTree;
  final void Function(String) log;
  final void Function(BackendHostState)? onState;
  BackendHostState state = BackendHostState.stopped;
  Process? _process;
  WindowsJobProcess? _job;
  Future<int>? _exit;
  Future<void>? _starting;
  bool _exited = false;
  bool get ownsBackend => _process != null && !_exited;
  int? get pid => _process?.pid;
  final List<StreamSubscription<String>> _output = [];
  final String _token = _secret();
  final String _hostId = _secret();

  LocalBackendHost(
      {required this.root,
      this.port = 22288,
      this.pythonExecutable,
      this.startupTimeout = const Duration(seconds: 30),
      this.manageProcessTree = false,
      void Function(String)? log,
      this.onState})
      : log = log ?? _ignore {
    if (port < 1 || port > 65535) throw ArgumentError.value(port, 'port');
  }

  static void _ignore(String _) {}
  static String _secret() =>
      base64UrlEncode(List.generate(24, (_) => Random.secure().nextInt(256)));

  void _setState(BackendHostState next) {
    state = next;
    onState?.call(next);
  }

  String get _python =>
      pythonExecutable ??
      '$root/toolkit/${Platform.isWindows ? 'pythonw.exe' : 'python3'}';
  File get _pidFile => File('$root/.oas_server.$port.pid.json');

  Map<String, String> get environment {
    final inherited = Platform.environment.entries
            .where((entry) => entry.key.toUpperCase() == 'PATH')
            .map((entry) => entry.value)
            .firstOrNull ??
        '';
    return {
      'PATH': [
        root,
        '$root/toolkit/Git/cmd',
        '$root/toolkit/Git/mingw64/bin',
        '$root/toolkit',
        '$root/toolkit/Scripts',
        '$root/toolkit/Lib/site-packages/adbutils/binaries',
        inherited
      ].join(Platform.isWindows ? ';' : ':'),
      'OAS_HOST_ID': _hostId,
      'OAS_HOST_TOKEN': _token,
      'PYTHONUNBUFFERED': '1',
    };
  }

  Future<Map<String, dynamic>?> _health() async {
    final client = HttpClient()
      ..connectionTimeout = const Duration(milliseconds: 500);
    try {
      final request = await client
          .getUrl(Uri.http('127.0.0.1:$port', '/api/v2/system/health'));
      final response =
          await request.close().timeout(const Duration(seconds: 1));
      if (response.statusCode != 200) return null;
      final value = jsonDecode(await utf8.decoder
          .bind(response)
          .join()
          .timeout(const Duration(seconds: 1)));
      return value is Map<String, dynamic> ? value : null;
    } on Exception {
      return null;
    } finally {
      client.close(force: true);
    }
  }

  Future<bool> _portOccupied() async {
    try {
      final socket = await Socket.connect('127.0.0.1', port,
          timeout: const Duration(milliseconds: 400));
      socket.destroy();
      return true;
    } on SocketException {
      return false;
    }
  }

  Future<void> start() {
    // All callers share one startup; no installer/start race and no duplicate child.
    return _starting ??= _start().whenComplete(() => _starting = null);
  }

  Future<void> _start() async {
    if (ownsBackend) return;
    _setState(BackendHostState.checkingEnvironment);
    try {
      if (!File(_python).existsSync() ||
          !File('$root/server.py').existsSync()) {
        throw StateError('请检查 OAS 目录、Python 和 server.py');
      }
      if (await _portOccupied()) {
        final health = await _health();
        if (health?['service'] == 'OAS' &&
            _samePath(health?['root']?.toString() ?? '',
                Directory(root).absolute.path)) {
          _setState(BackendHostState.attached);
          log('已连接已有 OAS；该进程由原启动器管理');
          return;
        }
        throw StateError('端口 $port 已被占用，请选择其他端口或连接已有服务');
      }
      _setState(BackendHostState.starting);
      final process = await Process.start(
          _python, ['server.py', '--host', '127.0.0.1', '--port', '$port'],
          workingDirectory: root, environment: environment, runInShell: false);
      _process = process;
      _exited = false;
      _exit = process.exitCode.then((code) {
        _exited = true;
        if (state != BackendHostState.stopped) {
          _setState(
              code == 0 ? BackendHostState.stopped : BackendHostState.error);
        }
        return code;
      });
      try {
        if (manageProcessTree) _job = WindowsJobProcess.attach(process.pid);
      } on Object catch (error) {
        log('进程树托管不可用，将保留精确进程管理：$error');
      }
      for (final stream in [process.stdout, process.stderr]) {
        _output.add(stream
            .transform(const Utf8Decoder(allowMalformed: true))
            .transform(const LineSplitter())
            .listen(log));
      }
      final temporary = File('${_pidFile.path}.$_hostId.tmp');
      await temporary.writeAsString(
          jsonEncode({
            'pid': process.pid,
            'host_id': _hostId,
            'root': Directory(root).absolute.path,
            'port': port
          }),
          flush: true);
      await temporary.rename(_pidFile.path);
      _setState(BackendHostState.probing);
      final deadline = DateTime.now().add(startupTimeout);
      while (DateTime.now().isBefore(deadline) && !_exited) {
        final health = await _health();
        if (health?['service'] == 'OAS' &&
            health?['server_id'] == _hostId &&
            _samePath(health?['root']?.toString() ?? '',
                Directory(root).absolute.path)) {
          _setState(BackendHostState.ready);
          log('OAS 已就绪，PID ${process.pid}，端口 $port');
          return;
        }
        await Future<void>.delayed(const Duration(milliseconds: 150));
      }
      throw StateError('OAS 启动失败或健康检查超时，请查看日志');
    } on Object {
      if (ownsBackend) await stop();
      _setState(BackendHostState.error);
      rethrow;
    }
  }

  static bool _samePath(String a, String b) {
    String normalize(String value) =>
        value.replaceAll('\\', '/').replaceAll(RegExp(r'/+$'), '');
    return Platform.isWindows
        ? normalize(a).toLowerCase() == normalize(b).toLowerCase()
        : normalize(a) == normalize(b);
  }

  Future<void> stop({Duration grace = const Duration(seconds: 12)}) async {
    final process = _process;
    if (process == null) return; // Attached servers are never stopped here.
    if (!_exited) {
      final client = HttpClient()
        ..connectionTimeout = const Duration(seconds: 1);
      try {
        final request = await client
            .postUrl(Uri.http('127.0.0.1:$port', '/api/v2/system/shutdown'));
        request.headers.set('X-OAS-Host-Token', _token);
        final response =
            await request.close().timeout(const Duration(seconds: 2));
        await response.drain<void>().timeout(const Duration(seconds: 2));
      } on Exception {
        // A hung or partially started child still has an owned OS handle.
      } finally {
        client.close(force: true);
      }
      try {
        await _exit!.timeout(grace);
      } on TimeoutException {
        if (!_exited) {
          if (_job != null) {
            _job!.terminate();
          } else {
            process.kill();
          }
          await _exit!.timeout(const Duration(seconds: 3));
        }
      }
    }
    await _removeOwnPidFile();
    _process = null;
    _job?.close();
    _job = null;
    for (final subscription in _output) {
      await subscription.cancel();
    }
    _output.clear();
    _setState(BackendHostState.stopped);
  }

  Future<void> _removeOwnPidFile() async {
    try {
      final value = jsonDecode(await _pidFile.readAsString());
      if (value is Map && value['host_id'] == _hostId) await _pidFile.delete();
    } on FileSystemException {
      // Already removed, or a read-only installation directory.
    } on FormatException {
      log('PID 元数据已变化，保留该文件供排查');
    }
  }

  /// Closing a view is distinct from the explicit Stop command.
  void detach() {
    _job?.close();
    _job = null;
  }
}
