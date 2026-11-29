import 'dart:convert';

class ServerProfile {
  final String id;
  final String label;
  final Uri baseUri;

  ServerProfile(
      {required this.id, required this.label, required String address})
      : baseUri = normalize(address);

  static Uri normalize(String address) {
    final text = address.trim();
    final uri = Uri.parse(text.contains('://') ? text : 'http://$text');
    if (!{'http', 'https'}.contains(uri.scheme) ||
        uri.host.isEmpty ||
        uri.userInfo.isNotEmpty ||
        uri.hasQuery ||
        uri.hasFragment) {
      throw ArgumentError('请输入有效的服务地址');
    }
    return uri.replace(path: "${uri.path.replaceAll(RegExp(r'/+$'), '')}/");
  }

  String get address => baseUri.toString().replaceAll(RegExp(r'/+$'), '');

  Uri resolve(String path) {
    final absolute = Uri.tryParse(path);
    if (absolute != null && absolute.hasScheme) return absolute;
    return baseUri.resolve(path.replaceFirst(RegExp(r'^/+'), ''));
  }

  Uri webSocket(String path) {
    final value = resolve(path);
    return value.replace(scheme: value.scheme == 'https' ? 'wss' : 'ws');
  }

  Map<String, dynamic> toJson() =>
      {'id': id, 'label': label, 'address': address};
  factory ServerProfile.fromJson(Map<String, dynamic> value) => ServerProfile(
      id: value['id'] as String,
      label: value['label'] as String,
      address: value['address'] as String);

  factory ServerProfile.manual(String address) {
    final uri = normalize(address);
    final id = base64UrlEncode(utf8.encode(uri.toString())).replaceAll('=', '');
    return ServerProfile(id: id, label: uri.host, address: uri.toString());
  }
}
