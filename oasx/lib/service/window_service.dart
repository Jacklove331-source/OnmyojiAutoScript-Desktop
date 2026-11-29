import 'dart:async';
import 'package:flutter/material.dart';
import 'package:get/get.dart';

import 'package:oasx/core/store/app_storage.dart';
import 'package:oasx/utils/platform_utils.dart';
import 'package:window_manager/window_manager.dart';

class WindowService extends GetxService with WindowListener {
  Future<void>? _ready;
  Future<void> get ready => _ready ??= _initialize();
  // ignore: unused_field
  final _storage = AppStorage.instance;

  @override
  void onInit() {
    ready.catchError(
        (Object error) => printError(info: 'Window initialization: $error'));
    super.onInit();
  }

  Future<void> _initialize() async {
    if (PlatformUtils.isDesktop) {
      await windowManager.ensureInitialized();
      WindowOptions windowOptions = const WindowOptions(
        title: AppStorage.container == 'GetStorage'
            ? 'OASX'
            : 'OASX Runtime 2 测试版',
        size: Size(1200, 800),
        center: true,
        backgroundColor: Colors.transparent,
        skipTaskbar: false,
        titleBarStyle: TitleBarStyle.hidden,
      );
      await windowManager.waitUntilReadyToShow(windowOptions, () async {
        await windowManager.show();
        await windowManager.focus();
      });
      windowManager.addListener(this);
    }
  }

  @override
  void onClose() {
    if (PlatformUtils.isDesktop) windowManager.removeListener(this);
    super.onClose();
  }
}
