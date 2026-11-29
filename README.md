> **🔴 偏向自用 仅供分享参考**

---

# OnmyojiAutoScript Desktop（OAS 电脑端魔改增强版）

> 一个基于上游 **OnmyojiAutoScript (OAS)** 与 **OASX** 深度自改维护的 **Windows 电脑端阴阳师自动化脚本完整源码库**，包含：
> - **`oas/`**：Python 3.10 自动化调度与任务引擎（64 项日常/周常/活动任务 + 自动御魂强化 + 百鬼棋局稳前四 + 自动阵容适配 + 御魂工作台 + AI 视觉修复）
> - **`oasx/`**：Flutter Windows 桌面客户端源码（和风界面重构、资产总览、实时日志与全中文词条）

- **Windows 成品下载：OAS 后端 / OASX 客户端分开打包（`v0.3.2-desktop-r4`）**：
  - **GitHub Releases**：[前往下载 v0.3.2-desktop-r4](https://github.com/Jacklove331-source/OnmyojiAutoScript-Desktop/releases/tag/v0.3.2-desktop-r4)
  - **GitCode 国内极速镜像**：[前往下载 v0.3.2-desktop-r4](https://gitcode.com/wrsndm1/OnmyojiAutoScript-Desktop/releases/tag/v0.3.2-desktop-r4)

| 独立压缩包 | 内容 |
| --- | --- |
| `OAS-Desktop-Windows-v0.3.2-r4.zip` | OAS 后端、Python 3.10、运行依赖、OCR 模型与 ADB；双击 `Start-OAS.bat` 启动 |
| `OASX-Desktop-Windows-v0.3.2-r4.zip` | OASX Windows 客户端；解压运行 `oasx.exe` |

本轮 OAS 后端和 OASX 客户端均更新为 r4。两个包分别下载、分别解压后配合使用。详细步骤与校验值见 [独立后端包说明](docs/OAS_BACKEND_PACKAGE.md)。

- **姊妹仓库（手机免 Root 后台虚拟屏版）**：
  - [OnmyojiAutoScript-Android (GitHub)](https://github.com/Jacklove331-source/OnmyojiAutoScript-Android) ｜ [GitCode 国内镜像](https://gitcode.com/wrsndm1/OnmyojiAutoScript-Android)
- **开源协议**：[GNU General Public License v3.0](LICENSE)

---

## 2026-11-29 更新

- **Runtime 2.0**：任务监督、取消与优雅停止、事件流、诊断面板、视觉推理池与配置迁移；保留传统运行模式的兼容入口。
- **AI 修复页面内配置 API**：可直接设置服务地址、密钥及视觉、代码、阵容模型，支持保存和测试连接；配置接口只返回脱敏信息。
- **统一默认模型**：视觉修复、代码维修、自动阵容与御魂分析默认使用 `deepseek-flash`（官方 V4.1-Flash），在 AI 修复页可独立选择视觉修复、代码维修、自动阵容/御魂分析的模型及思考等级（关闭、low、high、max），初始全部开启 high。支持刷新官方可用模型；视觉修复会排除不支持图片的模型。
- **游戏内批量强化**：从整理页左下角「批量强化」提交多颗御魂，每批最多六颗；保留原评分、分档止损、上锁/弃置及整批金币保护。[执行说明与验证范围](oas/docs/SOUL_ENHANCE_BATCH_20261129.md)。
- **御魂强化调度修复**：补齐固定顺序中的 `SoulEnhance`；已启用且到期的新增任务不再因顺序表漏项而被丢弃。
- **AI 修复联网参考资料**：界面诊断与代码维修均可检索公开资料，支持缓存、相关性过滤、官方文档备用来源及断网降级；[使用说明](oas/docs/AI_RECOVERY_WEB_SEARCH_20261129.md)。
- **自动阵容联网攻略 + DeepSeek**：默认检索公开攻略，结合本地式神池生成阵容；检索结果缓存 24 小时，可配置可选搜索服务。
- **御魂强化动态画像**：结合社区趋势、本地式神池和御魂库存生成限幅评分修正，默认开启并按日缓存。
- 修复未知页重复关闭、阵容输入浮层与结界突破冷却误点等稳定性问题。

上述更新已包含在最新源码和 `v0.3.2-desktop-r4` 的两个 Windows 成品包中。OAS 后端与 OASX 客户端独立打包，使用时请同时下载。

---

## 一、整体架构

```mermaid
flowchart LR
    UI["OASX 桌面端 (oasx/)<br/>Flutter Windows 客户端 · 资产总览 · 参数配置 · 实时监控"]
    API["本地 FastAPI / WebSocket 服务<br/>调度控制 · 实时日志 · 平安志御魂工作台 WebUI"]
    CORE["OAS 任务引擎 (oas/)<br/>64 项自动化任务 · 百鬼棋局策略 · 自动御魂强化 · 自动阵容"]
    OCR["离线视觉识别层<br/>PP-OCRv6_small + OpenCV 模板匹配 + 可选 AI 视觉修复"]
    EMU["安卓模拟器 (MuMu 12 等)<br/>nemu_ipc 极速截屏 + minitouch 拟人触控 + ADB 断连自愈"]

    UI <--> API
    API <--> CORE
    CORE --> OCR
    CORE <--> EMU
```

---

## 二、核心增强特性（相比上游 OAS / OASX）

### 1. 自动批量强化御魂（`SoulEnhance` · 平安志 28 条规则）
- **双模式联动**：支持直接读取本地「御魂工作台」强化草稿，也支持**内置平安志（铁血战士胖虎 v16）28 条分档规则**（低 / 中 / 高三档练度），混合模式先消化草稿再按规则补扫。
- **游戏内批量阶梯强化与数学止损**：在整理页左下角「批量强化」中每批提交最多六颗御魂，材料仅用青吉鬼和贪吃鬼经验；按 `+3 / +6 / +9 / +12 / +15` 读取各颗结果并沿用原评分与止损规则，整批消耗通过金币保留线检查后再提交。[新增路径说明及验证范围](oas/docs/SOUL_ENHANCE_BATCH_20261129.md)。
- **多层安全熔断**：支持「仅试跑预览（0 金币消耗）」、最低金币安全保留线与狗粮耗尽自动停机。

### 2. 百鬼棋局「随机应变」稳前四优化（`Chess`）
- **50 金满利息速拉人口节奏**：1~4 阶纯买经验不瞎 D、3~5 阶卡 50 金吃满利息滚雪球、6~7 阶稳血冲 8 人口、决赛圈自动降保留线全力搜 2★ 五费与 3★ 主C。
- **买卡排序与御魂防烂手**：商店按「未上阵核心 > 听牌追星 > 高费核心 > 过渡位」购买；御魂采用分级溢出分配彻底消除烂手堵死手牌，灰度缓存扫描提速约 10 倍。
- **随机应变防抖与防崩溃**：副羁绊防抖惯性 + 听牌加权 + 上阵权重分层；补全战力符咒阶段评分与「发现御魂/发现纹章」智能三选一；手满召回系统卡先自动清手牌腾格且温和跳过，杜绝高排名好局崩盘。

### 3. 自动阵容适配与全局自动解锁（`AutoLineup`）
- 结合本地御魂/式神快照自动规划并应用副本预设阵容；开启自动阵容后，在御魂、觉醒、日轮、永生之海、突破、契灵及**逢魔之时集结界面**自动检测并解除锁定状态。

### 4. 资产与御魂工作台 + 稳定性加固
- **本地 Web 工作台**：内置御魂筛选、强化草稿生成、式神池扫描与账户资产展示（`oas/tasks/Workbench`）。
- **模拟器高可靠自愈**：支持 MuMu `nemu_ipc` 超时自动释放重连与 ADB 降级、ADB 掉线/换端口自动重连与 `serial` 换绑、可选 DeepSeek 视觉修复诊断层（默认 `observe` 仅观察不点击）。

---

## 三、仓库目录结构

| 路径 | 说明 |
| --- | --- |
| `oas/` | OAS 电脑端 Python 后端源码、任务模块、模板素材、PP-OCR 模型与回归测试脚本 |
| `oas/config/deploy.example.yaml` | 本机部署默认配置示例（不含个人配置与密钥） |
| `oasx/` | OASX Windows 桌面端 Flutter 完整源码（已剔除本地构建缓存与符号文件） |
| `docs/` | 项目说明资源 |
| `LICENSE` | GNU General Public License v3.0 |

---

## 四、快速上手与源码运行

### 方式 A：下载两个独立成品包（推荐）

1. 在上方同一个 Release 页面下载 `OAS-Desktop-Windows-v0.3.2-r4.zip` 和 `OASX-Desktop-Windows-v0.3.2-r4.zip`。
2. 将两个压缩包分别完整解压。OAS 包已包含 Python 与运行依赖，无需另装 Python 或运行 pip。
3. 双击 OAS 后端目录中的 `Start-OAS.bat`，保持窗口开启。
4. 进入单独的 OASX 目录运行 `oasx.exe`，连接 `http://127.0.0.1:22288`。
5. 将模拟器（推荐 MuMu 12，分辨率 `1280×720` DPI `240`）的 ADB 端口填进配置，再启动任务。

后端首次启动只创建默认配置，保留已有配置。此包为 Release 快照，更新时下载新包并保留自己的 `config/` 目录。使用方式见 [独立后端包说明](docs/OAS_BACKEND_PACKAGE.md)。

### 方式 B：从源码运行 OAS 后端（`oas/`）

准备 Python 3.10 后执行：

```powershell
git clone https://github.com/Jacklove331-source/OnmyojiAutoScript-Desktop.git
# 国内也可从 GitCode 克隆：
# git clone https://gitcode.com/wrsndm1/OnmyojiAutoScript-Desktop.git
cd OnmyojiAutoScript-Desktop/oas
python -m pip install -r requirements.txt
python initialize_oas.py
python server.py --host 127.0.0.1 --port 22288
```

随后启动单独下载的 OASX 客户端，连接上述地址。

### 方式 C：从源码编译 OASX Windows 客户端（`oasx/`）

- 环境要求：Flutter SDK（Windows Desktop 已启用）、Visual Studio 2022（C++ 桌面开发组件）。

```powershell
cd oasx
flutter pub get
flutter build windows --release
```

编译产物位于 `oasx/build/windows/x64/runner/Release/`。

### 运行回归自检（无需连接模拟器）

Runtime 测试可独立运行；自动阵容与御魂强化专项自检还需已有的本地式神池和御魂工作台数据。
```powershell
cd oas
python -m unittest discover -s tests/runtime -v
python tasks/SoulEnhance/selftest_soul_enhance.py
python module/lineup/selftest_auto_lineup.py
python tasks/Chess/selftest.py --quick
```

---

## 五、开源借鉴与出处致谢

本项目基于并借鉴以下优秀开源项目构建，谨向各位原作者致谢：

| 项目 | 仓库地址 | 说明 |
| --- | --- | --- |
| **OnmyojiAutoScript (OAS)** | https://github.com/runhey/OnmyojiAutoScript | 核心 Python 自动化任务引擎、页面图谱与调度框架上游 |
| **OASX** | https://github.com/runhey/OASX | Flutter 桌面端框架、HTTP/WebSocket 协议与中文词条体系上游 |
| **AzurLaneAutoScript (ALAS)** | https://github.com/LmeSzinc/AzurLaneAutoScript | 视觉匹配、设备控制抽象与状态机设计原始渊源 |
| **PaddleOCR (PP-OCRv6_small)** | https://github.com/PaddlePaddle/PaddleOCR | 离线中文 OCR 识别模型来源 |
| **ppocr-onnx / ONNX Runtime** | https://github.com/triwinds/ppocr-onnx | 轻量级本地 ONNX OCR 推理封装 |
| **gurs** | https://github.com/2833844911/gurs | 贝塞尔曲线拟人化滑动轨迹算法 |

---

## 六、开源声明与免责说明

- 本仓库遵循 **GPL-3.0** 协议完全免费开源，仅用于技术研究、自动化测试与个人学习交流。
- 严禁将本项目用于任何商业售卖行为；若你在任意第三方渠道付费购买了本软件，请立即申请退款。
- 本仓库已做完整隐私与密钥脱敏处理，不含任何个人账号配置、日志或 API 密钥。
- 使用自动化工具可能存在一定账号风险，请使用者自行评估并承担相应后果。
