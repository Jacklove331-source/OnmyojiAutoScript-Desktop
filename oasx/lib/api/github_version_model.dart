import 'package:oasx/core/network/http_client.dart';

class GithubVersionModel extends BaseNetModel {
  String? version;
  String? body;
  String? updatedAt;
  GithubVersionModel({this.version, this.body, this.updatedAt});
  GithubVersionModel.fromJson(dynamic json) {
    version = json['tag_name'];
    body = json['body'];
    updatedAt = json['updated_at'];
  }
  @override
  GithubVersionModel fromJson(Map<String, dynamic> json) =>
      GithubVersionModel.fromJson(json);
}
