import 'dart:async';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:oasx/views/live/live_monitor.dart';

class FramesAdapter implements HttpClientAdapter {
  FramesAdapter(this.reply);
  final Future<ResponseBody> Function(RequestOptions, int) reply;
  final List<RequestOptions> requests = [];
  bool closed = false;

  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? stream,
      Future<void>? cancelFuture) {
    requests.add(options);
    return reply(options, requests.length);
  }

  @override
  void close({bool force = false}) => closed = true;
}

void main() {
  final red = File('test/fixtures/frame-red.jpg').readAsBytesSync();
  final blue = File('test/fixtures/frame-blue.jpg').readAsBytesSync();

  ResponseBody jpeg(Uint8List bytes, {String etag = 'red', int age = 0}) =>
      ResponseBody.fromBytes(bytes, 200, headers: {
        'content-type': ['image/jpeg'],
        'etag': [etag],
        'last-modified': ['Wed, 11 Nov 2026 14:00:00 GMT'],
        'date': [
          'Wed, 11 Nov 2026 14:00:${age.toString().padLeft(2, '0')} GMT'
        ],
      });

  Widget monitor(Dio dio, {String config = 'oas3', bool? running}) =>
      MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: SizedBox(
              width: 760,
              child: LiveMonitor(
                key: const ValueKey('monitor-under-test'),
                server: 'http://127.0.0.1:22267/',
                config: config,
                taskRunning: running,
                client: dio,
              ),
            ),
          ),
        ),
      );

  Future<void> flush(WidgetTester tester) async {
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 10));
  }

  Future<void> dispose(WidgetTester tester) async {
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump();
  }

  test('parses server RFC 1123 dates and rejects malformed headers', () {
    expect(parseMonitorDate('Wed, 11 Nov 2026 14:00:00 GMT'),
        DateTime.utc(2026, 11, 11, 14));
    expect(parseMonitorDate('broken date'), isNull);
    expect(parseMonitorDate(null), isNull);
  });

  testWidgets('requests the selected account and encodes its URL',
      (tester) async {
    final adapter = FramesAdapter((_, __) async => jpeg(red));
    final dio = Dio()..httpClientAdapter = adapter;
    await tester.pumpWidget(monitor(dio, config: 'oas 3/alt'));
    await flush(tester);
    expect(adapter.requests.single.path,
        'http://127.0.0.1:22267/oas%203%2Falt/frame');
    expect(find.text('oas 3/alt'), findsOneWidget);
    expect(find.text('画面更新中'), findsOneWidget);
    await dispose(tester);
  });

  testWidgets('old server frames are visibly stale', (tester) async {
    final adapter = FramesAdapter((_, __) async => jpeg(red, age: 12));
    final dio = Dio()..httpClientAdapter = adapter;
    await tester.pumpWidget(monitor(dio));
    await flush(tester);
    expect(find.text('画面停更'), findsOneWidget);
    expect(find.text('画面更新中'), findsNothing);
    await dispose(tester);
  });

  testWidgets('stopped task clearly labels the last frame', (tester) async {
    final adapter = FramesAdapter((_, __) async => jpeg(red));
    final dio = Dio()..httpClientAdapter = adapter;
    await tester.pumpWidget(monitor(dio, running: false));
    await flush(tester);
    expect(find.text('最后画面'), findsOneWidget);
    expect(find.text('画面更新中'), findsNothing);
    await dispose(tester);
  });

  testWidgets('switching account ignores a delayed previous-account frame',
      (tester) async {
    final previous = Completer<ResponseBody>();
    final adapter = FramesAdapter((_, count) =>
        count == 1 ? previous.future : Future.value(jpeg(blue, etag: 'blue')));
    final dio = Dio()..httpClientAdapter = adapter;
    await tester.pumpWidget(monitor(dio, config: 'oas1'));
    await flush(tester);
    await tester.pumpWidget(monitor(dio, config: 'oas3'));
    await flush(tester);
    previous.complete(jpeg(red));
    await flush(tester);
    final provider =
        tester.widget<Image>(find.byType(Image).first).image as MemoryImage;
    expect(provider.bytes, orderedEquals(blue));
    expect(adapter.requests.last.path, endsWith('/oas3/frame'));
    await dispose(tester);
  });

  testWidgets('connection failure retries and recovers', (tester) async {
    final adapter = FramesAdapter((options, count) async {
      if (count == 1) {
        throw DioException(
            requestOptions: options, type: DioExceptionType.connectionTimeout);
      }
      return jpeg(red);
    });
    final dio = Dio()..httpClientAdapter = adapter;
    await tester.pumpWidget(monitor(dio));
    await flush(tester);
    expect(find.text('连接中断'), findsOneWidget);
    await tester.pump(const Duration(seconds: 1));
    await flush(tester);
    expect(find.text('画面更新中'), findsOneWidget);
    expect(adapter.requests.length, 2);
    await dispose(tester);
  });

  testWidgets(
      'pause stops polling and dispose keeps an injected client owned by caller',
      (tester) async {
    final adapter = FramesAdapter((_, __) async => jpeg(red));
    final dio = Dio()..httpClientAdapter = adapter;
    await tester.pumpWidget(monitor(dio));
    await flush(tester);
    await tester.tap(find.text('暂停预览'));
    await tester.pump(const Duration(seconds: 2));
    expect(adapter.requests.length, 1);
    expect(find.text('预览已暂停'), findsOneWidget);
    await dispose(tester);
    expect(adapter.closed, isFalse);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      '404 after a valid frame must not label the old frame as updating',
      (tester) async {
    final adapter = FramesAdapter((_, count) async =>
        count == 1 ? jpeg(red) : ResponseBody.fromBytes([], 404));
    final dio = Dio()..httpClientAdapter = adapter;
    await tester.pumpWidget(monitor(dio));
    await flush(tester);
    await tester.pump(const Duration(milliseconds: 210));
    await flush(tester);
    expect(adapter.requests.length, 2);
    expect(find.text('画面更新中'), findsNothing);
    await dispose(tester);
  });

  testWidgets(
      'pause freezes the displayed frame even if an old request completes',
      (tester) async {
    final inFlight = Completer<ResponseBody>();
    final adapter = FramesAdapter(
        (_, count) => count == 1 ? Future.value(jpeg(red)) : inFlight.future);
    final dio = Dio()..httpClientAdapter = adapter;
    await tester.pumpWidget(monitor(dio));
    await flush(tester);
    await tester.pump(const Duration(milliseconds: 210));
    await flush(tester);
    await tester.tap(find.text('暂停预览'));
    await tester.pump();
    inFlight.complete(jpeg(blue, etag: 'blue'));
    await flush(tester);
    final provider =
        tester.widget<Image>(find.byType(Image).first).image as MemoryImage;
    expect(provider.bytes, orderedEquals(red));
    await dispose(tester);
  });

  testWidgets('resume starts a fresh request after canceling an in-flight one',
      (tester) async {
    final canceled = Completer<ResponseBody>();
    final adapter = FramesAdapter((_, count) => count == 1
        ? Future.value(jpeg(red))
        : count == 2
            ? canceled.future
            : Future.value(jpeg(blue, etag: 'new-blue')));
    final dio = Dio()..httpClientAdapter = adapter;
    await tester.pumpWidget(monitor(dio));
    await flush(tester);
    await tester.pump(const Duration(milliseconds: 210));
    await flush(tester);
    await tester.tap(find.text('暂停预览'));
    await tester.pump();
    await tester.tap(find.text('继续预览'));
    await flush(tester);
    expect(adapter.requests.length, 3);
    final provider =
        tester.widget<Image>(find.byType(Image).first).image as MemoryImage;
    expect(provider.bytes, orderedEquals(blue));
    canceled.complete(jpeg(red));
    await flush(tester);
    expect(tester.takeException(), isNull);
    await dispose(tester);
  });

  testWidgets('a frame finishing after disposal cannot update the old widget',
      (tester) async {
    final inFlight = Completer<ResponseBody>();
    final adapter = FramesAdapter((_, __) => inFlight.future);
    final dio = Dio()..httpClientAdapter = adapter;
    await tester.pumpWidget(monitor(dio));
    await flush(tester);
    await dispose(tester);
    inFlight.complete(jpeg(red));
    await flush(tester);
    expect(adapter.requests.length, 1);
    expect(tester.takeException(), isNull);
  });
}
