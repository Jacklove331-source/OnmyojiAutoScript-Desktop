part of args;

class ArgsController extends GetxController {
  ArgsController({
    Future<Map<String, dynamic>> Function(String, String)? loader,
    Future<bool> Function(String, String, String, String, String, dynamic)?
        writer,
  })  : _loader = loader ??
            ((config, task) => ApiClient().getScriptTask(config, task)),
        _writer = writer ??
            ((config, task, group, argument, type, value) => ApiClient()
                .putScriptArg(config, task, group, argument, type, value));

  final Future<Map<String, dynamic>> Function(String, String) _loader;
  final Future<bool> Function(String, String, String, String, String, dynamic)
      _writer;
  int _loadGeneration = 0;
  String loadedConfig = '';
  String loadedTask = '';
  final groups = Rx<List<GroupsModel>>([]);
  final groupsName = Rx<List<String>>([]);
  final groupsData = Rx<Map<String, GroupsModel>>({});

  @override
  void onInit() {
    // loadGroups();
    super.onInit();
  }

  void loadModel(Map<String, dynamic> json) {
    groups.value = [];
    json.forEach((key, value) {
      groups.value.add(GroupsModel(groupName: key, members: value));
    });
  }

  void loadModelfromStr(String json) {
    loadModel(jsonDecode(json));
  }

  /// 加载groups数据
  Future<void> loadGroups({String config = "", String task = ""}) async {
    final generation = ++_loadGeneration;
    // 清空缓存数据
    groupsName.value = [];
    groupsData.value = {};
    List<String> groupsNameTemp = [];

    final json = await _loader(config, task);
    if (generation != _loadGeneration) return;
    final nextGroups = <String, GroupsModel>{};
    // 更新groupsData
    // 更新groupsName
    for (var entry in json.entries) {
      groupsNameTemp.add(entry.key);
      List<ArgumentModel> arguments = [];
      for (var argument in entry.value) {
        arguments.add(ArgumentModel.fromJson(argument));
      }
      nextGroups[entry.key] =
          GroupsModel(groupName: entry.key, members: arguments);
    }
    loadedConfig = config;
    loadedTask = task;
    groupsData.value = nextGroups;
    groupsName.value = groupsNameTemp;
  }

  @override
  void onClose() {
    _loadGeneration++;
    super.onClose();
  }

  Future<void> setArgument(String? config, String? task, String? group,
      String argument, String type, var value) async {
    if (config == null || task == null || group == null) {
      return;
    }
    if (config.isEmpty || task.isEmpty || group.isEmpty) {
      config = config.isEmpty ? loadedConfig : config;
      task = task.isEmpty ? loadedTask : task;
    }
    if (config.isEmpty || task.isEmpty || group.isEmpty) return;
    await _writer(config, task, group, argument, type, value);
    printInfo(
        info:
            "setArgument config: $config, task: $task, group: $group, argument: $argument, value: $value");
  }
}

class GroupsModel {
  final String groupName;
  List<dynamic> members;

  /// 把 json对象转化为 model
  GroupsModel({required this.groupName, required this.members});

  String getGroupName() => groupName;
}

class ArgumentModel {
  final String title;
  dynamic value;
  final String type;

  final String? description;

  final List<String>? enumEnum;
  final dynamic minimum;
  final dynamic maximum;
  final dynamic defaultValue;

  ArgumentModel(
    this.enumEnum,
    this.minimum,
    this.maximum,
    this.defaultValue,
    this.description, {
    required this.title,
    required this.value,
    required this.type,
  });

  factory ArgumentModel.fromJson(Map<String, dynamic> json) {
    return ArgumentModel(
        List<String>.from(json["enumEnum"]?.map((x) => x) ?? []),
        json['minimum'],
        json['maximum'],
        json['defaultValue'],
        json['description'],
        title: json['name'] as String,
        value: json['value'],
        type: json['type'] as String);
  }

  set setValue(dynamic newValue) => value = newValue;
}
