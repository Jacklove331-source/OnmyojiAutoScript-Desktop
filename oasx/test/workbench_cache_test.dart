import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:oasx/views/workbench/workbench_view.dart';

class WorkbenchAdapter implements HttpClientAdapter {
  bool online = true;

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    if (!online) return ResponseBody.fromString('{"error":"离线"}', 503);
    final data = options.uri.path == '/workbench/overview'
        ? {'profile': {'id': 'p1', 'name': '甲服专属档案'}}
        : <String, dynamic>{};
    return ResponseBody.fromString(jsonEncode(data), 200);
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  testWidgets('offline cache is reused only on the same server', (tester) async {
    await tester.binding.setSurfaceSize(const Size(1300, 930));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final adapter = WorkbenchAdapter();
    final client = Dio()..httpClientAdapter = adapter;
    addTearDown(() => client.close(force: true));

    Future<void> open(String server) async {
      await tester.pumpWidget(MaterialApp(
        home: Scaffold(
          body: WorkbenchView(key: ValueKey(server), server: server, client: client),
        ),
      ));
      await tester.pumpAndSettle();
    }

    const first = 'http://localhost:19521';
    await open(first);
    expect(find.text('甲服专属档案'), findsWidgets);

    adapter.online = false;
    await tester.pumpWidget(const SizedBox());
    await open(first);
    expect(find.text('离线缓存'), findsOneWidget);
    expect(find.text('甲服专属档案'), findsWidgets);

    await open('http://localhost:19522');
    expect(find.text('未连接'), findsOneWidget);
    expect(find.text('甲服专属档案'), findsNothing);
  });
}
