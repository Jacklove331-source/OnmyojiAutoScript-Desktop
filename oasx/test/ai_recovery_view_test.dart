import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:oasx/views/ai/ai_recovery_view.dart';

class HealthAdapter implements HttpClientAdapter {
  HealthAdapter(this.reply);
  final Future<ResponseBody> Function(RequestOptions, int) reply;
  final requests = <RequestOptions>[];
  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? stream,
      Future<void>? cancelFuture) {
    requests.add(options);
    return reply(options, requests.length);
  }

  @override
  void close({bool force = false}) {}
}

ResponseBody health(String config,
        {bool enabled = true, bool key = true, String mode = 'auto'}) =>
    ResponseBody.fromString(
        jsonEncode({
          'config': config,
          'enabled': enabled,
          'has_key': key,
          'mode': mode,
          'incidents': 13,
          'verified_recoveries': 0,
          'legacy_recoveries_need_review': 4,
          'pending_repairs': 2,
          'repair_requests': <dynamic>[],
          'recent_failures': <dynamic>[],
        }),
        200,
        headers: {
          'content-type': ['application/json']
        });

void main() {
  Widget view(Dio client, {String config = 'oas3'}) => MaterialApp(
      home: Scaffold(
          body: AiRecoveryView(
              server: 'http://localhost:22267',
              config: config,
              client: client)));
  Future<void> flush(WidgetTester tester) async {
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 10));
  }

  Future<void> dispose(WidgetTester tester) async {
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump();
  }

  testWidgets('reads the selected account without invoking a recovery',
      (tester) async {
    final adapter = HealthAdapter((_, __) async => health('oas3'));
    final client = Dio()..httpClientAdapter = adapter;
    await tester.pumpWidget(view(client));
    await flush(tester);
    expect(adapter.requests.single.method, 'GET');
    expect(adapter.requests.single.path, 'http://localhost:22267/ai/health');
    expect(adapter.requests.single.queryParameters, {'config': 'oas3'});
    expect(find.text('自动恢复已启用'), findsOneWidget);
    expect(find.text('另有 4 条旧恢复记录待复核'), findsOneWidget);
    await dispose(tester);
  });

  testWidgets('observe mode is not described as automatic game operations',
      (tester) async {
    final client = Dio()
      ..httpClientAdapter =
          HealthAdapter((_, __) async => health('oas3', mode: 'observe'));
    await tester.pumpWidget(view(client));
    await flush(tester);
    expect(find.text('观察模式'), findsOneWidget);
    expect(find.text('自动恢复已启用'), findsNothing);
    await dispose(tester);
  });

  testWidgets('disabled recovery and missing key remain distinct',
      (tester) async {
    final client = Dio()
      ..httpClientAdapter = HealthAdapter((_, i) async =>
          i == 1 ? health('oas3', enabled: false) : health('oas1', key: false));
    await tester.pumpWidget(view(client));
    await flush(tester);
    expect(find.text('自愈未启用'), findsOneWidget);
    await tester.pumpWidget(view(client, config: 'oas1'));
    await flush(tester);
    expect(find.text('等待配置凭据'), findsOneWidget);
    await dispose(tester);
  });

  testWidgets('unsupported status endpoint is never shown as enabled',
      (tester) async {
    final client = Dio()
      ..httpClientAdapter =
          HealthAdapter((_, __) async => ResponseBody.fromString('{}', 404));
    await tester.pumpWidget(view(client));
    await flush(tester);
    expect(find.text('状态未更新'), findsOneWidget);
    expect(find.text('自动恢复已启用'), findsNothing);
    expect(find.textContaining('服务端尚未提供自愈状态'), findsOneWidget);
    await dispose(tester);
  });

  testWidgets('rejects mismatched account data', (tester) async {
    final client = Dio()
      ..httpClientAdapter = HealthAdapter((_, __) async => health('oas1'));
    await tester.pumpWidget(view(client));
    await flush(tester);
    expect(find.text('状态未更新'), findsOneWidget);
    expect(find.text('自动恢复已启用'), findsNothing);
    await dispose(tester);
  });

  testWidgets('late account response cannot overwrite the selected account',
      (tester) async {
    final delayed = Completer<ResponseBody>();
    final client = Dio()
      ..httpClientAdapter = HealthAdapter((_, i) => i == 1
          ? delayed.future
          : Future.value(health('oas1', enabled: false)));
    await tester.pumpWidget(view(client));
    await flush(tester);
    await tester.pumpWidget(view(client, config: 'oas1'));
    await flush(tester);
    expect(find.text('自愈未启用'), findsOneWidget);
    delayed.complete(health('oas3'));
    await flush(tester);
    expect(find.text('自愈未启用'), findsOneWidget);
    expect(find.text('自动恢复已启用'), findsNothing);
    await dispose(tester);
  });
}
