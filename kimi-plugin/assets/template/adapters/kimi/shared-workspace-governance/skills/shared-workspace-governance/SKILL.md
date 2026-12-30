---
name: shared-workspace-governance
description: 在多级分工作区认领、共管、检查层级写入、使用 Agent 回收站、收编上下级或共享跨平台压缩上下文时使用。
---

# 共享工作区治理

先读取工作区 `AGENTS.md` 与 `宪法.md`。实际文件在 `主工作区`，中央状态在 `.governance/state/registry.json`。普通 Agent 使用稳定 `WORKSPACE_AGENT_ID`，不得冒用其他身份。

- `claim --name <名称>`：只有宿主捕获的本会话首个明确表达工作区授权意图的用户提示词明确授权并点名目标工作区时（不一定是聊天首句），才能创建新的顶级工作区，或认领已有工作区并与原负责 Agent 共管。已有节点按完整路径或唯一名称解析；同名节点跨分支时必须使用完整路径。共管不需要主 Agent 二次审批，但不得跨越既有顶级分支。此前不含授权意图的普通讨论不占用授权位置；后续提示词和 Agent 自报内容不能补发、扩大或替换已锁定的授权。会话编号必须来自宿主可信上下文（`WORKSPACE_HOST_SESSION_ID`，兼容宿主明确注入的 `WORKSPACE_SESSION_ID`）；不得从其他会话复制编号或把模型提供的 `--session-id` 当作授权凭据。
- `create-workspace --parent <节点> --name <名称>`：在管理范围内建立下级空间；同样必须由宿主捕获的会话首个明确表达工作区授权意图的提示词明确授权并点名新工作区。
- `check --path <路径>`：检查读写。主工作区内部均可读取，写入只沿授权节点向下生效。
- `move-path`：重命名、移动或覆盖普通文件；`move-node` 整体迁移节点子树并同步目标根节点的直接上级、登记和后代标记，其他分支不变，禁止把下级提升为顶级工作区。
- `uninstall-workspace --confirm`：仅在明确允许配置和外部环境确认后调用外部卸载命令；dry-run 仅生成并验证计划，不执行删除。
- `delete-workspace --node <节点> --confirm --mode <模式>`：`recursive` 删除整棵子树；`single-delete-files` 仅摘除本节点并删除工作文件；`single-move-files` 仅摘除本节点但把工作文件移到上级目录。主工作区根目录统一报错“不允许删根节点”。
- 每个节点自动生成受保护的圆树，包含 `可视化.html`、`可视化服务.js`、`package.json` 和启动脚本；夹角动态调整，拥挤分支显示“...”，点击圆节点打开文件夹，模型不得自行编写或覆盖。
- 页面支持拖拽和移动按钮，通过 `/api/move` 实际迁移目录与文件；右上角垃圾桶通过分步确认和 `/api/delete` 选择递归删除、删除工作文件或保留文件。
- `recycle` 与 `restore`：使用执行者自己的 Agent bin；恢复覆盖前先回收现有内容。
- `clean`：只清理过时日志或指定一次性工作目录中的文件；`clean-auto` 默认 dry-run，只有 `--execute` 或 `autoCleanOneTimeOnStop=true` 才执行，活动会话文件、依赖目录和链接始终排除。
- `download`：下载到授权空间，禁止秘密外发。
- `register-agent`、`assign`：由主 Agent 在用户明确同意后执行；它们不能替代首个授权意图提示词对 Agent 创建／认领工作区权限的授权。
- `regroup --parent <上级节点> --plan <计划JSON>`：上级管理者按用户指示新增中间 Agent，将指定下级的完整子树分别挂载到其下；未点名的分支不变。计划 `groups` 每项包含 `worktree`、`members`，可选 `workspace`、`function_id`、`platform`。
- 收编后运行 `verify`，检查目录、登记、后代标记和上下级关系。

电脑接管只允许受检模块，拒绝任意文件系统、进程、网络、动态求值、额外模块、秘密值和越权路径。

同一功能跨平台使用同一 `function_id`。收尾前在授权空间写压缩草稿，用 `context-save` 覆盖共享 `latest.md`；`context-load` 读取，`context-status` 检查保存状态。只保留目标、决定、当前状态、关键路径、待办、重要错误和下一步，不写完整对话或秘密。Stop 对未登记身份、当前会话未保存、`stop_hook_active` 和异常均返回 2，不得静默放行。

统一命令形式：`<Python> <工作区>/.governance/governance.py <子命令> ...`。普通 Agent 的 `--agent-id` 必须与受控身份一致，不得传 `--main`。
