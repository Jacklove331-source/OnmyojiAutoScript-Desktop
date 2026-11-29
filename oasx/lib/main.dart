import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:oasx/service/locale_service.dart';
import 'package:oasx/service/theme_service.dart';
import 'package:oasx/core/bootstrap/app_bootstrap.dart';
import 'package:responsive_builder/responsive_builder.dart';
import 'package:get/get.dart';

import 'package:oasx/views/routes.dart';
import 'package:oasx/config/theme.dart' show lightTheme, darkTheme;

void main() async {
  WidgetsFlutterBinding.ensureInitialized();
  try {
    await initService();
    runApp(const OASXApp());
  } on Object catch (error) {
    runApp(BootstrapFailureApp(error: '$error', onRetry: main));
  }
}

class BootstrapFailureApp extends StatelessWidget {
  final String error;
  final VoidCallback onRetry;
  const BootstrapFailureApp(
      {super.key, required this.error, required this.onRetry});

  @override
  Widget build(BuildContext context) => MaterialApp(
          home: Scaffold(
              body: Center(
        child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Text('OASX 初始化失败', style: TextStyle(fontSize: 24)),
                const SizedBox(height: 16),
                SelectableText(error),
                const SizedBox(height: 16),
                ElevatedButton(onPressed: onRetry, child: const Text('重试')),
              ],
            )),
      )));
}

class OASXApp extends StatelessWidget {
  const OASXApp({super.key});

  // This widget is the root of your application.
  @override
  Widget build(BuildContext context) {
    final localeService = Get.find<LocaleService>();

    final ThemeService themeService = Get.find<ThemeService>();
    return ResponsiveApp(builder: (context) {
      return Obx(() => GetMaterialApp(
            themeMode:
                themeService.isDarkMode ? ThemeMode.dark : ThemeMode.light,
            // useInheritedMediaQuery: true,
            debugShowCheckedModeBanner: false,
            // locale: DevicePreview.locale(context),
            // release 下不套 DevicePreview 的 appBuilder（见 main()）
            scrollBehavior: GlobalBehavior(),
            translations: localeService.messages,
            locale: localeService.currentLocale,
            fallbackLocale: localeService.fallbackLocale, //语言选择无效时，备用语言
            title: 'OASX',
            initialRoute: Routes.initial,
            getPages: Routes.routes,
            theme: lightTheme,
            darkTheme: darkTheme,
          ));
    });
  }
}

class GlobalBehavior extends MaterialScrollBehavior {
  @override
  Set<PointerDeviceKind> get dragDevices => {
        PointerDeviceKind.touch,
        PointerDeviceKind.mouse,
        // etc.
      };
}

Future<void> initService() async {
  await AppBootstrap.run();
}
