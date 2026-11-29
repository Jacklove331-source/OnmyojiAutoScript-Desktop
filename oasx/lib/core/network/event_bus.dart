import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:oasx/core/network/server_profile.dart';
import 'package:web_socket_channel/io.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

enum EventBusStatus { disconnected, connecting, connected, reconnecting }

class BusEvent {
  final String epoch;
  final int seq;
  final double ts;
  final String instance;
  final String topic;
  final Object? payload;

  const BusEvent({
    required this.epoch,
    required this.seq,
    required this.ts,
    required this.instance,
    required this.topic,
    required this.payload,
  });

  factory BusEvent.fromJson(Map<String, dynamic> json) => BusEvent(
        epoch: json['epoch']?.toString() ?? '',
        seq: (json['seq'] as num?)?.toInt() ?? 0,
        ts: (json['ts'] as num?)?.toDouble() ?? 0,
        instance: json['instance']?.toString() ?? '',
        topic: json['topic']?.toString() ?? '',
        payload: json['payload'],
      );
}

class BusSnapshot {
  final String epoch;
  final int seq;
  final Map<String, dynamic> data;

  const BusSnapshot({
    required this.epoch,
    required this.seq,
    required this.data,
  });
}

/// Single-connection multiplexed `/ws/v2/events` client with epoch/seq replay,
/// atomic snapshot resync, ping heartbeat, and bounded exponential backoff.
class OasxEventBus {
  final ServerProfile profile;
  final Duration initialRetry;
  final Duration maxRetry;
  final Duration connectTimeout;
  final Duration pingInterval;

  WebSocketChannel? _channel;
  StreamSubscription<dynamic>? _subscription;
  Timer? _retryTimer;
  Timer? _pingTimer;
  bool _closed = false;
  int _reconnectAttempt = 0;

  String? _epoch;
  int? _lastSeq;
  EventBusStatus _status = EventBusStatus.disconnected;

  final _events = StreamController<BusEvent>.broadcast();
  final _snapshots = StreamController<BusSnapshot>.broadcast();
  final _statusCtrl = StreamController<EventBusStatus>.broadcast();

  Stream<BusEvent> get events => _events.stream;
  Stream<BusSnapshot> get snapshots => _snapshots.stream;
  Stream<EventBusStatus> get statusStream => _statusCtrl.stream;
  EventBusStatus get status => _status;
  String? get epoch => _epoch;
  int? get lastSeq => _lastSeq;

  OasxEventBus({
    required this.profile,
    this.initialRetry = const Duration(seconds: 1),
    this.maxRetry = const Duration(seconds: 15),
    this.connectTimeout = const Duration(seconds: 3),
    this.pingInterval = const Duration(seconds: 15),
  });

  Uri buildUri() {
    final base = profile.webSocket('/ws/v2/events');
    final query = <String, String>{...base.queryParameters};
    if (_epoch != null && _epoch!.isNotEmpty) {
      query['last_epoch'] = _epoch!;
    }
    if (_lastSeq != null) {
      query['last_seq'] = _lastSeq.toString();
    }
    return base.replace(queryParameters: query.isEmpty ? null : query);
  }

  Future<void> connect() async {
    if (_closed) return;
    _retryTimer?.cancel();
    _setStatus(
        _reconnectAttempt == 0 ? EventBusStatus.connecting : EventBusStatus.reconnecting);
    try {
      final ws = await WebSocket.connect(buildUri().toString())
          .timeout(connectTimeout);
      if (_closed) {
        await ws.close();
        return;
      }
      ws.pingInterval = pingInterval;
      _channel = IOWebSocketChannel(ws);
      _reconnectAttempt = 0;
      _setStatus(EventBusStatus.connected);
      _startPingTimer();
      _subscription = _channel!.stream.listen(
        _handleMessage,
        onError: (_) => _scheduleReconnect(),
        onDone: _scheduleReconnect,
        cancelOnError: true,
      );
    } catch (_) {
      _scheduleReconnect();
    }
  }

