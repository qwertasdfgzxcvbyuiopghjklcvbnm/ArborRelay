# ArborRelay — 多 Agent 工作区治理

[简体中文](README.md) · [English](README.en.md)

> 简体中文是本项目默认文档语言。英文及其他语言版本作为本地化译本维护；如不同语言表述不一致，以本文件及项目实际实现为准。平台能力和集成状态可能变化，部署前请核实对应平台的最新文档。


**ArborRelay 是面向 AI Agent 的工作区治理层。** 它让多个 AI 平台共享项目空间，同时明确、按范围并可审计地控制写入权限。

ArborRelay 不是 Agent 编排器，也不替代 Claude、ChatGPT、Kimi、Gemini、Codex、Qoder 或其他模型。它只治理接入宿主通过 ArborRelay 路由的文件与工作区操作。

## 为什么需要 ArborRelay

当多个 Agent 同时参与一个项目，难点不再只是生成代码，而是协调谁能修改哪些文件、让不同 Agent 延续彼此的工作，并避免意外覆盖，同时保留有价值的知识共享。

ArborRelay 遵循四项原则：

1. **默认共享读取。** Agent 可以读取其他工作区中的普通项目资料，促进知识共享与协作。
2. **变更受控。** 写入、覆盖、移动、下载、回收、恢复、工作区创建及成员变更均依据治理注册信息检查。
3. **授权源于用户。** 用户可在可信宿主捕获的同一认证会话中，首个明确表达工作区授权意图的用户提示词里（不一定是聊天首句），明确授予创建、认领或共管权限；授权必须核验对象、操作、目标及上下文。Agent 对用户意图的转述、模型可控工具参数或其他普通 Agent 的批准均不能补授权。
4. **凭据保持私密。** 明确配置的凭据目录、环境秘密、令牌、Cookie、私钥及其他秘密文件不得被 Agent 普通读取，也不得进入共享上下文、日志或公开输出。

## 核心能力

- 带父子写入边界的层级工作区。
- **共管：** 若用户在可信会话中首个明确表达工作区授权意图的可信提示词中明确授权并点名已存在的工作区，Agent 可认领该工作区并与原负责人共管，无需主 Agent 批准。
- **一 Agent 一工作区：** 每个 Agent 只能负责一个工作区；同一工作区可以由多个 Agent 共管。上级 Agent 对下级工作区的继承管理权不等于成为下级负责人。新建下级工作区初始不分配负责人，由主 Agent 将独立 Agent 分配给该节点。
- **创建工作区：** 顶层认领、创建子工作区及重新分组，均要求可信宿主捕获的首个明确表达工作区授权意图的用户提示词明确授予创建权限，并在同一条授权意图提示词中写出准确的新工作区名称。
- Agent 身份绑定到宿主会话或每个 Agent 独立的远程凭据；模型可见的工具参数不能选择其他 Agent 身份。
- 以稳定功能编号标识的跨平台任务交接摘要。
- 每个 Agent 独立的回收站、恢复、工作区迁移与可视化工作区树。
- 面向受支持 Windows 桌面工作流的本地凭据代理。
- 面向桌面 Agent 的本地 MCP/原生 Hook 适配器，以及面向兼容 Web/移动客户端的认证远程 MCP。

## Web 与移动端访问

ArborRelay 提供远程 MCP 部署指南，以及可通过本地脚本构建的 `ArborRelay-Remote-MCP.zip` 下载包。部署服务时需配置持久化存储与 HTTPS，再通过兼容客户端的 MCP + Skill/连接器流程接入。

- **Kimi Chat：** Kimi 网页端和移动端插件支持 MCP + Skills；可通过 Kimi Work Plugin Builder 创建/注册个人插件，再安装到 Personal。
- **Claude：** 原有适配器仅作为历史兼容性参考。任何涉及组合许可排除主体的运行或交付均不获授权。
- **ChatGPT：** 自定义 MCP 连接目前仅支持网页端；完整写入能力取决于符合条件的 Business 或 Enterprise/Edu 工作区。Pro 支持读取/获取，不支持完整写入。
- **其他平台：** 只有在核实其当前 MCP 传输方式、认证机制及移动端可用性后，才应使用对应远程 MCP 适配器。

