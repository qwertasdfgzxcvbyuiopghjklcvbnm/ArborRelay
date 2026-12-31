# ArborRelay 平台支持矩阵

[简体中文](#arborrelay-平台支持矩阵) · [English](#english)

**协议可达不等于真实宿主拦截。** 平台能调用远程 MCP，不代表其原生工具也经过 ArborRelay。[组合许可](LICENSE) 优先于技术可达性，永久排除主体的运行及交付不获授权。

以下验证状态取自 [模板发布清单](kimi-plugin/assets/template/release-manifest.json)。所有列出的平台均为 `hostVerified: false`，没有可登记的已验证宿主版本；源码测试、安装验证或单个 Hook 进程可运行不能替代真实宿主端到端验证。产品入口描述须在目标账户、设备和当前版本实际核实。

| 平台 | 接入方式及范围 | 已记录验证 | hostVerified / 已验证宿主版本 |
| --- | --- | --- | --- |
| Kimi / Kimi Code | 本地插件及 Hook | Kimi Code 插件安装与 Hook 进程已验证 | false / 无 |
| Kimi Chat / Kimi Work | Work 桌面 Builder 注册个人 MCP + Skill 插件；Chat Web/移动入口依产品文档及账户条件 | 真实提示桥未验证/未实现（`firstPromptBridge: false`） | false / 无 |
| DeepSeek Harness | [本地桥接适配器](kimi-plugin/assets/template/adapters/deepseek-harness/README.md) | `adapterVerified: true`；确定性进程级契约测试；`placeholderRootVerified: false` | false / 无 |
| ChatGPT | Web 自定义 MCP；写入依宿主功能和工作区权限；移动端不支持此自定义连接 | 源码适配器 | false / 无 |
| Codex / Qoder / WorkBuddy | 本地 MCP / 插件 / Hook | Qoder onboarding 验证已记录；Codex 未在发布清单单列宿主记录 | false（无 Codex 独立记录）/ 无 |
| Gemini / Grok / Doubao / 智谱 | 适配器入口；Web/移动传输及认证须核实 | 源码适配器 | false / 无 |
| Windows / Linux / macOS / Harmony | OS 适配器与打包配置 | 清单记录 Windows 构建、安装、卸载测试；其他尚无完整打包结果 | false / 无 |
| Claude / Claude Code | 仅历史兼容性材料，不是授权部署选项 | 不提供宿主验证 | false / 无 |

## 权限与限制

部分管理入口尚未落实完整的用户授权核验，详见[中文授权模型](AUTHORIZATION_MODEL.zh-CN.md)；不得将宿主可调用或主身份认证等同于已授权。

- 共享读取仅限普通资料；受保护基础架构、治理状态、凭据和隐私资料不属于普通读取。本地策略可进一步收紧；完整登记簿和 Agent 名册权限见[授权模型](AUTHORIZATION_MODEL.md)。
- 已分配的 Agent 可通过认证远程 MCP 在已有写入范围内操作。
- 标准远程 MCP 不含原始用户提示，不能验证同一认证会话中首个明确授权意图提示词。认领、创建等缺少可信授权证据时应拒绝；主 Agent 身份不替代用户授权。具体规则及本地策略见授权模型与[治理架构](GOVERNANCE_ARCHITECTURE.md)。
- 连接器不能单独实现整机拦截。原生工具、Shell、浏览器或其他集成是否受控取决于实际宿主路由及 OS 层隔离。

## 本地构建远程服务

`ArborRelay-Remote-MCP.zip` 是本地生成的开发部署包，不假定存在 GitHub Release 或 Actions 产物。只从经过检查的洁净源码导出目录构建（不含 .git、用户状态或真实凭据）：`python -B scripts/create_remote_mcp_zip.py SOURCE_DIR ARCHIVE_PATH`，压缩包必须位于源目录之外。解压后按[快速入门](REMOTE_MCP_QUICKSTART.md)构建 Docker 镜像并配置 HTTPS 与持久存储。不是移动应用安装包，也不是预配置插件。

## English

Protocol reachability is not host-wide enforcement. All platform records in the [release manifest](kimi-plugin/assets/template/release-manifest.json) have `hostVerified: false`; no verified host version is recorded. Neither adapter/process tests nor installation validation certify a real host. The [combined license](LICENSE) permanently excludes Anthropic and covered related parties and services regardless of conduct; technical reachability is not license eligibility.

| Platform | Integration / surface | Recorded evidence | hostVerified / verified version |
| --- | --- | --- | --- |
| Kimi / Kimi Code | Local plugin / hook | Kimi Code installation and hook process verified | false / none |
| Kimi Chat / Kimi Work | Desktop Work Builder registers personal MCP + Skill plugin; Chat web/mobile entry depends on provider documentation and account | `firstPromptBridge: false` | false / none |
| DeepSeek Harness | [Local bridge](kimi-plugin/assets/template/adapters/deepseek-harness/README.md) | `adapterVerified: true` (process-level contract tests); `placeholderRootVerified: false` | false / none |
| ChatGPT | Web custom MCP; writing depends on host and workspace; no mobile custom MCP | Adapter source | false / none |
| Codex / Qoder / WorkBuddy | Local MCP / plugin / hook | Qoder onboarding recorded; Codex has no separate manifest host record | false (no separate Codex record) / none |
| Gemini / Grok / Doubao / Zhipu | Adapter entries; verify current web/mobile transport and authentication | Adapter source | false / none |
| Windows / Linux / macOS / Harmony | OS adapters and packaging configuration | Manifest records Windows build/install/uninstall test; other complete package results absent | false / none |
| Claude / Claude Code | Historical technical reference only; not authorized deployment | No host verification | false / none |

Ordinary shared reads exclude protected infrastructure, governance state, credentials and private files. Workspace-local policies may narrow access. Preassigned Agents operate within their existing scopes. Standard remote MCP cannot authenticate the first explicit user authorization-intent prompt in a host session; a missing trusted grant must fail closed. Main-Agent identity does not originate user grants. See [authorization model](AUTHORIZATION_MODEL.md) and [architecture](GOVERNANCE_ARCHITECTURE.md). Connectors do not intercept unrelated native tools.

The local script builds a development ZIP, not an assumed published GitHub Release/Actions asset: `python -B scripts/create_remote_mcp_zip.py SOURCE_DIR ARCHIVE_PATH`. Use only a reviewed clean source export, outside the output archive, without .git, user state or credentials. Follow [quickstart](REMOTE_MCP_QUICKSTART.md) for Docker, persistent storage and HTTPS. This server bundle is not a mobile app or preconfigured plugin.
