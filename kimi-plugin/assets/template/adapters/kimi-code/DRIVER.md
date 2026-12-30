# Kimi Code 接入驱动

Kimi Code 与 Kimi 桌面运行时复用同一个插件源，避免重复插件 ID：

`adapters/kimi/shared-workspace-governance`

插件版本为 `1.2.3`，包含技能、会话开始加载及两条钩子：

- `PreToolUse`：`py -3 -B ./hooks/pre_tool_guard.py`，对工具调用执行允许或拒绝检查。
- `Stop`：`py -3 -B ./hooks/context_stop.py`，提醒保存共享压缩上下文。

这些钩子会自动执行，安装或注册前应由用户审查。需要 Python 3，并确保 Windows 的 `py -3` 可用。

## 官方隔离验证方式

可以使用 Kimi 官方 `kimi-daimon` 命令，将插件安装到一个独立的 Kimi Code home，不改动正在使用的宿主配置：

```bat
kimi-daimon kimi-plugin install "<插件源绝对路径>" --home "<独立测试home绝对路径>" --json
```

安装后检查 `<独立测试home>/plugins/installed.json`，确认插件 `enabled: true`，并核对受管副本与插件源哈希一致。

## 正式使用

将同一插件源注册到 Kimi 个人插件市场后，在插件页“个人”页签点击＋安装。安装后由宿主热加载，不需要重启客户端。

## 当前验证边界

本适配器已通过当前插件规范校验、官方 CLI 隔离 home 安装及安装后钩子进程测试。运行时是否会自动派发 `PreToolUse` 和 `Stop` 事件，仍须在正式宿主中观察，不能仅凭文件存在或安装成功就宣称全部硬约束已生效。
