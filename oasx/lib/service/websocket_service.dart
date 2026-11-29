import 'dart:async';
import 'dart:io';
import 'package:get/get.dart';
import 'package:oasx/api/api_client.dart';
import 'dart:math';
import 'package:web_socket_channel/web_socket_channel.dart';
import 'package:web_socket_channel/io.dart';

typedef MessageListener = void Function(dynamic message);

class WebSocketService extends GetxService {
  final Map<String, WebSocketClient> _clients = {};

  /// connect to webSocket
  /// name: scriptName
  /// url(optional): webSocket url, if it is null, it will change to 'ws://${ApiClient().address}/ws/$name'
  /// listener(optional): webSocket message listener. it will add to ws listeners, message broadcast to all listeners
  /// force(optional): Although ws already opened, it will force connect to ws.Deal some ws problems(opened, but error)
  /// return: WebSocketClient. can send message
  Future<WebSocketClient> connect(
      {required String name,
      String? url,
      MessageListener? listener,
      bool force = false}) async {
    if (!force && _clients.containsKey(name)) {
      final client = _clients[name]!._addListener(listener);
      await client._connect();
      return client;
    }
    if (force && _clients.containsKey(name)) {
      await close(name, reconnect: false);
    }

    url ??= ApiClient()
        .profile
        .webSocket('/ws/${Uri.encodeComponent(name)}')
        .toString();
    final client = WebSocketClient(
      name: name,
      url: url,
    )._addListener(listener);
    _clients[name] = client;
    await client._connect();
    return client;
  }

  /// use manager sends message to script socket
  Future<void> send(String name, String message) async {
    final client = _clients[name];
    if (client != null) {
      client.send(message);
    } else {
      printInfo(info: "ws[$name] want to send, but not connected");
    }
  }

  /// use WebSocketClient to close webSocket and remove this client
  Future<void> close(String name,
      {int code = WebSocketStatus.normalClosure,
      String reason = "normal close",
      bool reconnect = false}) async {
    final client = _clients[name];
    if (client != null) {
      _clients.remove(name);
      await client._close(code, reason, reconnect: reconnect);
    }
    printInfo(info: "ws[$name] closed");
  }

  Future<void> closeAll() async {
    final clients = _clients.values.toList();
    _clients.clear();
    await Future.wait(clients.map((client) =>
        client._close(WebSocketStatus.normalClosure, 'global close')));
    printInfo(info: "ws all closed");
  }

  void removeAllListeners(String name) {
    final client = _clients[name];
    if (client != null) {
      client._listeners.clear();
    }
    printInfo(info: "ws[$name] listeners removed");
  }
}

enum WsStatus {
  /// prepare to connect ws
  connecting,

  /// ws connected
  connected,

  /// ws closed but try to connect
  reconnecting,

  /// ws closed
  closed,

  /// ws error but may also connected
  error,
}

class WebSocketClient {
  final String name;
  final String url;

  WebSocketChannel? _channel;
  final List<MessageListener> _listeners = [];
  bool _shouldReconnect = true;
  int _reconnectCount = 0;
  final Duration initialRetry;
  final Duration maxRetry;
  final Duration connectTimeout;
  Timer? _retryTimer;
  StreamSubscription<dynamic>? _subscription;
  HttpClient? _transport;
  Future<void>? _attempt;
  int _generation = 0;
  bool _opened = false;
  final status = WsStatus.connecting.obs;

  WebSocketClient({
    required this.name,
    required this.url,
    this.initialRetry = const Duration(seconds: 1),
    this.maxRetry = const Duration(seconds: 15),
    this.connectTimeout = const Duration(seconds: 3),
  });

  Future<void> open({MessageListener? listener}) async {
    _addListener(listener);
    await _connect();
  }

  Future<void> close() => _close(WebSocketStatus.normalClosure, 'client close');

  void send(String data) {
    if (status.value == WsStatus.connected) {
      _channel?.sink.add(data);
    } else {
      printInfo(info: "[$name] cannot send, status=${status.value}");
    }
  }

  /// 发送消息收到第一条消息就立马返回,超时返回null
  Future<T?> sendAndWaitOnce<T>(
    String data, {
    T Function(dynamic msg)? onResult,
    Duration timeout = const Duration(seconds: 5),
  }) async {
    return sendAndWaitUntil(data,
        check: (msg) async => true, onResult: onResult, timeout: timeout);
  }

