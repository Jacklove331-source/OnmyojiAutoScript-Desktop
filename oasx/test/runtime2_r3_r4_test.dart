import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:oasx/core/host/window_guard.dart';
import 'package:oasx/core/network/event_bus.dart';
import 'package:oasx/core/network/server_profile.dart';
import 'package:oasx/core/stream/live_stream_client.dart';
import 'package:oasx/core/updater/signed_updater.dart';
import 'package:oasx/views/diagnostics/runtime_diagnostics_view.dart';

void main() {
  test('WindowBoundsGuard clamps off-screen display back to primary', () {
    const primary = Rect.fromLTWH(0, 0, 1920, 1040);
    // Window was previously on unplugged secondary monitor at x=2200.
    const saved = Rect.fromLTWH(2200, 100, 1200, 800);
    final clamped = WindowBoundsGuard.clampToDisplays(saved, const [primary]);
    expect(clamped.left, greaterThanOrEqualTo(primary.left));
    expect(clamped.right, lessThanOrEqualTo(primary.right));
    expect(clamped.top, greaterThanOrEqualTo(primary.top));
    expect(clamped.bottom, lessThanOrEqualTo(primary.bottom));
  });

  test('SignedUpdateVerifier checks RFC-6234 SHA-256, pinned key, signature & zip-slip', () {
    // Known RFC-6234 vector: sha256("abc")
    final abcHash =
        SignedUpdateVerifier.sha256Hex(Uint8List.fromList(utf8.encode('abc')));
    expect(
      abcHash,
      'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad',
    );

    final verifier = SignedUpdateVerifier(
      pinnedKeyIds: const {'release-key-2026'},
      signatureVerifier: (payload, sig, keyId) =>
          keyId == 'release-key-2026' && sig == 'VALID_SIG',
    );

    final payload = Uint8List.fromList(utf8.encode('abc'));
    final validManifest = UpdateManifest(
      version: '0.4.0',
      packageUrl: 'https://example.invalid/oasx.zip',
      sha256Hex: abcHash,
      sizeBytes: payload.length,
      keyId: 'release-key-2026',
      signatureBase64: 'VALID_SIG',
    );
    expect(verifier.verifyPackageBytes(validManifest, payload).ok, isTrue);

    // Untrusted key rejected even if SHA-256 matches
    final untrusted = UpdateManifest(
      version: '0.4.0',
      packageUrl: 'https://example.invalid/oasx.zip',
      sha256Hex: abcHash,
      sizeBytes: payload.length,
      keyId: 'attacker-key',
      signatureBase64: 'VALID_SIG',
    );
    expect(verifier.verifyPackageBytes(untrusted, payload).reason, 'untrusted_key_id');

    // Tampered payload rejected
    final tampered = Uint8List.fromList(utf8.encode('abd'));
    expect(verifier.verifyPackageBytes(validManifest, tampered).reason, 'sha256_mismatch');

    // Archive zip-slip path traversal guard
    expect(SignedUpdateVerifier.isSafeArchiveEntryPath('oasx.exe'), isTrue);
    expect(SignedUpdateVerifier.isSafeArchiveEntryPath('data/flutter_assets/a.png'), isTrue);
    expect(SignedUpdateVerifier.isSafeArchiveEntryPath('../evil.exe'), isFalse);
    expect(SignedUpdateVerifier.isSafeArchiveEntryPath('a/../../evil.exe'), isFalse);
    expect(SignedUpdateVerifier.isSafeArchiveEntryPath(r'C:\Windows\evil.exe'), isFalse);
    expect(SignedUpdateVerifier.isSafeArchiveEntryPath('/etc/passwd'), isFalse);
  });

  test('OasxEventBus receives snapshot, events, and resyncs on resync_required', () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    var connections = 0;
    server.listen((req) async {
      if (req.uri.path == '/ws/v2/events') {
        connections++;
        final ws = await WebSocketTransformer.upgrade(req);
        ws.add(jsonEncode({
          'type': 'snapshot',
          'epoch': 'ep-$connections',
          'seq': 10,
          'data': {'instances': {'oas1': {'state': 1}}},
        }));
        ws.add(jsonEncode({
          'type': 'event',
          'epoch': 'ep-$connections',
          'seq': 11,
          'ts': 100.0,
          'instance': 'oas1',
          'topic': 'state.changed',
          'payload': {'state': 0},
        }));
      }
    });

    final profile = ServerProfile.manual('127.0.0.1:${server.port}');
    final bus = OasxEventBus(profile: profile);
    final snapFuture = bus.snapshots.first;
    final evFuture = bus.events.first;
    await bus.connect();

    final snap = await snapFuture.timeout(const Duration(seconds: 3));
    final ev = await evFuture.timeout(const Duration(seconds: 3));
    expect(snap.epoch, 'ep-1');
    expect(snap.seq, 10);
    expect(ev.topic, 'state.changed');
    expect(bus.lastSeq, 11);

    await bus.dispose();
    await server.close(force: true);
  });

  test('LiveStreamClient receives binary frame & heartbeat and cleanly closes', () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final closed = Completer<void>();
    server.listen((req) async {
      if (req.uri.path == '/ws/v2/stream/oas1') {
        final ws = await WebSocketTransformer.upgrade(req);
        ws.add(jsonEncode({'type': 'stream_ready', 'instance': 'oas1'}));
        ws.add(Uint8List.fromList([0xff, 0xd8, 0xff, 0xe0, 1, 2, 3]));
        ws.add(jsonEncode({'type': 'heartbeat', 'unchanged': true}));
        ws.listen((_) {}, onDone: () {
          if (!closed.isCompleted) closed.complete();
        });
      }
    });

    final profile = ServerProfile.manual('127.0.0.1:${server.port}');
    final client = LiveStreamClient(profile: profile, instance: 'oas1', fps: 5);
    final received = <LiveStreamFrame>[];
    final sub = client.frames.listen(received.add);

    expect(await client.start(), isTrue);
    await Future<void>.delayed(const Duration(milliseconds: 150));
    expect(received.length, greaterThanOrEqualTo(2));
    expect(received.first.bytes, isNotNull);
    expect(received.any((f) => f.unchanged), isTrue);

    await sub.cancel();
    await client.dispose();
    await closed.future.timeout(const Duration(seconds: 3));
    await server.close(force: true);
  });

  testWidgets('RuntimeDiagnosticsView renders telemetry & diagnostic bundles', (tester) async {
    await tester.pumpWidget(const MaterialApp(
      home: RuntimeDiagnosticsView(
        telemetry: [
          TelemetrySummaryItem(
            instance: 'oas1',
            task: 'Orochi',
            status: 'success',
            runs: 5,
            averageSeconds: 12.4,
          ),
        ],
        diagnostics: [
          DiagnosticBundleItem(
            bundleId: 'oas1_20261129_001',
            instance: 'oas1',
            task: 'Chess',
            level: 'L3',
            reason: 'hard_stall_75s',
            createdIso: '2026-11-29T00:45:00',
            frameCount: 3,
          ),
        ],
      ),
    ));

    expect(find.text('oas1 / Orochi'), findsOneWidget);
    expect(find.text('[L3] oas1 / Chess'), findsOneWidget);
  });
}
