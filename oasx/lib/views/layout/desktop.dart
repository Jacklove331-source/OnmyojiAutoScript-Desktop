import 'package:flutter/material.dart';
import 'package:get/get.dart';
import 'package:get_storage/get_storage.dart';
import 'package:oasx/api/api_client.dart';
import 'package:oasx/component/log/log_widget.dart';
import 'package:oasx/component/oas_panel.dart';
import 'package:oasx/config/theme.dart';
import 'package:oasx/model/script_model.dart';
import 'package:oasx/service/script_service.dart';
import 'package:oasx/service/theme_service.dart';
import 'package:oasx/views/args/args_view.dart';
import 'package:oasx/views/ai/ai_recovery_view.dart';
import 'package:oasx/views/calendar/task_calendar_view.dart';
import 'package:oasx/views/home/tool_view.dart';
import 'package:oasx/views/home/updater_view.dart';
import 'package:oasx/views/live/live_monitor.dart';
import 'package:oasx/views/layout/overview_assets.dart';
import 'package:oasx/views/workbench/paz_catalog_view.dart';
import 'package:oasx/views/nav/view_nav.dart';
import 'package:oasx/views/overview/overview_view.dart';
import 'package:url_launcher/url_launcher.dart';
import 'package:window_manager/window_manager.dart';

enum _DesktopPage {
  overview,
  tasks,
  calendar,
  monitor,
  logs,
  aiRecovery,
  tools
}

class DesktopLayoutView extends StatefulWidget {
  const DesktopLayoutView({super.key});

  @override
  State<DesktopLayoutView> createState() => _DesktopLayoutViewState();
}

class _DesktopLayoutViewState extends State<DesktopLayoutView> {
  final _storage = GetStorage();
  late final NavCtrl _nav;
  late final ScriptService _scripts;
  Worker? _accountsWorker;
  _DesktopPage _page = _DesktopPage.overview;

  @override
  void initState() {
    super.initState();
    _nav = Get.find<NavCtrl>();
    _scripts = Get.find<ScriptService>();
    _accountsWorker = everAll([_nav.navNameList, _scripts.scriptModelMap],
        (_) => _chooseInitialAccount());
    WidgetsBinding.instance
        .addPostFrameCallback((_) => _chooseInitialAccount());
  }

  void _chooseInitialAccount() {
    if (!mounted || _nav.selectedScript.value != 'Home') return;
    final accounts = _nav.navNameList
        .where(
            (name) => name != 'Home' && _scripts.findScriptModel(name) != null)
        .toList();
    if (accounts.isEmpty) return;
    final previous = _storage.read<String>('desktop_selected_config');
    _selectAccount(accounts.contains(previous) ? previous! : accounts.first);
  }

  void _selectAccount(String name) {
    final index = _nav.navNameList.indexOf(name);
    if (index < 0 || _scripts.findScriptModel(name) == null) return;
    _nav.switchScript(index);
    _storage.write('desktop_selected_config', name);
  }

  String get _server {
    final address = ApiClient().address.trim();
    return address.startsWith(RegExp(r'https?://'))
        ? address
        : 'http://$address';
  }

  void _open(_DesktopPage page) {
    setState(() => _page = page);
    if (page == _DesktopPage.overview) _nav.switchContent('Overview');
  }

