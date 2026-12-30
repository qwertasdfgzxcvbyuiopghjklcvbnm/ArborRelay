# 本地凭据守卫

## 用途

凭据守卫用于让 Agent 请求登录，而不把密码返回给 Agent。守卫在独立本机进程中读取 DPAPI 密文账号文件，仅在进程内解密所选账号，并直接输入用户名和密码。默认只填写，不提交表单。

## 准备

1. 用户在 `.governance/accounts/accounts.json` 中本地填写账号；它只作为显式迁移源，不会被 Broker 在正常请求中读取。
2. 将 `tools/credential-policy.example.json` 复制为 `.governance/accounts/credential-policy.json`，按实际网站调整窗口标题和域名后缀。
3. 首次使用前，由用户在本机显式运行 `tools\\credential-broker.exe migrate --confirm --retire-plaintext`，并在 Broker 弹出的 Windows 确认对话框中点击“确定”。仅有 `--confirm` 命令行参数不够；非交互会话一律拒绝迁移。Broker 使用 Windows DPAPI `CurrentUser` 保护用户名、密码和备注，写入 `.governance/accounts/accounts.dpapi.json`，回读验证后才尝试退役明文源。
4. Agent 必须先说明服务、用途和目标窗口，不得把密码写入用途或日志。

### 更新账号与备份恢复

- 更新凭据时，用户重新创建/编辑明文 `accounts.json`，然后运行 `tools\\credential-broker.exe migrate --confirm --replace --retire-plaintext`。覆盖前会先备份现有 DPAPI 密文文件为带时间戳的 `accounts.dpapi.json.backup-*.json`；没有 `--replace` 时拒绝覆盖。
- 恢复时，用户将此前备份的密文文件复制回 `accounts.dpapi.json`，并确认当前 Windows 用户与原加密用户相同。DPAPI `CurrentUser` 密文不能由其他 Windows 用户解密。
- `--retire-plaintext` 会在验证密文后尝试覆盖并删除明文源，但 SSD 磨损均衡、云同步、快照和备份可能保留旧副本；普通文件覆盖/删除不保证安全擦除。请在迁移前由用户自行决定并完成所需备份。
- Broker 的正常 `request`/`fill` 只读取 DPAPI 密文存储。密文缺失、损坏、篡改、版本不支持、用户 SID 不匹配或 DPAPI 解密失败时一律 fail closed，绝不回退读取明文 `accounts.json`。
- 明文迁移解析和 DPAPI 解密会在进程内短暂形成 .NET 字符串；字节缓冲区会尽力清零，但 .NET Framework 不可变字符串的生命周期无法保证立即擦除。DPAPI 保护静态数据，不隔离同一 Windows 用户身份下可任意执行代码的恶意进程。
- 不要提交真实的明文账号源、DPAPI 密文文件或备份。根目录 `.gitignore` 会忽略这些本地文件。

## 调用流程

先申请一次性请求，可按网址、软件名或账号别名定位：

```bat
tools\credential-broker.exe request --url "https://请替换为实际网址/" --purpose "登录并只读浏览" --target-title "请替换为实际登录窗口标题"
```

不同网址应使用完整 URL 区分，例如 `--url "https://请替换为实际网址/"`；桌面软件可使用 `--software "请替换为实际软件名"`。如果对应网站或软件没有账号，守卫会返回“请用户新增账号”，Agent 应向用户报告，不能尝试读取 accounts.json 自行补充。

输出只包含请求编号、服务、有效期和 `secretReturnedToAgent=false`，不包含用户名或密码。

用户或获授权的控制端聚焦用户名输入框后，执行：

```bat
tools\credential-broker.exe fill --request-id "上一步返回的编号"
```

守卫会检查：

- 请求是否存在、未使用、未过期且签名有效；
- 服务和账号别名是否存在；
- 当前前台窗口标题是否符合策略；
- 网站账号是否同时配置 HTTPS 网址、`requireHost=true` 和非空允许域名后缀；网站账号不能关闭域名验证；
- 当前窗口是否属于支持的浏览器进程，且 UI Automation 能唯一识别浏览器地址栏；
- 地址栏当前地址是否为 HTTPS，主机和端口是否符合账号及策略。

