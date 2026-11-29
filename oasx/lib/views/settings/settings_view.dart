import 'package:flutter/material.dart';
import 'package:get/get.dart';
import 'package:oasx/controller/settings.dart';
import 'package:oasx/service/locale_service.dart';
import 'package:oasx/service/theme_service.dart';
import 'package:oasx/service/server_profile_service.dart';
import 'package:oasx/core/network/server_profile.dart';
import 'package:styled_widget/styled_widget.dart';

import 'package:oasx/config/translation/i18n_content.dart';
import 'package:oasx/views/layout/appbar.dart';

class SettingsView extends StatelessWidget {
  const SettingsView({Key? key}) : super(key: key);

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: buildPlatformAppBar(context),
      body: SingleChildScrollView(
          child: <Widget>[
        const _ThemeWidget().paddingAll(5),
        const _LanguageWidget().paddingAll(5),
        const _ServerProfiles().paddingAll(5),
        killServerButton(),
        _exitButton(),
      ].toColumn().alignment(Alignment.center)),
    );
  }

  Widget _exitButton() {
    return TextButton(
            onPressed: () => {Get.offAllNamed('/login')},
            child: Text('Log out'.tr))
        .constrained(minWidth: 180);
  }

  Widget killServerButton() {
    return TextButton(
            onPressed: () => {
                  Get.defaultDialog(
                    title: I18n.are_you_sure_kill.tr,
                    onCancel: () => {},
                    onConfirm: () async =>
                        await Get.find<SettingsController>().killServer(),
                  )
                },
            child: Text(I18n.kill_oas_server.tr))
        .constrained(minWidth: 180);
  }
}

class _ServerProfiles extends StatelessWidget {
  const _ServerProfiles();
  @override
  Widget build(BuildContext context) {
    final service = Get.find<ServerProfileService>();
    return Card(child: Padding(padding: const EdgeInsets.all(16), child: Column(
      crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min,
      children: [
        Text('服务连接', style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: 8),
        Obx(() => DropdownButton<String>(isExpanded: true, value: service.selectedId.value,
          items: service.profiles.map((profile) => DropdownMenuItem(value: profile.id,
            child: Text('${profile.label} · ${profile.address}', overflow: TextOverflow.ellipsis))).toList(),
          onChanged: (id) { if (id != null) service.select(id); })),
        const Text('切换后重新连接所选服务，后台任务继续运行。'),
        TextButton.icon(icon: const Icon(Icons.add), label: const Text('保存其他服务地址'),
          onPressed: () => _add(context, service)),
      ],
    ))).constrained(maxWidth: 600);
  }

  Future<void> _add(BuildContext context, ServerProfileService service) async {
    final label = TextEditingController();
    final address = TextEditingController();
    final form = GlobalKey<FormState>();
    try {
      await showDialog<void>(context: context, builder: (context) => AlertDialog(
        title: const Text('保存服务地址'),
        content: Form(key: form, child: Column(mainAxisSize: MainAxisSize.min, children: [
          TextFormField(controller: label, decoration: const InputDecoration(labelText: '名称')),
          TextFormField(controller: address, decoration: const InputDecoration(labelText: '服务地址',
            hintText: 'http://127.0.0.1:22288'), validator: (value) {
              try { ServerProfile.normalize(value ?? '');
                return null;
              } on Object { return '请输入有效的HTTP或HTTPS服务地址'; }
            }),
        ])),
        actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('取消')),
          FilledButton(onPressed: () async {
            if (form.currentState?.validate() != true) return;
            try { await service.add(label.text, address.text); if (context.mounted) Navigator.pop(context); }
            on ArgumentError { Get.snackbar('连接提示', '请输入有效的HTTP或HTTPS服务地址'); }
          }, child: const Text('保存'))],
      ));
    } finally { label.dispose(); address.dispose(); }
  }
}

class _ThemeWidget extends StatelessWidget {
  const _ThemeWidget();

  @override
  Widget build(BuildContext context) {
    final themeService = Get.find<ThemeService>();

    return Obx(() {
      final isDark = themeService.isDarkMode;
      return <Widget>[
        Text(I18n.change_theme.tr).paddingOnly(bottom: 5),
        IconButton(
          onPressed: () => themeService.switchTheme(),
          icon: const Icon(Icons.light_mode),
          selectedIcon: const Icon(Icons.dark_mode),
          isSelected: isDark,
        )
      ].toColumn();
    });
  }
}

class _LanguageWidget extends StatelessWidget {
  const _LanguageWidget();

  @override
  Widget build(BuildContext context) {
    final localeService = Get.find<LocaleService>();

    return <Widget>[
      Text(I18n.change_language.tr).paddingOnly(bottom: 5),
      Obx(() {
        final isSelected = switch (localeService.language.value) {
          'zh-CN' => [true, false],
          'en-US' => [false, true],
          _ => [true, false],
        };
        return ToggleButtons(
          isSelected: isSelected,
          onPressed: (index) {
            if (index == 0) {
              localeService.switchLanguage('zh-CN');
            } else {
              localeService.switchLanguage('en-US');
            }
          },
          borderRadius: BorderRadius.circular(10),
          children: <Widget>[
            Text(I18n.zh_cn.tr).paddingOnly(left: 10, right: 10),
            Text(I18n.en_us.tr).paddingOnly(left: 10, right: 10),
          ],
        ).constrained(maxHeight: 40);
      })
    ].toColumn();
  }
}
