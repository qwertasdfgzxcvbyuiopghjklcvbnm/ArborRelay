# ArborRelay — 多 Agent 工作区治理

[简体中文](README.md) · [English](README.en.md)

> 简体中文是本项目默认文档语言。英文及其他语言版本作为本地化译本维护；如不同语言表述不一致，以授权模型、组合许可及项目实际实现为准。平台能力和集成状态可能变化，部署前请核实对应平台的最新文档。


**ArborRelay 是面向 AI Agent 的工作区治理层。** 它让多个 AI 平台共享项目空间，同时明确、按范围并可审计地控制写入权限。

ArborRelay 不是 Agent 编排器，也不替代 AI 模型。它只治理接入宿主通过 ArborRelay 路由的文件与工作区操作。

**许可边界：** [组合许可](LICENSE) 对 Anthropic 及其中定义的相关主体、服务实行永久排除，无论行为如何；其他行为型排除仍适用。Claude 历史适配器仅为技术参考，不授权部署或向排除主体交付。

## 为什么需要 ArborRelay

当多个 Agent 同时参与一个项目，难点不再只是生成代码，而是协调谁能修改哪些文件、让不同 Agent 延续彼此的工作，并避免意外覆盖，同时保留有价值的知识共享。

ArborRelay 遵循四项原则：

1. **默认共享读取。** Agent 可以读取其他工作区中的普通项目资料，促进知识共享与协作；受保护的基础架构、治理状态、凭据与隐私资料不属于普通共享读取，工作区本地读取策略也可收紧访问。
2. **变更受控。** 写入、覆盖、移动、下载、回收、恢复、工作区创建及成员变更均依据治理注册信息检查。
3. **授权源于用户。** 用户可在可信宿主捕获的同一认证会话中，首个明确表达工作区授权意图的用户提示词里（不一定是聊天首句），明确授予创建、认领或共管权限；授权必须核验对象、操作、目标及上下文。Agent 对用户意图的转述、模型可控工具参数或其他普通 Agent 的批准均不能补授权。
4. **凭据保持私密。** 明确配置的凭据目录、环境秘密、令牌、Cookie、私钥及其他秘密文件不得被 Agent 普通读取，也不得进入共享上下文、日志或公开输出。

## 核心能力

- 带父子写入边界的层级工作区。
- **共管：** 若用户在可信会话中首个明确表达工作区授权意图的可信提示词中明确授权并点名已存在的工作区，Agent 可认领该工作区并与原负责人共管，无需主 Agent 批准。
- **一 Agent 一工作区：** 每个 Agent 只能负责一个工作区；同一工作区可以由多个 Agent 共管。上级 Agent 对下级工作区的继承管理权不等于成为下级负责人。新建下级工作区初始不分配负责人，主 Agent 可执行经同一认证会话内可信用户提示明确授权的分配操作，但不能独立创设授权；这是授权模型规定的边界；实际宿主执行必须另行验证。
- **创建工作区：** 顶层认领、创建子工作区及重新分组，均要求可信宿主捕获的首个明确表达工作区授权意图的用户提示词明确授予创建权限，并在同一条授权意图提示词中写出准确的新工作区名称。
- Agent 身份绑定到宿主会话或每个 Agent 独立的远程凭据；模型可见的工具参数不能选择其他 Agent 身份。
- 以稳定功能编号标识的跨平台任务交接摘要。
- 每个 Agent 独立的回收站、恢复、工作区迁移与可视化工作区树。
- 面向受支持 Windows 桌面工作流的本地凭据代理。
- 面向桌面 Agent 的本地 MCP/原生 Hook 适配器，以及面向兼容 Web/移动客户端的认证远程 MCP。

## Web 与移动端访问

ArborRelay 提供远程 MCP 部署指南，以及可通过本地脚本构建的 `ArborRelay-Remote-MCP.zip` 开发部署包（不表示已经发布 Release 或 Actions 资产）。部署服务时需配置持久化存储与 HTTPS，再通过兼容客户端的 MCP + Skill/连接器流程接入。

- **Kimi Chat：** Kimi 网页端和移动端插件支持 MCP + Skills；可通过 Kimi Work Plugin Builder 创建/注册个人插件，再安装到 Personal。
- **Claude：** 原有适配器仅作为历史兼容性参考。任何涉及组合许可排除主体的运行或交付均不获授权。
- **ChatGPT：** 自定义 MCP 连接目前仅支持网页端；完整写入能力取决于宿主当前开放的功能和工作区权限；有些账号仅支持读取。
- **DeepSeek Harness：** 包含本地桥接适配器及进程级契约测试；尚未验证真实宿主。
- **其他平台：** 只有在核实其当前 MCP 传输方式、认证机制及移动端可用性后，才应使用对应远程 MCP 适配器。