  void sendCommand(String instance, String action) {
    if (_status != EventBusStatus.connected || _channel == null) return;
    _channel!.sink.add(jsonEncode({
      'type': 'command',
      'instance': instance,
      'action': action,
    }));
  }

  void sendPing() {
    if (_status != EventBusStatus.connected || _channel == null) return;
    _channel!.sink.add(jsonEncode({'type': 'ping'}));
  }

  void _startPingTimer() {
    _pingTimer?.cancel();
    _pingTimer = Timer.periodic(pingInterval, (_) => sendPing());
  }

  void _handleMessage(dynamic raw) {
    if (raw is! String) return;
    Map<String, dynamic> msg;
    try {
      final decoded = jsonDecode(raw);
      if (decoded is! Map<String, dynamic>) return;
      msg = decoded;
    } catch (_) {
      return;
    }
    final type = msg['type']?.toString();
    switch (type) {
      case 'snapshot':
        _epoch = msg['epoch']?.toString();
        _lastSeq = (msg['seq'] as num?)?.toInt();
        final data = msg['data'] is Map
            ? Map<String, dynamic>.from(msg['data'] as Map)
            : <String, dynamic>{};
        _snapshots.add(BusSnapshot(
          epoch: _epoch ?? '',
          seq: _lastSeq ?? 0,
          data: data,
        ));
        break;
      case 'replay':
        _epoch = msg['epoch']?.toString();
        final list = msg['events'] as List? ?? const [];
        for (final item in list) {
          if (item is Map) {
            final ev = BusEvent.fromJson(Map<String, dynamic>.from(item));
            _lastSeq = ev.seq;
            _events.add(ev);
          }
        }
        final watermark = (msg['seq'] as num?)?.toInt();
        if (watermark != null && (_lastSeq == null || watermark > _lastSeq!)) {
          _lastSeq = watermark;
        }
        break;
      case 'event':
        final ev = BusEvent.fromJson(msg);
        if (ev.epoch.isNotEmpty) _epoch = ev.epoch;
        if (ev.seq > (_lastSeq ?? -1)) _lastSeq = ev.seq;
        _events.add(ev);
        break;
      case 'resync_required':
        // Drop cursor so reconnect requests a clean atomic snapshot.
        _epoch = null;
        _lastSeq = null;
        _reconnectImmediately();
        break;
      case 'pong':
      default:
        break;
    }
  }

  Future<void> _reconnectImmediately() async {
    _pingTimer?.cancel();
    await _subscription?.cancel();
    _subscription = null;
    await _channel?.sink.close();
    _channel = null;
    if (!_closed) {
      unawaited(connect());
    }
  }

  void _scheduleReconnect() {
    if (_closed) return;
    _pingTimer?.cancel();
    _subscription?.cancel();
    _subscription = null;
    _channel = null;
    _setStatus(EventBusStatus.reconnecting);
    final isLoopback = profile.baseUri.host == '127.0.0.1' ||
        profile.baseUri.host == 'localhost' ||
        profile.baseUri.host == '::1';
    final baseMs = (isLoopback && _reconnectAttempt == 0)
        ? 500
        : initialRetry.inMilliseconds * pow(2, min(_reconnectAttempt, 6)).toInt();
    final delay = Duration(milliseconds: min(baseMs, maxRetry.inMilliseconds));
    _reconnectAttempt++;
    _retryTimer?.cancel();
    _retryTimer = Timer(delay, () {
      if (!_closed) unawaited(connect());
    });
  }

  void _setStatus(EventBusStatus next) {
    if (_status == next) return;
    _status = next;
    if (!_statusCtrl.isClosed) _statusCtrl.add(next);
  }

  Future<void> dispose() async {
    _closed = true;
    _retryTimer?.cancel();
    _pingTimer?.cancel();
    await _subscription?.cancel();
    await _channel?.sink.close();
    _setStatus(EventBusStatus.disconnected);
    await _events.close();
    await _snapshots.close();
    await _statusCtrl.close();
  }
}
