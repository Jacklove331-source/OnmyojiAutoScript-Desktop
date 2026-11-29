import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get/get.dart';
import 'package:oasx/component/log/log_mixin.dart';
import 'package:oasx/component/log/log_widget.dart';

class LogController extends GetxController with LogMixin {}

void main() {
  testWidgets('closed pages retain logs without updating the visible list',
      (tester) async {
    Get.testMode = true;
    final controller = Get.put(LogController());
    addTearDown(() async => Get.reset());
    for (var i = 0; i < 500; i++) {
      controller.addLog('INFO hidden $i');
    }
    await tester.pump(const Duration(milliseconds: 200));
    expect(controller.logs, isEmpty);
    Widget view() => MaterialApp(
        home: Scaffold(body: LogWidget(controller: controller, title: 'Logs')));
    await tester.pumpWidget(view());
    await tester.pump();
    expect(controller.logs.length, 500);
    await tester.pumpWidget(const SizedBox.shrink());
    controller.addLog('ERROR retained while closed');
    await tester.pump(const Duration(milliseconds: 200));
    expect(controller.logs.length, 500);
    await tester.pumpWidget(view());
    await tester.pump();
    expect(controller.logs.last, contains('retained while closed'));
    controller.filterLogs(level: 'ERROR');
    await tester.pump();
    expect(controller.logs, ['ERROR retained while closed']);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
