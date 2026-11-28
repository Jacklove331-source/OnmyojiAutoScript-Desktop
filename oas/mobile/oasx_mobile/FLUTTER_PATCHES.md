# OASX Flutter 侧的手机端改动

工程根：D:\\3D\\YYS2\\oasx_mobile（Flutter 源码未镜像进仓库，改动按此清单重放）

| 文件 | 改动 |
| --- | --- |
| lib/controller/login/login_controller.dart | onInit 里地址为空时默认 127.0.0.1:22267，并自动尝试登录（APK 内嵌 Python 服务） |
| lib/config/theme.dart | 主题重做：阴阳师朱红主色、暖白/暗红灰底、18px 圆角卡片、填充式输入框、药丸按钮、底部导航药丸指示器；导出 AppRadius/AppSpacing 供页面复用 |

其余 Flutter 代码未改。
