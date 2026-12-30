# Windows 驱动

`settings.json` 与 `mcp.json` 使用 Windows Python 启动器 `py -3`，复用同一治理核心。可视化支撑文件由治理核心设置为 Windows 隐藏属性；需要启动或审查时，在文件资源管理器中启用“隐藏的项目”。

Windows 安装器使用系统自带的 .NET Framework，不要求安装额外运行时。实际宿主钩子是否生效仍须逐宿主验证。
