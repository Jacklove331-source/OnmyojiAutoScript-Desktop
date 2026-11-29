import 'package:get/get.dart';
import 'package:oasx/core/store/app_storage.dart';
import 'package:oasx/controller/settings.dart';
import 'package:oasx/service/locale_service.dart';
import 'package:oasx/service/theme_service.dart';
import 'package:oasx/service/websocket_service.dart';
import 'package:oasx/service/window_service.dart';
import 'package:oasx/utils/logger.dart';
import 'package:oasx/service/network_notice_service.dart';
import 'package:oasx/service/server_profile_service.dart';

class AppBootstrap {
  static Future<void> run() async {
    await initLogger();
    await AppStorage.initialize();
    if (!Get.isRegistered<SettingsController>()) {
      Get.put(SettingsController(), permanent: true);
    }
    await Get.find<SettingsController>().ready;
    if (!Get.isRegistered<ServerProfileService>()) {
      Get.put(ServerProfileService(), permanent: true);
      await Get.find<ServerProfileService>().restore();
    }
    if (!Get.isRegistered<LocaleService>()) {
      Get.put(LocaleService(), permanent: true);
    }
    await Get.find<LocaleService>().ready;
    if (!Get.isRegistered<ThemeService>()) {
      Get.put(ThemeService(), permanent: true);
    }
    if (!Get.isRegistered<WindowService>()) {
      Get.put(WindowService(), permanent: true);
    }
    await Get.find<WindowService>().ready;
    if (!Get.isRegistered<WebSocketService>()) {
      Get.put(WebSocketService(), permanent: true);
    }
    if (!Get.isRegistered<NetworkNoticeService>()) {
      Get.put(NetworkNoticeService(), permanent: true);
    }
  }
}