详见 [平台支持](PLATFORM_SUPPORT.md)、[中文治理架构](GOVERNANCE_ARCHITECTURE.zh-CN.md)、[远程 MCP 快速入门](REMOTE_MCP_QUICKSTART.md) 和各平台适配器指南。ZIP 是**服务器部署包**，不是移动应用安装包，也不是预配置插件。远程服务只治理经其 MCP 工具路由的调用，不会拦截无关的原生工具、Shell 或浏览器操作。

## 授权模型

> **开发状态：** 自主认领/创建与主 Agent 管理权限是分立的。当前部分管理入口尚未落实完整的用户授权检查；详见 [授权模型的实现差距](AUTHORIZATION_MODEL.zh-CN.md)。请先使用隔离测试工作区，不能将主 Agent 认证本身视为用户授权。

权威规则与示例见 [中文授权模型](AUTHORIZATION_MODEL.zh-CN.md) · [English reference](AUTHORIZATION_MODEL.md)。

只有可信宿主集成在模型改写或转述提示之前，捕获原始用户提示事件与真实会话 ID，提示才能作为授权依据。ArborRelay 应保留可核验的可信提示事件，并在同一认证会话中检查首个授权意图提示词是否明确授予对应操作；此前不含授权意图的普通讨论、问题或假设不占用授权位置，后续提示不得补充缺失范围、扩大、替换或重置该授权；不得将模型可控的工具参数或 Agent 转述当作用户授权。会话授权记录不得因上下文压缩或普通运行时长而被误当作新会话。提示摘要用于检测意外篡改，不等于抵御同一操作系统用户下恶意进程的数字签名。

**重要的集成限制：** 标准远程 MCP 不会收到用户聊天提示。远程 MCP 会话 ID 不是 AI 对话的用户提示事件。因此，除非平台提供可信的提示提交回调或另行实现可信宿主桥接，否则 Web/移动端远程连接器无法独立验证用户授权。缺少可信用户提示记录时，工作区认领、创建或 assign 必须按授权模型默认拒绝。预先分配的 Agent 仍可使用已分配的写入范围。已认证的主 Agent 管理员使用独立凭据执行允许的管理操作；认证本身不能代替 `assign` 或新建工作区所需的可信用户授权。不得将提示文本作为模型可控的工具参数来绕过此限制。

## 仓库结构

| 路径 | 用途 |
| --- | --- |
| `kimi-plugin/` | Kimi 插件、Hooks、Skills 与本地化 |
| `kimi-plugin/assets/template/` | 受治理项目模板 |
| `kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/governance.py` | 治理门面 |
| `kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/authorization.py` | 授权 |
| `kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/identity.py` | 身份 |
| `kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/workspace_graph.py` | 工作区图 |
| `kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/filesystem_ops.py` | 文件变更 |
| `kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/context_ops.py` | 共享上下文 |
| `kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/host_policy.py` | 宿主策略 |
| `kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/visualization.py` | 可视化 |
| `kimi-plugin/assets/template/adapters/chatgpt/remote_mcp_server.py` | 认证远程 MCP |
| `kimi-plugin/assets/template/adapters/chatgpt/mcp_server.py` | 本地 stdio MCP |
| `kimi-plugin/assets/template/adapters/deepseek-harness/` | DeepSeek Harness 适配器 |
| `kimi-plugin/assets/template/release-manifest.json` | 能力与验证状态清单 |
| `kimi-plugin/assets/template/release_checks.py` | 模板发布检查 |
| `kimi-plugin/assets/template/memory/` | 可选记忆索引 |
| `.github/workflows/ci.yml` | 只读基础 CI |
| `licenses/` | 历史许可参考文本，实际许可见 LICENSE |
| `LICENSE` | 有效组合许可 |
| `AGENTS.md` | 核心项目文档 |
| `AUTHORIZATION_MODEL.md` | 核心项目文档 |
| `GOVERNANCE_ARCHITECTURE.md` | 核心项目文档 |
| `PLATFORM_SUPPORT.md` | 核心项目文档 |
| `README.en.md` | 核心项目文档 |
| `README.md` | 核心项目文档 |
| `RELEASE_NOTES.md` | 核心项目文档 |
| `REMOTE_MCP_QUICKSTART.md` | 核心项目文档 |
| `UPGRADE_ROLLBACK.md` | 核心项目文档 |
| `docs/AUDIT_INTEGRITY_DESIGN.md` | 独立技术设计 |
| `docs/CREDENTIAL_BROKER_INTEGRATION_DESIGN.md` | 独立技术设计 |
| `docs/MCP_SESSION_LIFECYCLE.md` | 独立技术设计 |
| `docs/REGISTRY_SCHEMA_MIGRATION_DESIGN.md` | 独立技术设计 |
| `scripts/create_remote_mcp_zip.py` | 辅助脚本 |
| `scripts/run_kimi_chat_suite.py` | 辅助脚本 |
| `tests/test_deepseek_harness_adapter.py` | 回归测试 |
| `tests/test_kimi_chat_compatibility.py` | 回归测试 |
| `tests/test_memory_index.py` | 回归测试 |
| `tests/test_optional_modules.py` | 回归测试 |
| `tests/test_remote_package.py` | 回归测试 |
| `tests/test_remote_public_url.py` | 回归测试 |
| `tests/test_remote_session_lifecycle.py` | 回归测试 |
| `tests/test_security_regressions.py` | 回归测试 |
| `tests/test_visualization_reliability.py` | 回归测试 |

