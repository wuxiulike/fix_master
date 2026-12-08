# 开源组件致谢声明（Acknowledgments）

**Fix Master** 的构建与运行离不开众多优秀的开源社区与项目。我们向以下开源项目的作者与维护者致以诚挚感谢！

> 说明：本仓库自身代码采用 [LICENSE](LICENSE)（禁止商用，仅供个人学习与研究），下述第三方开源组件均继续遵循其各自的原始开源许可证，本项目并未改变其上游许可条款。

---

## 一、服务端与 Web 工作台依赖（Server & Web UI）

| 开源组件 | 用途 | 开源协议 | 项目主页 |
| --- | --- | --- | --- |
| **FastAPI** | 服务端异步 REST API 与 WebSocket 框架 | MIT | https://github.com/fastapi/fastapi |
| **Starlette** | ASGI 底层 Web / WebSocket 引擎 | BSD-3-Clause | https://github.com/encode/starlette |
| **Uvicorn** | 高性能 ASGI 服务器 | BSD-3-Clause | https://github.com/encode/uvicorn |
| **Pydantic** | 配置模型校验与脱敏序列化 | MIT | https://github.com/pydantic/pydantic |
| **Paramiko** | 服务端到树莓派的 SSH 长连接与 HID 通道 | LGPL-2.1 | https://github.com/paramiko/paramiko |
| **OpenAI Python SDK** | 统一调用 OpenAI 兼容多模态大模型接口（DeepSeek / OpenAI / Qwen / Gemini / Ollama 等） | Apache-2.0 | https://github.com/openai/openai-python |
| **HTTPX** | 异步 HTTP 客户端与低延迟 MJPEG 视频流代理 | BSD-3-Clause | https://github.com/encode/httpx |
| **Pillow** | 画面帧尺寸解析、JPEG 压缩与演示模式图形渲染 | MIT-CMU | https://github.com/python-pillow/Pillow |
| **websockets** | 实时控制与 AI 事件推送 WebSocket 支持 | BSD-3-Clause | https://github.com/python-websockets/websockets |
| **aiofiles** | 异步文件读写支持 | Apache-2.0 | https://github.com/Tinche/aiofiles |
| **pytest** | 服务端与接口自动化单元测试框架 | MIT | https://github.com/pytest-dev/pytest |
| **Docker / Docker Compose** | 容器化打包与一键编排部署 | Apache-2.0 | https://www.docker.com/ |

---

## 二、树莓派硬件节点依赖（Raspberry Pi KVM Side）

| 开源组件 | 用途 | 开源协议 | 项目主页 |
| --- | --- | --- | --- |
| **uStreamer**（PiKVM 生态） | 树莓派硬件 V4L2 M2M JPEG 编码与低延迟 HTTP MJPEG / Snapshot 推流 | GPL-3.0 | https://github.com/pikvm/ustreamer |
| **Linux Kernel（USB Gadget / ConfigFS / `dwc2` / `tc358743`）** | USB OTG 复合外设模拟（HID 键鼠/手柄 + Mass Storage 虚拟光驱）与 CSI-HDMI 驱动 | GPL-2.0 | https://www.kernel.org/ |
| **v4l-utils（`v4l2-ctl`）** | HDMI DV 时序探测与自定义 EDID 下发 | GPL-2.0 / LGPL-2.1 | https://git.linuxtv.org/v4l-utils.git |
| **Python 3** | 树莓派本地 HID 守护进程与 Profile 控制器运行环境 | PSF | https://www.python.org/ |
| **OpenSSH** | 安全远程管理与控制通道 | BSD | https://www.openssh.com/ |
| **systemd / udev** | 树莓派后台服务守护、热插拔自动拉起与 WiFi 低延迟持久化 | LGPL-2.1+ | https://systemd.io/ |
| **dnsmasq / nftables** | 可选 USB 虚拟网卡（RNDIS/ECM）隔离网络配置 | GPL-2.0 / GPL-3.0 | https://thekelleys.org.uk/dnsmasq/doc.html |

---

## 三、可选生态工具与社区致谢

| 项目 | 说明 | 开源协议 | 项目主页 |
| --- | --- | --- | --- |
| **PiKVM 社区** | 树莓派硬件 KVM、TC358743 采集与 `uStreamer` 生态的重要开源先驱与灵感来源 | GPL-3.0 | https://github.com/pikvm/pikvm |
| **Greenlight** | 可选安装在目标 Ubuntu 主机上的开源 Xbox Remote Play 客户端（用于手柄串流测试） | MIT | https://github.com/unknownskl/greenlight |
