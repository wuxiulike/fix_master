<div align="center">

# Fix Master (v0.2)

**AI-Powered Hardware-Level Out-of-Band KVM Workbench Built on Raspberry Pi Zero 2 W**

[![English](https://img.shields.io/badge/Language-English-11989a?style=for-the-badge)](README.md)
[![简体中文](https://img.shields.io/badge/语言-简体中文-0d7377?style=for-the-badge)](README.zh-CN.md)

[![Version](https://img.shields.io/badge/Version-v0.2-blue?style=flat-square)](https://github.com/wuxiulike/fix_master/releases/tag/v0.2)
[![License](https://img.shields.io/badge/License-Non--Commercial%20Only-red?style=flat-square)](LICENSE)
[![Hardware](https://img.shields.io/badge/Hardware-Raspberry%20Pi%20Zero%202%20W-c51a4a?style=flat-square)](docs/RASPBERRY_PI_GUIDE.md)

</div>

---

> **Give your browser and multimodal LLMs physical eyes, hands, and virtual bootable USB drives — controlling any target computer from BIOS/UEFI to OS installation, crash recovery, and gamepad streaming.**

> [!IMPORTANT]
> **License Notice**: This project is released under a **Non-Commercial Personal Study & Research License** (see [LICENSE](LICENSE)). **Commercial use is strictly prohibited; personal study, academic research, and non-commercial experimentation only.**

---

## Key Capabilities

- **Zero-Footprint Physical Control**: The target machine requires **no agent, no driver, and no working OS/network** — it simply sees standard HDMI display capture and standard USB peripherals (keyboard, 1:1 absolute/relative mouse, USB HID Xbox gamepad, and read-only virtual boot ISO). Works across **BIOS / UEFI / bare-metal OS install / crash recovery / desktop & console streaming**.
- **Low-Latency Video & HID Pipeline**: Hardware M2M JPEG capture via `uStreamer` on Raspberry Pi + zero-buffer MJPEG proxy on the server + dedicated persistent SSH HID bridge (`TCP_NODELAY`), achieving **6–20 ms** end-to-end key/mouse/gamepad latency.
- **Three Built-In Operational Modes**:
  - **OS Install**: Hot-switch read-only Ubuntu/Windows boot ISOs, 18s `DELETE` burst / USB-reset BIOS entry, AMI minimal USB mode, 720p EDID negotiation, Live touch injection, and AI-assisted full-disk Ubuntu installer flow.
  - **Repair & Maintenance**: One-click Pi hardware health diagnostics, allowlisted read-only checks, quick target terminal commands, snapshot timeline, and AI troubleshooting.
  - **Gaming**: Real USB HID Xbox Gamepad (`/dev/hidg3`, 17 buttons + dual analog sticks), keyboard/mouse gamepad emulation with Pointer Lock right-stick camera, automatic local physical gamepad passthrough (Browser Gamepad API), loopable macro DSL, and continuous AI vision autopilot.
- **Safety & Credential Isolation**: Passwords are injected directly into `/run/zero-kbd.sock` over a dedicated secret channel — **never sent to LLMs, saved to disk, or written to logs**. High-risk actions require explicit human approval, and **`F9` Emergency Stop** halts AI loops, macros, and resets gamepad state immediately.
- **Hardware-Free Mock Demo Mode**: Ships with an interactive virtual target machine (BIOS → Ubuntu Installer → Desktop Terminal → Arcade Game) so you can explore every feature with zero hardware.

---

## System Architecture

```mermaid
flowchart LR
    Browser["Operator Browser
Fix Master Web UI"] <-->|"HTTP / WebSocket / MJPEG"| Server["Server (Control Host / Docker)
FastAPI + AI Copilot + SSH HID Bridge"]
    Server <-->|"Multimodal API"| LLM["LLMs
DeepSeek / OpenAI / Qwen / Gemini / Ollama"]
    Server <-->|"LAN HTTP (uStreamer)
+ Dedicated SSH Control"| Pi["Raspberry Pi Node (Pi Zero 2 W)
TC358743 + USB OTG Gadget"]
    Pi <-->|"HDMI Capture + USB OTG Cable"| Target["Target Machine
(BIOS / Linux / Windows)"]
```

---

## Documentation (Split by Component)

Fix Master consists of two decoupled parts — the **Server (Web Workbench + AI Engine)** and the **Raspberry Pi Node (Hardware Capture + USB OTG Peripherals)**. Setup and code walkthroughs are documented separately:

| Guide | Target Component | Highlights |
| --- | --- | --- |
| **[📘 Server Code & Usage Guide (中文)](docs/SERVER_GUIDE.md)** | Control Host / Linux Server / Docker | Server architecture (`workbench/`, `static/`), Docker Compose & Python deployment, LLM & Pi setup, 3 scenario modes, security model, and `pytest` |
| **[📗 Raspberry Pi Code & Setup Guide (中文)](docs/RASPBERRY_PI_GUIDE.md)** | Raspberry Pi Zero 2 W Node | Hardware BOM & wiring, Pi codebase (`work/zero-kbd/` + `v02-addons/`), `dwc2`/`tc358743` kernel config, USB Gadget (HID/Xbox Gamepad/ISO), `uStreamer` & WiFi tuning |
| **[🙏 Open-Source Acknowledgments](ACKNOWLEDGMENTS.md)** | Compliance & Credits | Full list of upstream open-source libraries, PiKVM/`uStreamer` ecosystem, and original licenses |
| **[🇨🇳 中文主页 (README.zh-CN.md)](README.zh-CN.md)** | Chinese Overview | Complete Simplified Chinese project homepage |
| **[📄 Legacy Hardware Development Docs](docs/development/README.md)** | Advanced Reference | Historical v0.1 hardware engineering notes, Windows UEFI disk builder, and hardware validation records |

---

## Repository Structure

```text
fix_master/
├── LICENSE                          # Non-Commercial Personal Study & Research License
├── ACKNOWLEDGMENTS.md               # Third-party open-source component credits & licenses
├── README.md                        # English homepage (default)
├── README.zh-CN.md                  # Simplified Chinese homepage
├── VERSION                          # Release version (v0.2)
│
├── [Server · Web Workbench & AI Copilot] -> see docs/SERVER_GUIDE.md
│   ├── run.py / start.bat           # Server entry points
│   ├── Dockerfile / docker-compose.yml / requirements.txt
│   ├── workbench/                   # FastAPI backend (config / kvm / agent / api)
│   ├── static/                      # Zero-build native ES Modules frontend
│   ├── tests/                       # Server unit tests (pytest, 39 passed)
│   └── zero-kvm-direct-install/     # AI installation skill docs, playbooks & helper scripts
│
├── [Raspberry Pi · Hardware KVM Node] -> see docs/RASPBERRY_PI_GUIDE.md
│   ├── work/zero-kbd/               # Core keyboard/mouse/profile/capture daemons, systemd & tests
│   │   └── v02-addons/              # v0.2 addons: USB Xbox gamepad service, uStreamer & WiFi tuning
│   ├── work/shared/                 # Constrained action protocol & test vectors
│   └── work/pi3-kvm/                # Legacy Pi 3 reference code (archived)
│
└── docs/                            # Split Server & Raspberry Pi guides + historical docs
    ├── SERVER_GUIDE.md              # Server code walkthrough & deployment guide
    ├── RASPBERRY_PI_GUIDE.md        # Raspberry Pi code walkthrough & hardware setup guide
    ├── development/                 # Historical architecture & handoff documentation
    └── hardware/                    # Hardware verification logs
```

---

## 30-Second Quick Start (Hardware-Free Demo Mode)

```bash
git clone https://github.com/wuxiulike/fix_master.git
cd fix_master
pip install -r requirements.txt
python run.py --open-browser
```

Open `http://127.0.0.1:8765` in your browser. Fix Master starts in **Mock Demo Mode** by default so you can try BIOS navigation, OS installation, terminal repair, and gaming controls without any hardware.

For Docker deployment on a LAN server:

```bash
docker compose up -d --build
```

Then configure your LLM API key and Raspberry Pi SSH/`uStreamer` connection in **⚙️ System Settings** (`http://<server-ip>:18773/`).

---

## Acknowledgments

This project builds upon outstanding open-source software and communities, including **FastAPI**, **Uvicorn**, **Paramiko**, **OpenAI Python SDK**, **HTTPX**, **Pillow**, **Pydantic**, **uStreamer (PiKVM)**, **Linux Kernel USB Gadget / TC358743**, **v4l-utils**, **OpenSSH**, **systemd**, and **Greenlight**. See [ACKNOWLEDGMENTS.md](ACKNOWLEDGMENTS.md) for the complete list and upstream licenses.

---

## License

Copyright (c) 2026 wuxiulike.  
Released under [LICENSE](LICENSE) — **Non-Commercial Use Only (Personal Study & Research)**. Hardware-level KVM operations (BIOS edits, boot media switching, disk wiping) carry real data-loss risks; always verify target disks and backups before executing destructive actions.
