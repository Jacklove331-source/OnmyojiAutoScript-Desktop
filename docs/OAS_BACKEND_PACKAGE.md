# Windows OAS 后端与 OASX 客户端独立包

下载位置：[GitHub Release](https://github.com/Jacklove331-source/OnmyojiAutoScript-Desktop/releases/tag/v0.3.2-desktop-r4) / [GitCode 镜像](https://gitcode.com/wrsndm1/OnmyojiAutoScript-Desktop/releases/tag/v0.3.2-desktop-r4)。

| 文件 | 提供内容 | 大小（字节） |
| --- | --- | ---: |
| `OAS-Desktop-Windows-v0.3.2-r4.zip` | OAS 后端、Python 3.10、运行依赖、离线 OCR 模型和 ADB 支持文件 | 347,976,894 |
| `OASX-Desktop-Windows-v0.3.2-r4.zip` | OASX Windows 桌面客户端 | 14,221,186 |

两个压缩包分别下载、分别完整解压。OAS 后端包不包含 OASX 客户端。

1. 双击 OAS 目录中的 `Start-OAS.bat`，启动 `http://127.0.0.1:22288`，使用期间保持窗口开启。
2. 在独立的 OASX 目录中双击 `oasx.exe`，连接上述本机地址。
3. 在客户端设置自己的模拟器 ADB 地址，再执行任务。
4. 在“AI 修复 → API 与模型配置”填写 API 配置，并分别选择三组模型与思考等级，点击“保存配置”。

模型与思考等级可分别用于视觉修复、代码维修、自动阵容/御魂分析。初始使用 `deepseek-flash` 并开启 `high`；思考等级支持关闭、`low`、`high`、`max`。可刷新当前服务的可用模型，也可输入自定义模型 ID；视觉修复需选择支持图片的模型。

御魂强化现通过游戏的批量入口执行，每批最多六颗，按原评分与分档止损规则处理；整批消耗计入金币保留线检查。详见 [批量执行说明与验证范围](../oas/docs/SOUL_ENHANCE_BATCH_20261129.md)。

后端已包含 Python，无需另装 Python 或重复安装依赖。首次启动从公开模板创建配置，保留已有配置。默认仅监听本机，不自动执行任务，不包含个人账号、库存、日志或 API Key。更新时下载新包并保留自己的 `config/` 目录；界面使用单独的 OASX 包，此环境不包含旧版 Qt GUI。

## SHA-256

```text
a3673fca2f00626d26ffd3e9e3da82c47bcd23f096dbf67b2378377f60f7b6a8  OAS-Desktop-Windows-v0.3.2-r4.zip
c4897ca0a2d20d209b133cf0f6667d8f9647d765da74b9552471d625f85065ad  OASX-Desktop-Windows-v0.3.2-r4.zip
```

Release 另提供对应 `.zip.sha256` 文件。PowerShell 可运行 `Get-FileHash -Algorithm SHA256 压缩包路径` 检查。

调度、模型默认值及思考设置此前通过 31 项专项，AI 修复及搜索通过 247 项回归，Flutter analyze 无问题、Flutter test 57 项通过。新增批量强化路径按要求跳过自动化回归与游戏实机强化，只作源码静态检查与打包；上述此前验证不覆盖新增批量路径。

AI 修复联网说明见 [AI 修复联网参考资料](../oas/docs/AI_RECOVERY_WEB_SEARCH_20261129.md)。
