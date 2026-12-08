# Hermes 结构化 KVM 工具设计

> 冻结设计记录：实现后来允许带缩进的单个 JSON 文档，不再要求仅一行，仍严格检查大小/退出码/信封。修复与当前能力边界见 [开发沿革](../../development/history-and-decisions.md)。

## 目标

飞书和微信中的 Hermes 可以观察修复循环、查询计划、获取截图和急停，但不能获得任意终端、文件读取、代码执行、电脑控制、控制器 planner/approver 或 Zero SSH 权限。

## 边界

- Hermes 网关继续使用专用 `pi3-kvm-hermes` 账号。
- 该账号只属于 `pi3-kvm-hermes`、`pi3-kvm-media` 和 `pi3-kvm-emergency`。
- 飞书和微信仅启用 `web`、`memory`、`session_search`、`clarify` 与 `visual-repair` MCP。消息附件仍可作为当轮模型输入，但不开放读取本地路径的 `vision` 工具，也不开放可写技能文件的 `skills` 工具。
- `terminal`、`file`、`code_execution`、`browser`、`computer_use`、`delegation` 和 `cronjob` 不出现在两个消息平台的工具集合中。
- `visual-repair` MCP 只暴露 `kvm_status`、`kvm_screenshot`、`kvm_observe`、`kvm_plan_status` 和 `kvm_stop`；每个工具映射到一个固定的根拥有命令。
- MCP 不暴露 approve、reject、execute、SSH、URL、路径或任意 argv 参数。

## 数据流

Hermes 调用结构化 MCP 工具；MCP 以固定 argv 调用 `repair-tool`；`repair-tool` 连接只读的 `repair.sock`，急停例外地连接独立 emergency socket。截图只允许读取 `/var/lib/pi3-kvm-capture/captures` 下不超过 4 MiB 的普通 PNG/JPEG/GIF/WebP 文件，并以 MCP image content 返回。

## 失败行为

未知工具、额外参数、非四位计划号、非单行或超过 64 KiB 的命令响应、异常 JSON、越界截图路径和超大截图均失败关闭。工具配置脚本只修改 `mcp_servers.visual-repair` 与 `platform_toolsets.feishu/weixin`，其他模型和频道配置保持不变。生产配置固定由 root 写入 `/etc/pi3-kvm/hermes-config.yaml`，再由 systemd 只读绑定到 Hermes 的 `HERMES_HOME`，运行账号不能篡改配置或原子更新临时文件。

## 验证

- 单元测试证明每个 MCP 工具只产生预定 argv。
- 配置测试证明危险工具集不在飞书/微信工具列表中。
- Hermes 实机 `mcp test` 能发现且调用五个工具。
- 实机工具列表中飞书/微信无 terminal、file、code_execution、browser、computer_use、delegation、cronjob、vision 或 skills。
- `pi3-kvm-hermes` 实机无法连接 planner/approver socket，也读不到 Zero 私钥。
