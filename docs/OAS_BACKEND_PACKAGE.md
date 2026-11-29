# Windows OAS 后端与 OASX 客户端独立包

下载位置：[GitHub Release](https://github.com/Jacklove331-source/OnmyojiAutoScript-Desktop/releases/tag/v0.3.2-desktop-r2) / [GitCode 镜像](https://gitcode.com/wrsndm1/OnmyojiAutoScript-Desktop/releases/tag/v0.3.2-desktop-r2)。

| 文件 | 提供内容 |
| --- | --- |
| `OAS-Desktop-Windows-v0.3.2-r2.zip` | OAS Python 后端、Python 3.10、运行依赖、离线 OCR 模型及 ADB 支持文件 |
| `OASX-Desktop-Windows-v0.3.2-r2.zip` | OASX Windows 桌面客户端 |

两个压缩包分别下载、分别完整解压。OAS 后端包大小为 347,948,794 字节，不含 OASX 客户端。

1. 双击 OAS 目录中的 `Start-OAS.bat`，启动 `http://127.0.0.1:22288`，使用期间保持窗口开启。
2. 在独立的 OASX 目录中双击 `oasx.exe`，连接上述本机地址。
3. 在客户端设置自己的模拟器 ADB 地址，再执行任务；AI 功能的 API Key 由用户自行填写。
4. 关闭时先停止任务，再在后端窗口按 Ctrl+C。

后端已包含 Python 环境，无需另装 Python 或重复安装依赖。首次启动从公开模板创建 `config/deploy.yaml` 和 `config/oas1.json`，已有配置会保留。默认仅监听本机，不自动执行任务，也不包含个人账号、库存、日志或 API Key。

此包为 Release 快照，更新时下载新包，并保留自己的 `config/` 目录。界面使用单独的 OASX 包；此环境不包含旧版 Qt GUI。

## SHA-256

```text
dcf9f5db525be75a3ef3c171b82bf7d6ee79e903a14852578ec0fb6f2a6a3d52  OAS-Desktop-Windows-v0.3.2-r2.zip
afa630718da4d8a3d6ab0156072c761b0b395f6e8e7da0578971a13f72aa63ff  OASX-Desktop-Windows-v0.3.2-r2.zip
```

Release 另提供对应 `.zip.sha256` 校验文件。PowerShell 可运行 `Get-FileHash -Algorithm SHA256 压缩包路径` 检查。

发布验证：独立目录中的 Python 与原生依赖加载、Runtime 59/59、后端启动/接口响应/正常关闭、PP-OCRv6 本地识别与检测，以及压缩包完整性和密钥扫描。
