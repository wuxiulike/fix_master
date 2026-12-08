<div align="center">

# Fix Master（v0.2）

**基于 Raspberry Pi Zero 2 W 的 AI 硬件级带外 KVM 工作台**

[![English](https://img.shields.io/badge/Language-English-0d7377?style=for-the-badge)](README.md)
[![简体中文](https://img.shields.io/badge/语言-简体中文-11989a?style=for-the-badge)](README.zh-CN.md)

[![Version](https://img.shields.io/badge/Version-v0.2-blue?style=flat-square)](https://github.com/wuxiulike/fix_master/releases/tag/v0.2)
[![License](https://img.shields.io/badge/License-Non--Commercial%20Only-red?style=flat-square)](LICENSE)
[![Hardware](https://img.shields.io/badge/Hardware-Raspberry%20Pi%20Zero%202%20W-c51a4a?style=flat-square)](docs/RASPBERRY_PI_GUIDE.md)

</div>

---

> **基于 Raspberry Pi Zero 2 W 的 AI 硬件级带外 KVM 工作台：让浏览器与多模态大模型具备“看屏幕、动键鼠手柄、插虚拟安装盘”的物理级计算机操控能力。**

> [!IMPORTANT]
> **许可声明**：本项目采用 **非商业个人学习与研究许可协议**（详见 [LICENSE](LICENSE)）——**禁止任何形式的商业用途，仅供个人学习、学术研究与非营利实验使用**。

---

## 核心能力一览

- **目标机零入侵、零软件安装**：目标主机仅把树莓派识别为标准 HDMI 显示器与标准 USB 外设（键盘、1:1 绝对/相对鼠标、USB Xbox 手柄、只读虚拟安装 U 盘），覆盖 **BIOS / UEFI / 裸机装系统 / 系统崩溃抢修 / 桌面与主机游戏串流** 全周期。
- **低延迟实时画面与控制**：树莓派端 `uStreamer` 硬件 M2M JPEG 编码 + 服务端零缓冲 MJPEG 代理 + 独立持久化 SSH HID 通道（开启 `TCP_NODELAY`），实测端到端按键与手柄延迟 **6–20 ms**。
- **三大场景工作台**：
  - `💿 装系统`：一键挂载 Ubuntu/Windows 只读镜像、重启窗口连按 `DEL` 进 BIOS、AMI 精简 USB、720p EDID、Live 触控注入、AI 自动装机向导。
  - `🔧 维修维护`：树莓派硬件体检、只读诊断白名单、目标机终端快捷命令、截图时间线与 AI 故障诊断。
  - `🎮 打游戏`：USB HID Xbox 手柄（17 键 + 双模拟摇杆）、键鼠长按模拟 + 锁鼠标右摇杆、本机实体手柄自动直通、可循环宏脚本、AI 视觉连续托管。
- **安全与风控边界**：安装/登录密码通过独立安全通道直写树莓派 `/run/zero-kbd.sock`，**绝不经过大模型或日志**；高风险操作强制弹出人工审批门控；任意时刻按 **`F9`** 一键全局急停。
- **无硬件演示模式**：内置交互式虚拟目标机（BIOS → Ubuntu 安装器 → 桌面终端 → 街机小游戏），无需树莓派即可完整体验全部功能。

---

## 系统架构

```mermaid
flowchart LR
    Browser["操作端浏览器\nFix Master Web UI"] <-->|"HTTP / WebSocket / MJPEG"| Server["服务端 (独立主机 / Docker)\nFastAPI + AI 副驾 + SSH HID 桥"]
    Server <-->|"多模态 API"| LLM["大模型\nDeepSeek / OpenAI / Qwen / Gemini / Ollama"]
    Server <-->|"LAN HTTP (uStreamer)\n+ 独立 SSH 控制通道"| Pi["树莓派节点 (Pi Zero 2 W)\nTC358743 + USB OTG Gadget"]
    Pi <-->|"HDMI 采集线 + USB OTG 数据线"| Target["被控目标主机\n(BIOS / Linux / Windows)"]
```

---

## 分端代码与使用说明（请按端查阅）

本项目由 **服务端（Web 工作台 + AI 引擎）** 与 **树莓派端（硬件采集 + USB OTG 复合外设服务）** 两大部分组成，两端的目录结构、部署步骤与排障手册已彻底拆分编写：

| 文档 | 适用对象 | 主要内容 |
| --- | --- | --- |
| **[📘 服务端代码与使用说明](docs/SERVER_GUIDE.md)** | 独立控制机 / 内网服务器 / Docker | 服务端目录架构、Docker Compose / Python 部署、大模型与树莓派配置、三大模式操作流程、安全机制与单元测试 |
| **[📗 树莓派端代码与部署说明](docs/RASPBERRY_PI_GUIDE.md)** | Raspberry Pi Zero 2 W 硬件节点 | 硬件清单与物理接线、树莓派端代码结构（`work/zero-kbd/` + `v02-addons/`）、内核配置、USB Gadget（键鼠/手柄/ISO）、`uStreamer` 低延迟调优与故障排查 |
| **[🙏 开源组件致谢声明](ACKNOWLEDGMENTS.md)** | 开源合规与致谢 | 项目依赖的全部服务端、树莓派端及社区开源组件清单与对应许可证 |
| **[📄 历史硬件研发文档](docs/development/README.md)** | 进阶开发者参考 | v0.1 阶段硬件演进记录、Windows UEFI 镜像构建与实机排障档案 |

---

## 仓库目录总览

```text
fix_master/
├── LICENSE                          # 非商业开源许可协议（禁止商用，仅供个人学习研究）
├── ACKNOWLEDGMENTS.md               # 第三方开源组件致谢与许可证清单
├── README.md                        # 项目总览（本文件）
├── VERSION                          # 当前版本号 (v0.2)
│
├── 【服务端 · Web 工作台与 AI 副驾】 -> 详见 docs/SERVER_GUIDE.md
│   ├── run.py / start.bat           # 服务端启动入口
│   ├── Dockerfile / docker-compose.yml / requirements.txt
│   ├── workbench/                   # FastAPI 后端（config / kvm / agent / api）
│   ├── static/                      # 零构建原生 ES Modules 前端
│   ├── tests/                       # 服务端单元测试（pytest，39 passed）
│   └── zero-kvm-direct-install/     # AI 装机技能提示词、操作手册与辅助脚本
│
├── 【树莓派端 · 硬件 KVM 节点】 -> 详见 docs/RASPBERRY_PI_GUIDE.md
│   ├── work/zero-kbd/               # 核心键鼠、Profile、采集、执行器、systemd 与单测
│   │   └── v02-addons/              # v0.2 新增：USB Xbox 手柄服务、uStreamer/WiFi 低延迟配置
│   ├── work/shared/                 # 受限动作协议与测试向量
│   └── work/pi3-kvm/                # 早期 Pi 3 参考代码（历史归档）
│
└── docs/                            # 分端使用说明与历史硬件研发文档
    ├── SERVER_GUIDE.md              # 服务端代码说明与使用指南
    ├── RASPBERRY_PI_GUIDE.md        # 树莓派端代码说明与硬件部署指南
    ├── development/                 # 历史架构与交接文档
    └── hardware/                    # 硬件实测状态记录
```

---

## 30 秒无硬件体验（演示模式）

```bash
git clone https://github.com/wuxiulike/fix_master.git
cd fix_master
pip install -r requirements.txt
python run.py --open-browser
```

浏览器自动打开 `http://127.0.0.1:8765`，默认进入**演示模式**，无需树莓派即可体验全部界面与操作流。正式接入树莓派请阅读 [📘 服务端说明](docs/SERVER_GUIDE.md) 与 [📗 树莓派端说明](docs/RASPBERRY_PI_GUIDE.md)。

---

## 致谢（Acknowledgments）

本项目站在众多优秀开源项目的肩膀上构建，特别感谢 **FastAPI**、**Uvicorn**、**Paramiko**、**OpenAI Python SDK**、**HTTPX**、**Pillow**、**Pydantic**、**uStreamer（PiKVM）**、**Linux Kernel USB Gadget / TC358743**、**v4l-utils**、**OpenSSH**、**systemd** 以及 **Greenlight** 等开源项目与社区。完整组件清单与上游许可证见 [ACKNOWLEDGMENTS.md](ACKNOWLEDGMENTS.md)。

---

## 许可协议

Copyright (c) 2026 wuxiulike.  
本项目依据 [LICENSE](LICENSE) 发布：**严禁用于任何商业用途，仅供个人学习与研究使用**。运行本项目的硬件写入与磁盘操作存在真实风险，请务必在确认目标硬盘与数据备份后再执行高风险操作。
