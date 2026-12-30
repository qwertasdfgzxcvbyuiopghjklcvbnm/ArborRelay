# MCP 会话生命周期

## 设计原则

ArborRelay 的 MCP transport session 只保存服务端的会话标识与已认证 Agent 身份绑定，不保存对话上下文、推理过程或 Agent 的压缩摘要。上下文由宿主 Agent 运行时管理；ArborRelay 不应以会话清理的方式干预 Agent 的上下文压缩与延续。

## 生命周期

- MCP session 不设空闲 TTL。
- 不设置每 Agent 或全局 session 数量上限。
- 不按“最早创建”淘汰会话。
- 不在请求路径上自动清理会话。
- 客户端可以通过经过身份认证的 `DELETE /mcp` 请求，并携带 `Mcp-Session-Id`，显式结束自己所属的会话。
- 不允许一个 Agent 关闭另一个 Agent 的会话。
- 服务进程重启会清空当前进程内的 transport session registry；客户端需要重新执行 MCP initialize。该行为是传输层重连，不应被描述为清除或压缩 Agent 对话上下文。

## 与访问令牌的区别

OAuth access token 的有效期属于认证凭据轮换策略，与 MCP session 生命周期不同。令牌过期时客户端应重新认证；不应因此主动删除仍存在的 MCP session。若宿主要求 session 与 token 绑定，需单独设计安全的重新认证/续接机制，不得以隐式 session 淘汰代替。

## 资源管理

不能通过无提示地删除活跃会话来限制内存。若未来需要资源保护，应优先提供可观测指标、管理员告警、连接速率限制和明确的容量错误；任何强制终止策略都必须是显式、可配置、可审计，并且不能伪装成普通 TTL 清理。
