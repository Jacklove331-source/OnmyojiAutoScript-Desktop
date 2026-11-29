# Windows OAS 后端与 OASX 客户端独立包

下载位置：[GitHub Release](https://github.com/Jacklove331-source/OnmyojiAutoScript-Desktop/releases/tag/v0.3.2-desktop-r3) / [GitCode 镜像](https://gitcode.com/wrsndm1/OnmyojiAutoScript-Desktop/releases/tag/v0.3.2-desktop-r3)。

| 文件 | 提供内容 |
| --- | --- |
| `OAS-Desktop-Windows-v0.3.2-r3.zip` | OAS Python 后端、Python 3.10、运行依赖、离线 OCR 模型及 ADB 支持文件 |
| `OASX-Desktop-Windows-v0.3.2-r2.zip` | OASX Windows 桌面客户端 |

两个压缩包分别下载、分别完整解压。OAS 后端包大小为 347,962,026 字节，不含 OASX 客户端。

1. 双击 OAS 目录中的 `Start-OAS.bat`，启动 `http://127.0.0.1:22288`，使用期间保持窗口开启。
2. 在独立的 OASX 目录中双击 `oasx.exe`，连接上述本机地址。
3. 在客户端设置自己的模拟器 ADB 地址，再执行任务；AI 功能的 API Key 由用户自行填写。
4. 关闭时先停止任务，再在后端窗口按 Ctrl+C。

后端已包含 Python 环境，无需另装 Python 或重复安装依赖。首次启动从公开模板创建 `config/deploy.yaml` 和 `config/oas1.json`，已有配置会保留。默认仅监听本机，不自动执行任务，也不包含个人账号、库存、日志或 API Key。

此包为 Release 快照，更新时下载新包，并保留自己的 `config/` 目录。界面使用单独的 OASX 包；此环境不包含旧版 Qt GUI。

## SHA-256

```text
f3a329f769b23f898f04abc8e2650e350bf577a667bc0fa18676733e26197901  OAS-Desktop-Windows-v0.3.2-r3.zip
afa630718da4d8a3d6ab0156072c761b0b395f6e8e7da0578971a13f72aa63ff  OASX-Desktop-Windows-v0.3.2-r2.zip
```

Release 另提供对应 `.zip.sha256` 校验文件。PowerShell 可运行 `Get-FileHash -Algorithm SHA256 压缩包路径` 检查。

本轮验证：AI 修复原有 219 项回归、新增搜索 28 项测试、真实联网取得相关官方异常说明、便携 Python 环境启动/接口/正常关闭、ZIP 完整性与密钥检查。Python、OCR 和运行依赖沿用已验证的 r2 环境。

本轮 OAS 后端更新为 r3，OASX 继续使用独立的 r2 客户端。联网修复说明见 [AI 修复联网参考资料](../oas/docs/AI_RECOVERY_WEB_SEARCH_20261129.md)。
