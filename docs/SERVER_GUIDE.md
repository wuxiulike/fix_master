# Fix Master 服务端代码说明与使用指南

本说明面向 **独立控制机 / 内网 Linux 服务器 / Docker 宿主机**，详细介绍 Fix Master 服务端的目录结构、部署启动、Web 界面配置、三大使用场景及自动化测试。

> 树莓派硬件节点的接线、内核配置与底层外设服务部署，请阅读 **[树莓派端代码说明与部署指南](RASPBERRY_PI_GUIDE.md)**。
>
> **部署原则**：服务端必须运行在与被控目标机**物理独立**的电脑或服务器上，切勿部署在将要重装系统的目标机自身。

---

## 一、服务端代码结构说明

```text
├── run.py                          # CLI 启动入口（--host / --port / --data-dir / --open-browser）
├── start.bat                       # Windows 双击快捷启动脚本
├── requirements.txt                # Python 依赖清单
├── Dockerfile                      # 生产容器镜像（基于 python:3.12-slim，内置 Healthcheck）
├── docker-compose.yml              # Docker Compose 一键编排（默认宿主机 18773 -> 容器 8765）
├── workbench/                      # FastAPI 后端核心包
│   ├── app.py                      # FastAPI 应用工厂、生命周期管理与静态资源挂载
│   ├── config.py                   # Pydantic v2 配置模型、服务商预设、data/config.json 持久化与密钥掩码
│   ├── kvm/                        # KVM 硬件抽象与控制链路
│   │   ├── base.py                 # 抽象接口、按键白名单校验、像素->HID 绝对坐标转换、Xbox 手柄掩码
│   │   ├── mock_backend.py         # 无硬件演示模式（内置 BIOS / Ubuntu 安装器 / 终端 / 街机小游戏）
│   │   ├── ssh_backend.py          # 真实树莓派 SSH 后端（双连接隔离：状态通道 + 独立 TCP_NODELAY HID 桥 + uStreamer 代理）
│   │   └── manager.py              # 画面缓存、帧率统计、宏执行器、事件广播与 F9 急停钩子
│   ├── agent/                      # AI 副驾引擎
│   │   ├── engine.py               # 多模态观察-推理-执行循环、双引擎视觉助手、思考模式开关、帧差卡死与防重复护栏
│   │   ├── tools.py                # AI 白名单工具集（键鼠/批量按键/Xbox 手柄/硬件状态/只读诊断/高风险审批判定）
│   │   └── skill_loader.py         # 按模式拼装系统提示词（含 AMI Aptio BIOS 导航规则与装机技能文档）
│   └── api/                        # HTTP REST + WebSocket 路由
│       ├── routes_config.py        # 配置读写、服务商预设、主模型与视觉模型连通性测试
│       ├── routes_kvm.py           # 状态查询、/api/kvm/stream 零缓冲视频代理、键鼠/手柄/安全密码接口、/ws/control 低延迟控制通道
│       └── routes_agent.py         # 对话启动/停止/清空、高风险操作审批接口、/ws/agent 实时事件流
├── static/                         # 零构建前端（原生 HTML + CSS + ES Modules，无需 Node/Webpack）
│   ├── index.html                  # 主界面布局与全部弹窗 DOM
│   ├── css/style.css               # 暗色运维工作台样式
│   └── js/
│       ├── main.js                 # 启动入口、顶部状态徽标与全局 F9 急停绑定
│       ├── viewport.js             # 视频流渲染、1:1 坐标映射、画面直控/相对鼠标/键盘接管/坐标拾取与覆盖层动画
│       ├── gamepad.js              # Xbox 虚拟手柄引擎（键鼠长按模拟 + 锁鼠标右摇杆 + Browser Gamepad API 实体手柄直通）
│       ├── dock.js                 # 装系统 / 维修维护 / 打游戏三大操作坞、截图时间线与安全密码弹窗
│       ├── agent.js                # AI 副驾聊天流、工具卡片、审批卡片与思考模式快捷开关
│       ├── settings.js             # 4 标签系统配置弹窗与宏 DSL 编辑器
│       ├── ws.js                   # /ws/control WebSocket 自动重连与 REST 降级
│       └── util.js                 # 通用 DOM/API/事件总线/弹窗辅助函数
├── zero-kvm-direct-install/        # AI 装机技能文档（SKILL.md / references/operations.md / scripts/）
└── tests/                          # pytest 单元测试（不依赖硬件）
    ├── test_config.py              # 配置持久化、掩码脱敏与损坏恢复
    ├── test_mock_kvm.py            # Mock 场景、SSH 命令构造、密码 stdin 隔离与断链自动重连回归测试
    ├── test_agent_tools.py         # AI 高风险门控、工具执行与技能提示词测试
    └── test_api.py                 # FastAPI REST 与 WebSocket 端到端接口测试
```

---

## 二、服务端部署与启动

### 方式一：Docker Compose 部署（推荐用于内网服务器）

1. 克隆仓库并进入目录：
   ```bash
   git clone https://github.com/wuxiulike/fix_master.git
   cd fix_master
   ```
2. 按需修改 `docker-compose.yml` 中的宿主机映射端口（默认 `18773:8765`），然后一键构建并启动：
   ```bash
   docker compose up -d --build
   ```
3. 检查容器健康状态：
   ```bash
   docker ps --filter name=zerokvm-studio
   ```
   状态变为 `(healthy)` 后，浏览器访问 `http://<服务器IP>:18773/`。