检查通过后，守卫会在输入前及输入过程中反复确认目标窗口、浏览器主机和端口仍符合策略；它要求当前焦点控件是非密码输入框、后一个控件被 UI Automation 明确标记为密码框。守卫优先使用 UI Automation `ValuePattern` 写入已验证控件；控件不支持时才使用键盘输入，并在每个字符前复核前台窗口、浏览器地址和焦点控件。任何焦点变化、导航变化或控件识别失败都会拒绝继续。一次性请求在开始触碰 UI 前先消费，因此即使输入中断也必须重新申请，避免崩溃后重放。全程不提交表单。请求编号 90 秒内有效且只能使用一次。

## 安全边界

- 不使用剪贴板，不在标准输出、命令行参数、审计日志或会话摘要中写入秘密。
- 网站凭据只允许 HTTPS；URL 用户信息不被接受。无法识别受支持浏览器进程或唯一地址栏时，守卫拒绝输入。
- 账号、策略、一次性请求、签名密钥和审计文件会检查重解析点/符号链接及硬链接别名；读取敏感文件时会检查实际打开文件句柄。
- Broker 在读取账号和策略前，会将凭据目录、账号文件和策略文件的 DACL 收敛为仅当前 Windows 用户与 SYSTEM 可访问，并在设置后重新读取验证；Broker 状态目录、签名密钥、请求和审计文件也使用受限目录 ACL。无法设置或验证 ACL 时 fail closed。
- `ARBORRELAY_ACCOUNTS`、`ARBORRELAY_LEGACY_ACCOUNTS`、`ARBORRELAY_CREDENTIAL_POLICY` 和 `ARBORRELAY_BROKER_STATE` 仅用于显式 `--self-test` 沙箱；普通 `request`/`fill` 不接受这些进程环境变量，避免 Agent 通过环境变量重定向账号或策略。
- Broker 错误响应会隐藏本地文件路径、常见令牌格式和类似 `password=...` 的秘密字段；未知异常只返回通用错误。
- DPAPI 密文存储仅允许当前 Windows 用户解密，且 Broker 在进程内解密；它不隔离同一 Windows 用户下可任意执行代码的恶意进程。
- 允许域名后缀只用于校验账号配置的目标主机是否在策略范围内；实际填写时，浏览器地址栏的主机名和端口必须与该账号 URL 完全一致，不接受同一允许后缀下的其他子域名。域名后缀匹配同时拒绝 `example.com.evil.example` 之类伪装后缀。
- 窗口标题仍可能被伪造，用户应核对目标窗口和网址。
- 同一 Windows 用户下的恶意进程仍可能读取本地文件或拦截键盘输入。守卫减少 Agent 直接接触密码的机会，但不是系统级安全沙箱。
- 真实账号文件和策略不得进入公开仓库。自测只使用虚假密码。

## 自测

设置 `ARBORRELAY_BROKER_TEST_SANDBOX`，并确保 `ARBORRELAY_ACCOUNTS`（DPAPI 密文）、`ARBORRELAY_LEGACY_ACCOUNTS`（虚假明文迁移源）、`ARBORRELAY_CREDENTIAL_POLICY` 和 `ARBORRELAY_BROKER_STATE` 四个独立路径都位于该沙箱内后运行：

```bat
tools\credential-broker.exe --self-test
```

自测要求账号、策略和状态目录全部位于独立临时沙箱，并验证沙箱与生产路径隔离、HTTPS/域名策略、审计用途秘密拦截、硬链接别名拒绝、错误窗口拒绝和一次性请求。CI 会跳过真实桌面 UI 自动化，因此通过自测不代表已验证真实浏览器地址栏或桌面填充流程。测试只使用虚假凭据，不提交表单。
