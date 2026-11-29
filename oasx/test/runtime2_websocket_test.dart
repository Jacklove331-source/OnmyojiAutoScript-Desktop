import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:oasx/service/websocket_service.dart';

Future<void> until(bool Function() condition) async {
  for (var i = 0; i < 150; i++) {
    if (condition()) return;
    await Future<void>.delayed(const Duration(milliseconds: 20));
  }
  fail('WebSocket condition timed out');
}

void main() {
  test(
      'connection recovers after more than ten failed attempts and close cancels retries',
      () async {
    final reservation = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final port = reservation.port;
    await reservation.close(force: true);
    final messages = <String>[];
    final client = WebSocketClient(
        name: 'isolated',
        url: 'ws://127.0.0.1:$port/ws',
        initialRetry: const Duration(milliseconds: 20),
        maxRetry: const Duration(milliseconds: 40),
        connectTimeout: const Duration(milliseconds: 100));
    HttpServer? server;
    final sockets = <WebSocket>[];
    addTearDown(() async {
      await client.close();
      for (final socket in sockets) {
        await socket.close();
      }
      await server?.close(force: true);
    });
    await client.open(listener: (value) => messages.add('$value'));
    await Future<void>.delayed(const Duration(milliseconds: 600));
    server = await HttpServer.bind(InternetAddress.loopbackIPv4, port);
    server.listen((request) async {
      final socket = await WebSocketTransformer.upgrade(request);
      sockets.add(socket);
      socket.add('state restored');
    });
    await until(() => messages.isNotEmpty);
    expect(client.status.value, WsStatus.connected);
    expect(messages.single, 'state restored');
    await client.close();
    final connections = sockets.length;
    await Future<void>.delayed(const Duration(milliseconds: 150));
    expect(client.status.value, WsStatus.closed);
    expect(sockets.length, connections);
  });

  test('one failing listener cannot stop another listener or its owned socket',
      () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    WebSocket? socket;
    server.listen((request) async {
      socket = await WebSocketTransformer.upgrade(request);
    });
    final client = WebSocketClient(
        name: 'listeners', url: 'ws://127.0.0.1:${server.port}');
    addTearDown(() async {
      await client.close();
      await socket?.close();
      await server.close(force: true);
    });
    await client.open(listener: (_) => throw StateError('bad view'));
    final result = client.sendAndWaitOnce<String>('get_state');
    await until(() => socket != null);
    socket!.add('healthy');
    expect(await result, 'healthy');
    expect(client.status.value, WsStatus.connected);
  });
}
