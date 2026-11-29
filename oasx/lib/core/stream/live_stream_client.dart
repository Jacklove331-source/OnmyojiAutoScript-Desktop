import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:oasx/core/network/server_profile.dart';
import 'package:web_socket_channel/io.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

class LiveStreamFrame {
  final Uint8List? bytes;
  final bool unchanged;
  final bool missing;
  final DateTime receivedAt;

  const LiveStreamFrame({
    this.bytes,
    this.unchanged = false,
    this.missing = false,
    required this.receivedAt,
  });
}

/// On-demand binary WebSocket frame consumer for `/ws/v2/stream/{instance}`.
/// Automatically disconnects on pause/dispose so the backend performs zero
/// idle monitoring encodes when no monitor panel is visible.
class LiveStreamClient {
  final ServerProfile profile;
  final String instance;
  final int fps;
  final int quality;
  final Duration connectTimeout;

  WebSocketChannel? _channel;
  StreamSubscription<dynamic>? _sub;
  bool _active = false;
  final _frames = StreamController<LiveStreamFrame>.broadcast();

  Stream<LiveStreamFrame> get frames => _frames.stream;
  bool get isActive => _active;

  LiveStreamClient({
    required this.profile,
    required this.instance,
    this.fps = 5,
    this.quality = 75,
    this.connectTimeout = const Duration(seconds: 3),
  });

  Uri buildUri() {
    final safeFps = fps.clamp(1, 10);
    final safeQ = quality.clamp(30, 95);
    final base = profile.webSocket('/ws/v2/stream/${Uri.encodeComponent(instance)}');
    return base.replace(queryParameters: {
      ...base.queryParameters,
      'fps': '$safeFps',
      'quality': '$safeQ',
    });
  }

  Future<bool> start() async {
    if (_active) return true;
    try {
      final ws = await WebSocket.connect(buildUri().toString())
          .timeout(connectTimeout);
      _channel = IOWebSocketChannel(ws);
      _active = true;
      _sub = _channel!.stream.listen(
        _onData,
        onError: (_) => stop(),
        onDone: () => stop(),
        cancelOnError: true,
      );
      return true;
    } catch (_) {
      _active = false;
      return false;
    }
  }

  void _onData(dynamic data) {
    if (data is List<int>) {
      _frames.add(LiveStreamFrame(
        bytes: Uint8List.fromList(data),
        receivedAt: DateTime.now(),
      ));
      return;
    }
    if (data is String) {
      try {
        final decoded = jsonDecode(data);
        if (decoded is Map && decoded['type'] == 'heartbeat') {
          _frames.add(LiveStreamFrame(
            unchanged: decoded['unchanged'] == true,
            missing: decoded['missing'] == true,
            receivedAt: DateTime.now(),
          ));
        }
      } catch (_) {}
    }
  }

  Future<void> stop() async {
    _active = false;
    final sub = _sub;
    _sub = null;
    await sub?.cancel();
    final ch = _channel;
    _channel = null;
    try {
      ch?.sink.add('close');
      await ch?.sink.close();
    } catch (_) {}
  }

  Future<void> dispose() async {
    await stop();
    await _frames.close();
  }
}