  /// 发送消息等到check条件满足返回收到的消息,超时返回null
  /// [onResult] 自定义转换返回结果,默认直接返回收到消息
  Future<T?> sendAndWaitUntil<T>(
    String data, {
    required Future<bool> Function(dynamic msg) check,
    T Function(dynamic msg)? onResult,
    Duration timeout = const Duration(seconds: 5),
  }) async {
    final completer = Completer<T?>();

    late MessageListener tmpListener;
    tmpListener = (msg) async {
      try {
        if (await check(msg) && !completer.isCompleted) {
          if (onResult != null) {
            completer.complete(onResult(msg));
          } else {
            completer.complete(msg);
          }
          _removeListener(tmpListener);
        }
      } catch (e) {
        // check 抛错忽略
      }
    };

    _addListener(tmpListener);
    send(data);

    // 超时处理
    Future.delayed(timeout, () {
      if (!completer.isCompleted) {
        completer.complete(null);
        _removeListener(tmpListener);
      }
    });

    return completer.future;
  }

  Future<void> _connect() {
    if (!_shouldReconnect || status.value == WsStatus.connected) {
      return Future.value();
    }
    return _attempt ??= _connectAttempt().whenComplete(() => _attempt = null);
  }

  Future<void> _connectAttempt() async {
    final generation = ++_generation;
    _retryTimer?.cancel();
    _retryTimer = null;
    await _disposeConnection();
    if (!_shouldReconnect || generation != _generation) return;
    status.value = _opened ? WsStatus.reconnecting : WsStatus.connecting;
    _opened = true;
    final transport = HttpClient()..connectionTimeout = connectTimeout;
    _transport = transport;
    try {
      final socket = await WebSocket.connect(url, customClient: transport)
          .timeout(connectTimeout, onTimeout: () {
        transport.close(force: true);
        throw TimeoutException('WebSocket connection timed out');
      });
      if (!_shouldReconnect || generation != _generation) {
        socket.close();
        transport.close(force: true);
        return;
      }
      socket.pingInterval = const Duration(seconds: 15);
      _channel = IOWebSocketChannel(socket);
      status.value = WsStatus.connected;
      _reconnectCount = 0;
      _subscription = _channel!.stream.listen(
          (message) {
            if (generation != _generation) return;
            for (final listener in List<MessageListener>.from(_listeners)) {
              try {
                listener(message);
              } on Object catch (error) {
                printError(info: 'ws[$name] listener failed: $error');
              }
            }
          },
          onDone: () => _reconnect(generation),
          onError: (Object error) {
            _reconnect(generation);
          });
    } on Object catch (error) {
      transport.close(force: true);
      if (generation == _generation && _shouldReconnect) {
        printError(info: 'ws[$name] connection failed: $error');
        _reconnect(generation);
      }
    }
  }

  Future<void> _disposeConnection() async {
    final channel = _channel;
    final subscription = _subscription;
    final transport = _transport;
    _channel = null;
    _subscription = null;
    _transport = null;
    transport?.close(force: true);
    await subscription?.cancel();
    try {
      await channel?.sink.close().timeout(const Duration(seconds: 1));
    } on Object {/* The exact owned transport is already closed. */}
  }

  WebSocketClient _addListener(MessageListener? listener) {
    if (listener != null && !_listeners.contains(listener)) {
      _listeners.add(listener);
      printInfo(info: "ws[$name] listener added");
    }
    return this;
  }

  void _removeListener(MessageListener listener) {
    _listeners.remove(listener);
    printInfo(info: "ws[$name] listener removed");
  }

  Future<void> _close(int code, String reason, {bool reconnect = false}) async {
    _shouldReconnect = reconnect;
    _generation++;
    _retryTimer?.cancel();
    _retryTimer = null;
    _listeners.clear();
    status.value = WsStatus.closed;
    await _disposeConnection();
    if (reconnect) _reconnect(_generation);
  }

  void _reconnect(int generation) {
    if (!_shouldReconnect || generation != _generation || _retryTimer != null) {
      return;
    }
    status.value = WsStatus.reconnecting;
    final delay = min(maxRetry.inMilliseconds,
        initialRetry.inMilliseconds * (1 << min(_reconnectCount, 8)));
    _reconnectCount++;
    _retryTimer = Timer(Duration(milliseconds: delay), () {
      _retryTimer = null;
      _connect();
    });
  }
}