4. 运行时配置和截图自动持久化在宿主机 `./data/` 目录（已被 `.gitignore` 忽略，**绝不会打入镜像或提交到 Git**）。

> [!WARNING]
> **安全提醒**：`docker-compose.yml` 默认监听 `0.0.0.0`，局域网内可访问该端口的用户均可操控目标机。请仅部署在可信内网，或在前方加反向代理与身份认证。

---

### 方式二：本机 Python 直接运行（推荐用于个人开发/本机使用）

**环境要求**：Python `3.11+`

```bash
pip install -r requirements.txt
python run.py --open-browser
```

- 默认仅监听 `127.0.0.1:8765`（最安全，仅本机浏览器可访问）。
- 可选参数：
  - `--host 0.0.0.0`：允许局域网访问
  - `--port 8765`：自定义端口
  - `--data-dir ./my_data`：自定义配置与截图保存目录
- Windows 用户也可直接双击 `start.bat`。

---

## 三、首次使用配置流程（Web 界面）

打开工作台后，点击右上角 **`⚙️ 系统配置`**，按顺序完成以下配置后点击 **`保存并应用`**：

### 1. 配置「大模型 API」
- **服务商与模型**：支持 DeepSeek、OpenAI、阿里云百炼 Qwen、SiliconFlow、Gemini、OpenRouter、Ollama 及任意 OpenAI 兼容接口。
- **原生多模态模型**（如 `deepseek-flash`、`gpt-4o`、`gemini-2.5-flash`、`qwen-vl-max`）：勾选 **`该模型支持图片输入`** 即可直接看图决策。
- **纯文本主模型**（如 `deepseek-chat`）：取消勾选图片输入，在下方勾选 **`启用视觉助手`** 并填入一个视觉模型 API，视觉助手会自动将屏幕翻译为「文字 + 控件像素坐标」给主模型。
- **思考模式开关**：装系统/排障推荐开启；打游戏推荐关闭（也可以在右侧 AI 副驾头部直接点击 `💭 思考: 开 / ⚡ 思考: 关` 一键切换）。
- 点击 **`测试主模型连通性`**，看到绿色 `✅ 成功` 后继续。

### 2. 配置「树莓派 KVM」
- **仅体验界面**：保持 `演示模式（虚拟目标机，无需硬件）`。
- **接入真实树莓派**：
  1. 运行模式选 **`真实树莓派（SSH）`**；
  2. 填写树莓派 IP、SSH 端口（默认 `22`）、用户名及认证方式（SSH 密码或私钥路径）；
  3. 填入树莓派 SSH 公钥的 SHA256 指纹并保持勾选 **`校验主机密钥`**（可在树莓派上运行 `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` 获取）；
  4. **视频来源**推荐选 **`外部 MJPEG 流（更流畅）`**，外部流地址填 `http://<树莓派IP>:8080/stream`；若树莓派未启用 `uStreamer`，可改选 `SSH 轮询截图`；
  5. 点击 **`保存并应用`**，顶部连接徽标变绿且显示 `USB configured`、`HDMI 1280x720` 即连线成功。

### 3. 配置「安全与技能」
- 保持开启 **`高风险操作需要人工批准`** 与 **`让 AI 加载 zero-kvm-direct-install 技能文档`**；
- 按你的实际目标机修改 `目标盘提示`、`安装账户`、`主机名`、`时区` 与可选 `代理`。

---

## 四、三大工作模式速览

| 模式 | 顶部入口 | 核心功能 |
| --- | --- | --- |
| **装系统** | `💿 装系统` | 切换 `Ubuntu / Windows / 运行态 / 安全态` USB Profile；18 秒连按 `DEL` / USB 重置进 BIOS；AMI 精简 USB、720p EDID、Live 触控兼容工具；**一键让 AI 自动装 Ubuntu**（需二次勾选确认整盘清除） |
| **维修维护** | `🔧 维修维护` | 一键硬件体检（Pi 温度/负载/USB/HDMI 时序）；终端快捷命令（`lsblk`/`ip`/`df`/`free`/`dmesg`）；截图时间线查看与下载；AI 自动诊断 |
| **打游戏** | `🎮 打游戏` | 需先切 `运行态` 启用 `/dev/hidg3`；支持键鼠长按模拟 Xbox 手柄 + 锁鼠标右摇杆、本机实体手柄自动直通、虚拟手柄面板、宏脚本录制循环、AI 视觉连续托管 |

---

## 五、安全设计要点

1. **密码永不经过大模型与日志**：点击底部 **`🔐 安全输入密码`**，密码经 `/api/kvm/input/secret-type` 直接通过 SSH stdin 注入树莓派 `/run/zero-kbd.sock`，不写入配置、不进 AI 对话历史、不出现在命令行参数中。
2. **配置文件密钥脱敏**：`data/config.json` 建议设为 `chmod 600`；接口返回与前端页面只显示掩码，保存未改动项不会覆盖原密钥。
3. **高风险人工审批 + 全局急停**：切换镜像、改 EDID、AMI 精简 USB、USB 重置进 BIOS 默认弹出「批准/拒绝」卡片；任意时刻按 **`F9`** 或点击顶部 **`🛑 紧急停止`** 可立即中断 AI、宏并归中手柄。

---

## 六、开发与本地测试

在仓库根目录运行服务端全部单元测试（无需连接真实树莓派）：

```bash
python -m pytest -q tests
```

检查前端原生 ES Modules 语法（需 Node.js）：

```bash
node --check static/js/*.js
```