## 开始使用

1. 阅读 [授权模型](AUTHORIZATION_MODEL.md) 和模板 [README](kimi-plugin/assets/template/README.md)。
2. 查看 [平台支持](PLATFORM_SUPPORT.md) 与目标宿主的适配器文档。
3. 使用安全安装流程将模板复制到受治理项目：只复制缺失文件，绝不覆盖项目已有文件。
4. 由可信主 Agent 管理员运行完整治理状态与验证命令；普通 Agent 不得读取完整 registry 或 Agent 名册。
5. Web/移动端使用者请按 [远程 MCP 快速入门](REMOTE_MCP_QUICKSTART.md) 部署服务，并为每个 Agent 配置独立凭据。
6. 在临时工作区测试允许与拒绝的操作，再处理重要项目数据。

本仓库仍是开发中的项目。存在适配器文件、通过源码级测试或提供可下载部署包，都不能证明每个宿主都会将所有工具调用实际派发给 ArborRelay。仍需进行真实宿主集成测试。

## 安全边界

ArborRelay 是针对经其 Hooks 与工具路由的操作执行治理的机制，**不是操作系统级沙箱**。它无法控制绕过 ArborRelay 的原生工具、Shell 进程、浏览器操作或连接器。对于不可信或高保障环境，应结合 OS 用户隔离、文件系统 ACL、进程隔离、网络出口控制、签名策略与防篡改审计存储。

凭据代理是一项便利性/安全边界，不保证能够阻止所有间接泄露渠道。不要宣称它能让秘密绝不外泄。

## 测试

运行本地检查（Python 3.12、Node.js 24；后者用于 DSH 进程测试）：

```bash
python -B -m unittest discover -s tests -v
python -B kimi-plugin/assets/template/release_checks.py
```

回归测试使用一次性临时目录与合成凭据，绝不应要求用户提供真实密码、令牌或生产数据。本地回归通过不等于实际宿主完整拦截。


## 许可

本项目采用基于 MITNC-1.1 并附永久指定主体排除条件的 [ArborRelay 组合许可](LICENSE)，公开源码但不是符合 OSI 定义的开源许可。当前是开发源码快照，依赖治理前必须验证实际宿主集成。包内无生产凭据或治理状态。

## 公开源码边界

此版本为洁净源码开发候选，仅在**全新测试工作区**使用，不会自动迁移旧安装。登记簿命名空间与环境变量已改名为 ArborRelay；`worktree_id`、`worktree` 等数据模型字段/角色名因协议兼容性保留。适配器源码或测试通过不代表真实宿主拦截所有文件操作。原生宿主工具及 Windows 凭据代理在实际使用前必须单独验证。

## 持久记忆与 Proton Mail

本项目附带可选的[本地记忆索引](kimi-plugin/assets/template/memory/README.md)、[记忆检索 Skill](kimi-plugin/skills/memory-recall/SKILL.md) 和 [Proton Mail Skill](kimi-plugin/skills/proton-mail/SKILL.md)。记忆由可信宿主限定范围、源于已审核记录；索引不授予权限。Proton Mail 使用已获授权的现有访问，而非自动注册账号。上述模块尚未在真实宿主验证。

许可限制优先于所有历史适配器和示例，包括 Claude 适配器：保留仅供技术参考，并不允许向排除主体提供代码或产物。
