// This is a basic Flutter widget test.
//
// To perform an interaction with a widget in your test, use the WidgetTester
// utility in the flutter_test package. For example, you can send tap and scroll
// gestures. You can also use WidgetTester to find child widgets in the widget
// tree, read text, and verify that the values of widget properties are correct.

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:oasx/main.dart';

void main() {
  testWidgets('Bootstrap failure remains readable and can be retried',
      (WidgetTester tester) async {
    var retries = 0;
    await tester.pumpWidget(BootstrapFailureApp(
        error: 'Storage unavailable', onRetry: () => retries++));
    expect(find.text('OASX 初始化失败'), findsOneWidget);
    expect(find.text('Storage unavailable'), findsOneWidget);
    await tester.tap(find.widgetWithText(ElevatedButton, '重试'));
    expect(retries, 1);
  });
}
