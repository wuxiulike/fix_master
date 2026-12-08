# Raspberry Pi Zero SH1106 OLED 改造设计

日期：2026-08-30  
目标主机：`192.168.1.134`（`wp-pi-zero`）

## 背景与实机结论

此前按错误型号实现了 ST7789 240×240 彩色 LCD 驱动，使用 `DC=GPIO25`、`RST=GPIO27`、`BL=GPIO24`、SPI mode 0 / 40MHz，因此实体屏始终黑屏。

用户确认实际硬件为 Waveshare/Spotpear 1.3inch OLED HAT：

- 控制器：SH1106
- 分辨率：128×64
- 显示颜色：蓝色单色
- 默认接口：4-wire SPI
- SPI0/CE0：SCLK=GPIO11、MOSI=GPIO10、CS=GPIO8
- DC=GPIO24
- RST=GPIO25
- OLED 自发光，没有背光引脚
- 摇杆与 KEY1/2/3 引脚与现有面板模型一致

官方 SH1106 示例已在实机完整运行并短暂显示，证明 OLED、接线、SPI 和控制器可工作。示例退出后屏幕熄灭，原因是进程释放复位引脚；常驻服务必须在运行期间保持 RST 为高。

硬件依据：

- <https://spotpear.com/index/product/detail/id/165.html>
- <https://spotpear.com/index/study/detail/id/157.html>
- <https://files.waveshare.com/upload/4/46/1.3inch_OLED_HAT_User_Manual_EN.pdf>

## 目标

1. 用轻量 SH1106 驱动替换错误的 ST7789 驱动。
2. 保留现有面板状态采样、菜单、按键与安全操作逻辑。
3. 空闲页优先显示 IP、CPU、内存、磁盘、温度和 USB 配置。
4. 面板服务开机自启，并持续显示，不在初始化后熄灭。
5. 不改动键盘、鼠标、USB Gadget、ISO 或网络配置的既有行为。

## 非目标

- 不引入动画、自动轮播、中文字体或灰度显示。
- 不引入 `luma.oled`、`numpy`、`smbus` 或 `gpiozero` 作为生产运行依赖。
- 不重构与显示无关的键盘、鼠标、USB profile 或 Pi 3 采集代码。
- 本次诊断安装的 `python3-numpy` 和 `python3-smbus` 不参与生产服务；是否卸载不属于本次改造。

## 驱动设计

新增 `work/zero-kbd/src/sh1106.py`，提供与当前面板服务相同的最小接口：

- `initialize()`：申请 DC24、RST25，执行硬件复位和 SH1106 初始化；运行期间保持 RST 为高。
- `display(image)`：只接受 128×64 图像，转换为 SH1106 的 8 页、每页 128 字节缓冲并发送。
- `close()`：让面板进入关闭状态后释放 GPIO；正常服务运行期间不会调用。

SPI 使用已经在实机官方示例中点亮屏幕的参数：

- bus 0 / CE0
- mode 3
- 1MHz

驱动只依赖现有 `lgpio` 和 `spidev`。Pillow 继续由渲染层使用。旧 `st7789.py` 及其专属测试删除，防止后续维护者再次选择错误硬件。

## 面板服务与数据流

`panel_service.py` 继续承担以下职责：

1. 每秒读取本机 IP、CPU、内存、磁盘和温度。
2. 读取 USB profile 与待审批状态。
3. 把按键事件交给现有 `PanelModel`。
4. 根据当前页面生成 128×64 单色 Pillow 图像。
5. 数据变化、按键事件或最长 5 秒间隔时刷新 OLED。

显示驱动不读取系统状态，也不执行 profile 命令。面板模型不访问 GPIO。现有组件边界保持不变。

## 界面设计

采用用户批准的“状态优先”布局和英文缩写。空闲页目标内容为：

```text
ZERO KVM       SAFE
IP 192.168.1.134
CPU 18%   MEM 42%
DSK 62%   TMP 46C
USB HID+NET / WIN
OK:MENU   K3:SAFE
```

实际文本按 128 像素宽度截断或压缩，但不得隐藏 IP、资源百分比和当前 USB profile。

菜单共六项：`SAFE`、`WIN ISO`、`UBUNTU ISO`、`OS LINK`、`STATUS`、`POWER`。屏幕采用滚动窗口，只展示当前可见项目；选中项反白。

确认页显示动作名称和 `HOLD K2 1.5S`。KEY1 或短按 KEY3 取消并返回状态页。

## 按键行为

保持既有映射：

- 摇杆上下：进入菜单并移动选项
- 摇杆按下或 KEY2：选择
- KEY1 或短按 KEY3：返回状态页
- 长按 KEY2 至少 1.5 秒：确认危险操作或批准待处理计划
- 长按 KEY3 至少 1.5 秒：立即释放键鼠并切回 SAFE

紧急 SAFE 在所有页面生效，并清除本地待确认状态。

## 故障处理

- 初始化或刷新异常必须进入日志并使服务以失败状态退出，由 systemd 按现有策略重启。
- 显示异常不得触发 ISO、OS Link、网络或 USB profile 变更。
- 外部状态文件缺失或无效时继续使用现有安全回退值，不复用陈旧状态。
- 服务关闭时尝试关闭 OLED；关闭失败不得阻止释放 SPI/GPIO。

## 测试设计

先写失败测试，再实现代码。

驱动测试覆盖：

- DC24、RST25 引脚申请与复位顺序
- 完整 SH1106 初始化命令序列
- 128×64 单色图像到 8×128 页缓冲的位映射
- 页面地址、列偏移和数据发送顺序
- 非 128×64 图像被拒绝
- 关闭时 OLED 关闭命令和资源释放行为

面板测试覆盖：

- 主程序设置 SPI bus 0 / CE0、mode 3、1MHz
- 所有页面输出 128×64 单色图像
- 状态文本、菜单滚动、选中反白和确认提示不越界
- 原有刷新节流、按键、紧急 SAFE 和 profile 命令测试保持通过

## 部署与回退

1. 在 Zero 上备份当前面板驱动、服务代码、systemd unit 和校验清单。
2. 停止 `zero-kvm-panel.service`；不停止或重启 USB Gadget、键盘、鼠标服务。
3. 部署 SH1106 驱动和面板服务，校验文件哈希。
4. 启动并启用面板服务，检查日志和 GPIO/SPI 状态。
5. 若失败，只回退面板相关文件并恢复原服务状态。

## 实机验收

完成条件：

1. OLED 连续显示至少 60 秒不熄灭。
2. Zero 重启后面板服务自动启动并亮屏。
3. IP、CPU、内存、磁盘、温度和 USB profile 可读。
4. 摇杆菜单、返回、选择和长按确认可用。
5. 长按 KEY3 能释放键鼠并切回 SAFE。
6. 面板服务日志无运行时错误。
7. 记录面板进程 CPU/RSS 与系统剩余内存、磁盘空间。