详见 [平台支持](PLATFORM_SUPPORT.md)、[远程 MCP 快速入门](REMOTE_MCP_QUICKSTART.md) 和各平台适配器指南。ZIP 是**服务器部署包**，不是移动应用安装包，也不是预配置插件。远程服务只治理经其 MCP 工具路由的调用，不会拦截无关的原生工具、Shell 或浏览器操作。

## 授权模型

权威规则与示例见 [AUTHORIZATION_MODEL.md](AUTHORIZATION_MODEL.md)。

只有可信宿主集成在模型改写或转述提示之前，捕获原始用户提示事件与真实会话 ID，提示才能作为授权依据。ArborRelay 应保留可核验的可信提示事件，并在同一认证会话中检查首个授权意图提示词是否明确授予对应操作；此前不含授权意图的普通讨论、问题或假设不占用授权位置，后续提示不得补充缺失范围、扩大、替换或重置该授权；不得将模型可控的工具参数或 Agent 转述当作用户授权。会话授权记录不得因上下文压缩或普通运行时长而被误当作新会话。提示摘要用于检测意外篡改，不等于抵御同一操作系统用户下恶意进程的数字签名。

**重要的集成限制：** 标准远程 MCP 不会收到用户聊天提示。远程 MCP 会话 ID 不是 AI 对话的用户提示事件。因此，除非平台提供可信的提示提交回调或另行实现可信宿主桥接，否则 Web/移动端远程连接器无法独立验证用户授权。缺少可信用户提示记录时，必须对普通 Agent 自主认领工作区和创建工作区采取默认拒绝。预先分配的 Agent 仍可使用已分配的写入范围。已认证的主 Agent 管理员可使用独立凭据管理工作区。不得将提示文本作为模型可控的工具参数来绕过此限制。

## 仓库结构

| 路径 | 用途 |
| --- | --- |
| `kimi-plugin/` | Kimi 插件包、Hooks、Skills 与本地化资源 |
| `kimi-plugin/assets/template/` | 复制到受治理项目中的模板文件 |
| `.../adapters/kimi/shared-workspace-governance/governance.py` | 向后兼容的治理 API 与编排门面 |
| `.../adapters/kimi/shared-workspace-governance/host_policy.py` | 宿主命令/工具策略决策，显式注入核心依赖 |
| `.../adapters/kimi/shared-workspace-governance/filesystem_ops.py` | 门面混入的受治理移动、回收、恢复与清理服务 |
| `.../adapters/kimi/shared-workspace-governance/workspace_graph.py` | 工作区图查询与层级不变量 |
| `.../adapters/chatgpt/remote_mcp_server.py` | 认证远程 Streamable HTTP MCP 服务 |
| `.../adapters/chatgpt/mcp_server.py` | 本地 stdio MCP 适配器 |
| `tests/test_security_regressions.py` | 安全与授权回归测试 |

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

回归测试使用一次性临时目录与合成凭据，绝不应要求用户提供真实密码、令牌或生产数据。本地回归通过不等于实际宿主完整拦截。


## License

Source-available under the [ArborRelay Combined License](LICENSE), derived from MITNC-1.1 with a permanent named-party exclusion; not OSI open source. This is a development release; verified host integration is required before relying on enforcement. No production credentials or state are bundled.

## Public release boundary

This distribution is a clean-source development candidate. Use only a **new test workspace**; it does not migrate earlier installations automatically. The registry namespace and environment variables have been renamed to ArborRelay; some data-model field/role names such as `worktree_id` and `worktree` intentionally remain for protocol compatibility. Do not treat adapter source or a green test suite as proof that a host intercepts all file operations. Native host tools and the Windows credential broker must be separately verified before real use.

## Durable memory and Proton Mail

Optional [local memory index](kimi-plugin/assets/template/memory/README.md), [memory-recall skill](kimi-plugin/skills/memory-recall/SKILL.md), and [Proton Mail skill](kimi-plugin/skills/proton-mail/SKILL.md) are bundled. Memory is scoped by a trusted host and derives from approved records; the index grants no permissions. Proton Mail uses authorized existing access, not account automation. These modules are not yet validated against a live host.

License restrictions prevail over all historical adapters and examples, including any Claude adapter: its inclusion is a technical reference only, not permission to send code or artifacts to an Excluded Party.
