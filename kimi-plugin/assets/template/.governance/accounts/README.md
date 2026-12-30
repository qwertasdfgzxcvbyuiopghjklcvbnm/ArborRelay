# 本地账号凭据目录

## 直接编辑 accounts.json

本目录中的 `accounts.json` 是用户编辑模板。直接修改其中的占位内容，不要把真实凭据粘贴到聊天中。

本目录保持可见，便于用户编辑；可见不代表公开。凭据守卫首次读取前会将目录及账号文件的 DACL 收敛并验证为仅当前 Windows 用户和 SYSTEM 可访问；策略文件也会单独执行相同检查。无法设置或验证时拒绝读取。该 ACL 不是加密，也不能隔离以同一 Windows 用户身份运行的 Agent 或其他进程。

## 网址账号格式

不同网址必须分别使用完整 URL 和对应密码，不能只按服务类别共用匹配。

```json
{
  "id": "website-account-a",
  "service": "website",
  "url": "https://请替换为实际网址A/",
  "software": "",
  "username": "替换为网址A的账号",
  "secretType": "password",
  "secret": "替换为网址A的独立密码",
  "notes": "仅用于网址A"
}
```

`url` 必须使用完整 HTTPS 地址。其他网址应复制该条并改为各自的 URL、账号和密码。

## 软件账号格式

```json
{
  "id": "software-account-a",
  "service": "software",
  "url": "",
  "software": "请替换为实际软件名A",
  "username": "替换为软件A的账号",
  "secretType": "password",
  "secret": "替换为软件A的独立密码",
  "notes": "软件账号使用 software 字段匹配"
}
```

网页和桌面软件都有的服务，可以同时填写 `url` 和 `software`。

## 字段说明

- `id`：账号别名；同一服务的多个账号之间必须唯一。
- `service`：服务类别，由用户按需要命名。
- `url`：网站地址；网页账号必填。
- `software`：软件名称；桌面软件账号必填。
- `username`：邮箱或用户名。
- `secretType`：秘密类型，例如 `password`、应用专用密码或令牌。
- `secret`：长期密码、应用专用密码或令牌，不建议填写主密码。
- `scopes`：可选，令牌权限范围。
- `expiresAt`：可选，令牌有效期，格式为 `YYYY-MM-DD`。
- `notes`：用途和其他非秘密说明。

## 凭据策略

`credential-policy.json` 决定哪些网址或软件允许使用凭据。模板已直接提供，可按实际登录页面修改窗口标题和域名后缀。

Agent 可以按 `url`、`software` 或账号别名申请一次性请求。找不到对应网址或软件时，守卫会返回“请用户新增账号”，Agent 应向用户报告，不能读取 `accounts.json` 自行补充。

## 重要安全建议

- 优先使用最小权限、短期令牌或应用专用密码，不使用主密码。
- 密码、2FA/TOTP 密钥和恢复码不要放在同一个文件中，恢复码应离线另行保存。
- 不要通过聊天、邮件或公开仓库发送真实凭据。
- 使用完成后及时撤销或轮换令牌，并删除不再需要的本地秘密副本。
- 可见性和 ACL 不是加密。此目录降低误读风险，但不能防止同一用户下的恶意进程读取。

## 发布前检查

根目录 `.gitignore` 已排除本目录。发布模板只含占位内容。执行公开提交前仍应人工检查暂存区，确保没有真实 `accounts.json`、令牌、Cookie、私钥或恢复码。
