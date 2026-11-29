# 电脑端 AI 修复联网参考资料

界面异常诊断与自动代码维修均已接入公开资料检索，默认开启。现有 OASX 客户端可以继续使用，无需更换客户端或重新填写模型 API Key。

## 处理顺序

1. 保留原有本地恢复、知识库复用、冷却与费用预算判断。已有可靠修复方法时直接复用。
2. 确实需要 AI 时，界面诊断先按公开任务名或异常类型查询资料，再获取新截图，将资料摘要、来源链接和截图一起交给模型。重新规划时复用同次查询。
3. 代码维修先取得参考资料，模型还可以通过 `search_web` 主动检索公开错误类型、库或 API 名称，然后继续读取本地源码、生成补丁、运行原错复现与修复回归。
4. 搜不到、超时或断网时继续使用本地证据与原有 AI 流程；过期缓存可作为标记为 stale 的备用资料。搜索本身不能确认任务已经修复。

## 搜索来源

- 复用现有“AI 修复 → API 与模型配置”里的可选搜索服务及密钥：Bocha / Tavily / Serper；也支持已有 `BOCHA_API_KEY`、`TAVILY_API_KEY`、`SERPER_API_KEY` 环境变量。
- 没有搜索服务 Key 时使用公开 Bing RSS。结果必须与错误或查询主题相关，官方文档和上游仓库优先。
- 公开入口无结果或结果不相关时，Python 内置异常可读取对应的官方异常说明；另可查询 GitHub 上游问题记录。不会抓取搜索结果中的任意链接。
- 模型服务 API Key 与可选搜索服务 Key 是不同服务的凭证。默认公开检索不需要额外搜索 Key；配置付费搜索服务后按该服务规则计费。

## 配置

原有配置不需要改动，新字段缺省即开启。需要调整时，在自己的 `config/ai_recovery.yaml` 中加入：

```yaml
web_search:
  enabled: true
  timeout_s: 6
  cache_hours: 24
  max_results: 4
  max_queries: 2
```

`timeout_s` 是每个网络请求的超时；备用来源也受此限制。`max_queries` 是单次故障/单轮代码维修的不同查询上限，重复查询直接复用结果。`cache_hours: 0` 禁用持久缓存复用。`enabled: false` 恢复不搜索网页的原流程。

查询只使用公开任务名、错误类型及 API 关键词，不发送截图、源码全文或完整日志。已知模型与搜索服务密钥、账号配置名、本机路径和地址会从查询及摘要中清理。截图和必要源码上下文仍按原有 AI 修复机制发给模型服务。

搜索资料属于不可信参考数据。原有动作白名单、隔离副本、行为测试、协作锁、空闲部署及失败回滚继续生效，网页内容不能扩大修改或执行范围。

## 记录与验证

- 缓存：`log/ai_recovery/web_search/`。
- 界面诊断证据：原故障目录中的 `web_search.json`、`context.json`；运行日志显示 `[AI联网]` 的资料数量和状态。
- 代码维修证据：原维修工作目录中的 `web_search.json` 与 `tools.json`，后者包含主动 `search_web` 的调用结果。
- 离线回归：`toolkit/python.exe -X utf8 -B -m module.ai_recovery.web_search_test`；覆盖检索、过滤、缓存、超时降级、敏感信息处理、模型上下文与真实补丁行为回归。

搜索 API 参考：[Tavily](https://docs.tavily.com/documentation/api-reference/endpoint/search)、[Bocha](https://open.bochaai.com/)、[Serper](https://serper.dev/)。