  void _configure(String task) {
    _nav.switchContent(task);
    setState(() => _page = _DesktopPage.tasks);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: const PreferredSize(
        preferredSize: const Size.fromHeight(48),
        child: WindowCaption(
          brightness: Brightness.dark,
          backgroundColor: const Color(0xff22282e),
          title: const Padding(
            padding: EdgeInsets.only(left: 18),
            child: Row(children: [
              Text('OASX',
                  style: TextStyle(
                      fontFamily: 'Georgia',
                      fontStyle: FontStyle.italic,
                      fontSize: 26,
                      letterSpacing: 3,
                      color: Color(0xffe3c79b))),
              SizedBox(width: 18),
              Text('阴阳师自动化助手',
                  style: TextStyle(
                      fontFamily: 'KaiTi',
                      fontSize: 16,
                      letterSpacing: 2,
                      color: Color(0xffe3c79b))),
            ]),
          ),
        ),
      ),
      body: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        SizedBox(width: 184, child: _sidebar()),
        Expanded(child: OasPaper(child: Obx(() {
          final name = _nav.selectedScript.value;
          final model = _scripts.findScriptModel(name);
          final menu = _nav.selectedMenu.value;
          final page = _page == _DesktopPage.overview &&
                  menu != 'Overview' &&
                  menu != 'Home'
              ? _DesktopPage.tasks
              : _page;
          return Padding(
            padding: const EdgeInsets.fromLTRB(20, 18, 20, 14),
            child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  _header(page, name, model),
                  const SizedBox(height: 16),
                  Expanded(
                      child: model == null
                          ? _emptyAccount()
                          : _pageBody(page, name, model)),
                ]),
          );
        }))),
      ]),
    );
  }

  Widget _sidebar() {
    const gold = Color(0xffd9bd91);
    return ColoredBox(
      color: const Color(0xff22282e),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const Padding(
          padding: EdgeInsets.fromLTRB(20, 23, 20, 10),
          child: Text('账号',
              style: TextStyle(fontFamily: 'KaiTi', color: gold, fontSize: 17)),
        ),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 14),
          child: Obx(() {
            final names =
                _nav.navNameList.where((name) => name != 'Home').toList();
            final selected = _nav.selectedScript.value;
            return DropdownButtonFormField<String>(
              value: names.contains(selected) ? selected : null,
              dropdownColor: const Color(0xff30363d),
              style: const TextStyle(color: Color(0xfff4e7d0), fontSize: 15),
              iconEnabledColor: gold,
              decoration: InputDecoration(
                prefixIcon:
                    const Icon(Icons.person_outline, color: gold, size: 20),
                filled: true,
                fillColor: const Color(0xff2b3035),
                contentPadding:
                    const EdgeInsets.symmetric(horizontal: 10, vertical: 9),
                enabledBorder: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(8),
                    borderSide: const BorderSide(color: Color(0xff6d604d))),
              ),
              hint: const Text('选择账号', style: TextStyle(color: gold)),
              items: names
                  .map((name) =>
                      DropdownMenuItem(value: name, child: Text(name)))
                  .toList(),
              onChanged: (name) {
                if (name != null) _selectAccount(name);
              },
            );
          }),
        ),
        const SizedBox(height: 24),
        Expanded(
            child: SingleChildScrollView(
                child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
              _navButton('托管总览', Icons.temple_buddhist_outlined,
                  _DesktopPage.overview),
              _navButton(
                  '任务配置', Icons.receipt_long_outlined, _DesktopPage.tasks),
              _navButton(
                  '日程表', Icons.calendar_month_outlined, _DesktopPage.calendar),
              _navButton(
                  '实时监控', Icons.desktop_windows_outlined, _DesktopPage.monitor),
              _navButton('运行记录', Icons.assignment_outlined, _DesktopPage.logs),
              _navButton('AI 自愈', Icons.health_and_safety_outlined,
                  _DesktopPage.aiRecovery),
              _navButton('工具', Icons.handyman_outlined, _DesktopPage.tools),
              Padding(
                padding: const EdgeInsets.fromLTRB(10, 2, 10, 2),
                child: TextButton.icon(
                  onPressed: () => Get.toNamed('/settings'),
                  icon: const Icon(Icons.settings_outlined, size: 21),
                  label: const Align(
                      alignment: Alignment.centerLeft, child: Text('设置')),
                  style: TextButton.styleFrom(
                      foregroundColor: gold,
                      minimumSize: const Size.fromHeight(47),
                      padding: const EdgeInsets.symmetric(horizontal: 16)),
                ),
              ),
            ]))),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 14),
          child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
            IconButton(
                tooltip: '添加账号配置',
                color: gold,
                iconSize: 19,
                onPressed: () => const Nav().addButton(context),
                icon: const Icon(Icons.person_add_alt_outlined)),
            IconButton(
                tooltip: '切换日间 / 夜间',
                color: gold,
                iconSize: 19,
                onPressed: () => Get.find<ThemeService>().switchTheme(),
                icon: const Icon(Icons.contrast)),
            PopupMenuButton<String>(
              tooltip: '账号管理',
              color: const Color(0xff30363d),
              icon: const Icon(Icons.more_horiz, color: gold),
              itemBuilder: (context) => [
                const PopupMenuItem(
                    value: 'rename',
                    child: Text('重命名账号', style: TextStyle(color: gold))),
                const PopupMenuItem(
                    value: 'delete',
                    child: Text('删除账号配置', style: TextStyle(color: gold))),
                const PopupMenuItem(
                    value: 'update',
                    child: Text('检查更新', style: TextStyle(color: gold))),
              ],
              onSelected: (action) {
                if (action == 'rename') {
                  const Nav().showRenameDialog(_nav.selectedScript.value);
                } else if (action == 'delete') {
                  const Nav().showDeleteDialog(_nav.selectedScript.value);
                } else {
                  showDialog<void>(
                      context: context,
                      builder: (_) => const Dialog(
                          child: SizedBox(
                              width: 620, height: 500, child: UpdaterView())));
                }
              },
            ),
          ]),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(14, 8, 14, 16),
          child: DecoratedBox(
            decoration: BoxDecoration(
                border: Border.all(color: const Color(0xff6d604d)),
                borderRadius: BorderRadius.circular(30)),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 9),
              child:
                  Row(mainAxisAlignment: MainAxisAlignment.center, children: [
                const Icon(Icons.hub_outlined, color: gold, size: 15),
                const SizedBox(width: 7),
                Flexible(
                    child: Text('已选择服务端',
                        style: TextStyle(color: gold, fontSize: 12))),
              ]),
            ),
          ),
        ),
      ]),
    );
  }

  Widget _navButton(String label, IconData icon, _DesktopPage page) {
    final selected = _page == page;
    return Padding(
      padding: const EdgeInsets.fromLTRB(8, 2, 8, 2),
      child: TextButton.icon(
        onPressed: () => _open(page),
        icon: Icon(icon, size: 22),
        label: Align(
            alignment: Alignment.centerLeft,
            child: Text(label,
                style: const TextStyle(
                    fontFamily: 'KaiTi', fontSize: 19, letterSpacing: 1))),
        style: TextButton.styleFrom(
          foregroundColor: const Color(0xffead9bb),
          backgroundColor:
              selected ? const Color(0xff9d382d) : Colors.transparent,
          minimumSize: const Size.fromHeight(48),
          padding: const EdgeInsets.symmetric(horizontal: 15),
          side: selected
              ? const BorderSide(color: Color(0xffbf9765))
              : BorderSide.none,
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(5)),
        ),
      ),
    );
  }

  Widget _header(_DesktopPage page, String name, ScriptModel? model) {
    final tone = OasTone.of(context);
    const titles = {
      _DesktopPage.overview: '托管总览',
      _DesktopPage.tasks: '任务配置',
      _DesktopPage.calendar: '日程表',
      _DesktopPage.monitor: '实时监控',
      _DesktopPage.logs: '运行记录',
      _DesktopPage.aiRecovery: 'AI 自愈',
      _DesktopPage.tools: '工具',
    };
    return Row(children: [
      Expanded(
          child: Wrap(
              spacing: 18,
              runSpacing: 5,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
            Text(titles[page]!,
                style: TextStyle(
                    fontFamily: 'KaiTi',
                    fontWeight: FontWeight.w700,
                    fontSize: 29,
                    color: tone.ink)),
            if (model != null)
              Text(
                  '$name · ${model.state.value != ScriptState.running || model.runningTask.value.taskName.isEmpty ? _stateLabel(model.state.value) : model.runningTask.value.taskName.tr}',
                  style: TextStyle(color: tone.inkSoft, fontSize: 14)),
          ])),
      if (model != null && page == _DesktopPage.overview) ...[
        AiRecoveryView(
            server: _server,
            config: name,
            compact: true,
            onOpen: () => _open(_DesktopPage.aiRecovery)),
        const SizedBox(width: 12),
      ],
      if (model != null)
        FilledButton.icon(
          onPressed: () => _toggleScript(name, model),
          icon: Icon(
              model.state.value == ScriptState.running
                  ? Icons.stop
                  : Icons.play_arrow,
              size: 17),
          label:
              Text(model.state.value == ScriptState.running ? '停止托管' : '开始托管'),
          style: FilledButton.styleFrom(
              backgroundColor: tone.vermilion,
              foregroundColor: Colors.white,
              padding:
                  const EdgeInsets.symmetric(horizontal: 18, vertical: 15)),
        ),
    ]);
  }

  Future<void> _toggleScript(String name, ScriptModel model) async {
    if (model.state.value == ScriptState.running) {
      final stop = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: Text('停止 $name 托管？'),
          content: const Text('停止后可以重新启动该账号的任务。'),
          actions: [
            TextButton(
                onPressed: () => Navigator.pop(context, false),
                child: const Text('继续运行')),
            FilledButton(
                onPressed: () => Navigator.pop(context, true),
                child: const Text('停止托管')),
          ],
        ),
      );
      if (stop == true) await _scripts.stopScript(name);
    } else {
      await _scripts.startScript(name);
    }
  }

  Widget _emptyAccount() => const Center(child: Text('正在读取账号配置…'));

  Widget _pageBody(_DesktopPage page, String name, ScriptModel model) {
    final controller = Get.find<OverviewController>(tag: name);
    switch (page) {
      case _DesktopPage.overview:
        return SingleChildScrollView(
          child: Column(children: [
            LayoutBuilder(builder: (context, constraints) {
              final monitor = LiveMonitor(
                  key: ValueKey('overview-$name'),
                  server: _server,
                  config: name,
                  taskRunning: model.state.value == ScriptState.running);
              final queue = _taskColumn(model);
              if (constraints.maxWidth < 790) {
                return Column(
                    children: [monitor, const SizedBox(height: 14), queue]);
              }
              return Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(child: monitor),
                    const SizedBox(width: 14),
                    SizedBox(width: 245, child: queue),
                  ]);
            }),
            const SizedBox(height: 14),
            OverviewAssets(server: _server, config: name),
            const SizedBox(height: 14),
            _recentEvents(controller),
          ]),
        );
      case _DesktopPage.tasks:
        return Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          const TreeMenuView(),
          const SizedBox(width: 14),
          Expanded(
              child: _nav.selectedMenu.value == 'Overview'
                  ? const Center(child: Text('从左侧目录选择要配置的任务'))
                  : const Args()),
        ]);
      case _DesktopPage.monitor:
        return SingleChildScrollView(
            child: LiveMonitor(
                key: ValueKey('monitor-$name'),
                server: _server,
                config: name,
                taskRunning: model.state.value == ScriptState.running));
      case _DesktopPage.calendar:
        return TaskCalendarView(
            server: _server, config: name, onConfigure: _configure);
      case _DesktopPage.logs:
        return LogWidget(
            key: ValueKey('logs-$name'),
            controller: controller,
            title: '$name · 运行记录',
            enableCollapse: false);
      case _DesktopPage.aiRecovery:
        return AiRecoveryView(server: _server, config: name);
      case _DesktopPage.tools:
        return SingleChildScrollView(
            child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
              OasPanel(
                  title: '素材标注',
                  icon: Icons.crop,
                  child: Row(children: [
                    const Expanded(child: Text('查看截图、裁剪素材并验证识别规则')),
                    OutlinedButton(
                        onPressed: () => launchUrl(
                            Uri.parse('$_server/tool/annotator'),
                            mode: LaunchMode.externalApplication),
                        child: const Text('打开标注器')),
                  ])),
              const SizedBox(height: 14),
              const ToolView(),
            ]));
    }
  }

  Widget _taskColumn(ScriptModel model) {
    final tone = OasTone.of(context);
    final running = model.runningTask.value;
    final queue =
        [...model.pendingTaskList, ...model.waitingTaskList].take(4).toList();
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      OasPanel(
          title: '当前任务',
          icon: Icons.layers_outlined,
          child:
              Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const SizedBox(height: 6),
            Text(
                model.state.value == ScriptState.running &&
                        running.taskName.isNotEmpty
                    ? running.taskName.tr
                    : '当前待机',
                style: TextStyle(
                    fontFamily: 'KaiTi',
                    fontSize: 25,
                    fontWeight: FontWeight.w600,
                    color: tone.ink)),
            const SizedBox(height: 12),
            Text(_stateLabel(model.state.value),
                style: TextStyle(
                    color: model.state.value == ScriptState.running
                        ? tone.jade
                        : tone.inkDim)),
            if (model.state.value == ScriptState.running &&
                running.taskName.isNotEmpty)
              TextButton(
                  onPressed: () => _configure(running.taskName),
                  child: const Text('查看任务设置')),
            const SizedBox(height: 6),
          ])),
      const SizedBox(height: 14),
      OasPanel(
          title: '接下来',
          icon: Icons.format_list_bulleted,
          trailing: TextButton(
              onPressed: () => _open(_DesktopPage.tasks),
              child: const Text('全部任务')),
          child: queue.isEmpty
              ? Padding(
                  padding: const EdgeInsets.symmetric(vertical: 16),
                  child: Text('暂无排队任务', style: TextStyle(color: tone.inkDim)))
              : Column(
                  children: queue
                      .map((task) => InkWell(
                            onTap: () => _configure(task.taskName),
                            child: Padding(
                              padding: const EdgeInsets.symmetric(vertical: 8),
                              child: Row(children: [
                                Icon(Icons.bookmark_border,
                                    size: 19, color: tone.gold),
                                const SizedBox(width: 8),
                                Expanded(
                                    child: Column(
                                        crossAxisAlignment:
                                            CrossAxisAlignment.start,
                                        children: [
                                      Text(task.taskName.tr,
                                          style: TextStyle(color: tone.ink)),
                                      if (task.nextRun.isNotEmpty)
                                        Text(task.nextRun,
                                            style: TextStyle(
                                                fontSize: 11,
                                                color: tone.inkDim)),
                                    ])),
                                Icon(Icons.chevron_right,
                                    size: 16, color: tone.inkDim),
                              ]),
                            ),
                          ))
                      .toList())),
    ]);
  }

  String _stateLabel(ScriptState state) => switch (state) {
        ScriptState.running => '托管运行中',
        ScriptState.warning => '任务需要关注',
        ScriptState.updating => '正在读取任务状态',
        ScriptState.inactive => '托管未启动',
      };

  Widget _recentEvents(OverviewController controller) {
    final tone = OasTone.of(context);
    return OasPanel(
      title: '运行记录',
      icon: Icons.assignment_outlined,
      trailing: TextButton(
          onPressed: () => _open(_DesktopPage.logs), child: const Text('查看全部')),
      child: Obx(() {
        final events =
            controller.logs.reversed.take(2).toList().reversed.toList();
        if (events.isEmpty) {
          return Text('任务运行后，最近记录会显示在这里', style: TextStyle(color: tone.inkDim));
        }
        return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: events.map((event) {
              final text =
                  event.replaceAll(RegExp(r'\x1b\[[0-9;]*m'), '').trim();
              final warning =
                  text.contains('ERROR') || text.contains('WARNING');
              return Padding(
                  padding: const EdgeInsets.symmetric(vertical: 5),
                  child: Row(children: [
                    Icon(warning ? Icons.error_outline : Icons.circle,
                        size: warning ? 14 : 7,
                        color: warning ? tone.vermilion : tone.jade),
                    const SizedBox(width: 10),
                    Expanded(
                        child: Tooltip(
                            message: text,
                            child: Text(text,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(
                                    fontSize: 12, color: tone.inkSoft)))),
                  ]));
            }).toList());
      }),
    );
  }

  @override
  void dispose() {
    _accountsWorker?.dispose();
    super.dispose();
  }
}
