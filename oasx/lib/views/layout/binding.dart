import 'package:get/get.dart';
import 'package:oasx/service/script_service.dart';

import 'package:oasx/views/nav/view_nav.dart';
import 'package:oasx/views/args/args_view.dart';

class LayoutBinding extends Bindings {
  @override
  void dependencies() {
    Get.put<NavCtrl>(permanent: true, NavCtrl()); // 全局唯一的
    Get.lazyPut(fenix: true, () => ArgsController()); // 全局唯一的
    // 同步注册 ScriptService：桌面布局 initState 里立刻 Get.find<ScriptService>()
    // 也能拿到实例。原来用 Get.putAsync，实例要等异步 onInit（拉 /config_list + 建 WS）
    // 跑完才注册，首帧 Get.find 不到就抛异常 → 整个窗口白屏（2026-11-21 实测）。
    final ScriptService scripts = ScriptService();
    Get.put<ScriptService>(scripts, permanent: true);
    scripts.bootstrap(); // 列表与 WS 在后台补齐，失败只记日志，不再拖垮界面
  }
}
