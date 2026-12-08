# Zero USB HID 键盘 MVP 设计

## 目标

在 Raspberry Pi Zero 2 W 上运行一个仅供本机使用的键盘服务。Pi 3B+ 或管理员通过 SSH 执行 `kbdctl`，Zero 随即通过 USB Gadget 向目标电脑发送真实 HID 键盘报告。

## MVP 范围

支持：

- `kbdctl press DEL`
- `kbdctl press F2`
- `kbdctl combo CTRL ALT DELETE`
- `kbdctl type "hello world"`
- 美式键盘布局下的 ASCII、常用功能键、修饰键和组合键

不包含：鼠标、虚拟 U 盘、USB 网卡、中文字符、远程 TCP/HTTP 接口、系统升级或新软件包依赖。

## 架构

1. `zero-kbd-gadget`：使用内核 ConfigFS 创建单一 USB HID Keyboard Gadget，成功后产生 `/dev/hidg0`。
2. `zero-kbd-service`：Python 标准库常驻进程，监听 `/run/zero-kbd.sock`，串行处理命令并写入 `/dev/hidg0`。
3. `kbdctl`：命令行客户端，通过 Unix Socket 把 `press`、`combo` 或 `type` 请求交给服务。
4. systemd：先启动 Gadget，再启动键盘服务；服务不监听网络端口。

数据流：

```text
Pi 3B+ / 管理员
      │ SSH
      ▼
kbdctl ── Unix Socket ──> zero-kbd-service ──> /dev/hidg0
                                                   │ USB OTG
                                                   ▼
                                               目标电脑
```

## 命令协议

客户端向 Unix Socket 发送一行 UTF-8 JSON，服务返回一行 JSON。

请求示例：

```json
{"command":"press","keys":["DEL"]}
{"command":"combo","keys":["CTRL","ALT","DELETE"]}
{"command":"type","text":"hello world"}
```

成功返回 `{"ok":true}`；未知按键、非 ASCII 字符、超长输入或 Gadget 未就绪时返回 `{"ok":false,"error":"..."}`，客户端使用非零退出码。

## HID 行为与安全边界

- 每个按键动作都发送“按下报告”，随后发送全零“释放报告”。
- 即使请求失败，也在 `finally` 路径尝试释放全部按键，避免卡键。
- 服务单线程串行写 HID，避免两条 SSH 命令交叉。
- 服务以 root 身份访问 `/dev/hidg0`；Socket 所属组设为现有的 `wuxiu` 用户组、权限为 `0660`，不创建新用户或新组，也不开放 TCP 端口。
- 单次 `type` 限制为 1,024 个 ASCII 字符，防止误传大段数据。
- 不执行来自请求的 shell 命令，不支持宏脚本语言。

## 文件职责

- `/usr/local/lib/zero-kbd/keymap.py`：按键名称与 ASCII 到 HID usage 的纯映射。
- `/usr/local/lib/zero-kbd/service.py`：协议校验、串行队列和 HID 报告写入。
- `/usr/local/bin/kbdctl`：SSH 下使用的命令行客户端。
- `/usr/local/sbin/zero-kbd-gadget`：创建/撤销 ConfigFS Gadget。
- `/etc/systemd/system/zero-kbd-gadget.service`：Gadget 启动顺序。
- `/etc/systemd/system/zero-kbd.service`：本地键盘服务。

## 测试与验收

部署前测试：

1. 映射测试先失败，证明尚未实现对应键值。
2. 使用临时文件代替 `/dev/hidg0`，验证 `press`、`combo`、`type` 生成的 8 字节报告及释放报告。
3. 验证未知按键、中文字符和超长输入被拒绝。

目标机验收：

1. `systemctl` 显示 Gadget 与服务均为 active。
2. `/sys/class/udc` 非空，`/dev/hidg0` 存在。
3. 目标 Windows/BIOS 识别为标准 USB 键盘。
4. `kbdctl type "hello"` 在记事本输入 `hello`。
5. `kbdctl press F2`、`kbdctl press DEL`、`kbdctl combo CTRL ALT DELETE` 能发送对应报告。
6. 连续执行命令后无修饰键卡住。

## 当前设备约束

- 实际硬件经 `/proc/device-tree/model` 识别为 Raspberry Pi Zero 2 W Rev 1.0。
- 当前运行的 v7 内核包校验通过；不再升级系统，也不执行 `autoremove`。
- microSD 写入链路出现过可复现的文件校验异常。部署只写入少量脚本和服务文件；部署后必须逐文件校验。若校验不一致，立即停止并建议更换已完整检测的 microSD，不重启设备。
