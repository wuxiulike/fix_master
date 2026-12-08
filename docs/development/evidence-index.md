# 原始文档、开发提交与证据索引

归档基线：2026-09-03、原开发 HEAD `b13cba6`。这里的历史结论只对相应日期/版本有效；当前身份、七模式和暂停约束以[开发总览](README.md)为准。下面列出归档前 Git 已跟踪的全部 32 份 Markdown、131 个开发提交和 18 张图片，不把未跟踪的临时文件悄悄加入发布。

## 1. 本次新增阅读入口

- [项目首页](../../README.md)
- [当前状态与交接](README.md)
- [架构与接口](architecture-and-interfaces.md)
- [构建部署测试](build-deploy-test.md)
- [开发沿革与故障复盘](history-and-decisions.md)
- [本次归档计划](../superpowers/plans/2026-09-03-development-archive.md)
- [未发布历史脱敏与发布记录](release-sanitization-20260903.md)
- [原始提交号到发布提交号的完整映射](commit-map-20260903.csv)

## 2. 全部既有开发文档

标题/路径从归档前工作区清单提取。设计和计划不是执行记录；其中已过时的型号、KEY2、CD-ROM、Pi 3拓扑和校验周期需要结合新总览阅读。

| 原始文档 | 内容标题 |
| --- | --- |
| [docs/hardware/ai-kvm-e2e-status.md](../../docs/hardware/ai-kvm-e2e-status.md) | AI KVM 端到端状态 |
| [docs/hardware/pi3-tc358743-status.md](../../docs/hardware/pi3-tc358743-status.md) | Raspberry Pi 3B + TC358743 当前状态 |
| [docs/hardware/windows-uefi-usb-runbook.md](../../docs/hardware/windows-uefi-usb-runbook.md) | Windows UEFI 只读 USB 安装盘操作记录 |
| [docs/hardware/zero-local-io-status.md](../../docs/hardware/zero-local-io-status.md) | Raspberry Pi Zero 本地键鼠与 SH1106 OLED 当前状态 |
| [docs/hardware/zero-single-endpoint-status.md](../../docs/hardware/zero-single-endpoint-status.md) | Single Zero KVM Endpoint 状态 |
| [docs/hardware/zero-usb-profiles-status.md](../../docs/hardware/zero-usb-profiles-status.md) | Zero USB Profiles 状态 |
| [docs/superpowers/plans/2026-08-29-ai-kvm-01-pi3-capture.md](../../docs/superpowers/plans/2026-08-29-ai-kvm-01-pi3-capture.md) | Pi 3 HDMI Capture Implementation Plan |
| [docs/superpowers/plans/2026-08-29-ai-kvm-02-zero-local-io.md](../../docs/superpowers/plans/2026-08-29-ai-kvm-02-zero-local-io.md) | Zero Local Mouse and Panel Implementation Plan |
| [docs/superpowers/plans/2026-08-29-ai-kvm-03-zero-usb-profiles.md](../../docs/superpowers/plans/2026-08-29-ai-kvm-03-zero-usb-profiles.md) | Zero USB Profiles Implementation Plan |
| [docs/superpowers/plans/2026-08-29-ai-kvm-04-secure-control-approval.md](../../docs/superpowers/plans/2026-08-29-ai-kvm-04-secure-control-approval.md) | Secure KVM Control and Approval Implementation Plan |
| [docs/superpowers/plans/2026-08-29-ai-kvm-05-vision-hermes-e2e.md](../../docs/superpowers/plans/2026-08-29-ai-kvm-05-vision-hermes-e2e.md) | Vision, Hermes, and End-to-End Recovery Implementation Plan |
| [docs/superpowers/plans/2026-08-29-ai-kvm-recovery-roadmap.md](../../docs/superpowers/plans/2026-08-29-ai-kvm-recovery-roadmap.md) | AI 视觉抢修 KVM 实施路线图 |
| [docs/superpowers/plans/2026-08-29-pi3-tc358743-baseline.md](../../docs/superpowers/plans/2026-08-29-pi3-tc358743-baseline.md) | Raspberry Pi 3B + TC358743 Baseline Implementation Plan |
| [docs/superpowers/plans/2026-08-30-ai-kvm-04b-secure-control-hardening.md](../../docs/superpowers/plans/2026-08-30-ai-kvm-04b-secure-control-hardening.md) | Secure KVM Control Hardening Implementation Plan |
| [docs/superpowers/plans/2026-08-30-zero-sh1106-oled.md](../../docs/superpowers/plans/2026-08-30-zero-sh1106-oled.md) | Zero SH1106 OLED Implementation Plan |
| [docs/superpowers/plans/2026-08-31-hermes-structured-kvm-tools.md](../../docs/superpowers/plans/2026-08-31-hermes-structured-kvm-tools.md) | Hermes Structured KVM Tools Implementation Plan |
| [docs/superpowers/plans/2026-09-01-ai-kvm-task-console-implementation.md](../../docs/superpowers/plans/2026-09-01-ai-kvm-task-console-implementation.md) | AI KVM 全自动任务控制台 Implementation Plan |
| [docs/superpowers/plans/2026-09-02-single-zero-endpoint-implementation.md](../../docs/superpowers/plans/2026-09-02-single-zero-endpoint-implementation.md) | Single Zero Endpoint Implementation Plan |
| [docs/superpowers/plans/2026-09-03-windows-uefi-usb-image.md](../../docs/superpowers/plans/2026-09-03-windows-uefi-usb-image.md) | Windows UEFI 只读 USB 安装盘实施计划 |
| [docs/superpowers/plans/2026-09-03-zero-capture-io-priority.md](../../docs/superpowers/plans/2026-09-03-zero-capture-io-priority.md) | Zero 冷启动截图 I/O 优先级实施计划 |
| [docs/superpowers/specs/2026-08-29-ai-kvm-recovery-design.md](../../docs/superpowers/specs/2026-08-29-ai-kvm-recovery-design.md) | AI 视觉抢修 KVM 设计 |
| [docs/superpowers/specs/2026-08-29-pi3-tc358743-baseline-design.md](../../docs/superpowers/specs/2026-08-29-pi3-tc358743-baseline-design.md) | Raspberry Pi 3B + TC358743 基础采集环境设计 |
| [docs/superpowers/specs/2026-08-30-zero-sh1106-oled-design.md](../../docs/superpowers/specs/2026-08-30-zero-sh1106-oled-design.md) | Raspberry Pi Zero SH1106 OLED 改造设计 |
| [docs/superpowers/specs/2026-08-31-hermes-structured-kvm-tools-design.md](../../docs/superpowers/specs/2026-08-31-hermes-structured-kvm-tools-design.md) | Hermes 结构化 KVM 工具设计 |
| [docs/superpowers/specs/2026-09-01-ai-kvm-task-console-design.md](../../docs/superpowers/specs/2026-09-01-ai-kvm-task-console-design.md) | AI KVM 全自动任务控制台设计 |
| [docs/superpowers/specs/2026-09-02-single-zero-wsl2-kvm-design.md](../../docs/superpowers/specs/2026-09-02-single-zero-wsl2-kvm-design.md) | 单 Zero + WSL2 AI KVM 设计 |
| [docs/superpowers/specs/2026-09-03-windows-uefi-usb-image-design.md](../../docs/superpowers/specs/2026-09-03-windows-uefi-usb-image-design.md) | Windows UEFI 只读 USB 安装盘设计 |
| [docs/superpowers/specs/2026-09-03-zero-capture-io-priority-design.md](../../docs/superpowers/specs/2026-09-03-zero-capture-io-priority-design.md) | Zero 冷启动截图 I/O 优先级修复 |
| [outputs/2026-08-28-zero-hid-keyboard-design.md](../../outputs/2026-08-28-zero-hid-keyboard-design.md) | Zero USB HID 键盘 MVP 设计 |
| [outputs/2026-08-28-zero-hid-keyboard-execution-record.md](../../outputs/2026-08-28-zero-hid-keyboard-execution-record.md) | Zero USB HID Keyboard MVP 执行记录 |
| [outputs/2026-08-28-zero-hid-keyboard-implementation-plan.md](../../outputs/2026-08-28-zero-hid-keyboard-implementation-plan.md) | Zero USB HID Keyboard MVP Implementation Plan |
| [work/pi3-kvm/hermes/skills/visual-repair/SKILL.md](../../work/pi3-kvm/hermes/skills/visual-repair/SKILL.md) | --- |

## 3. 完整开发提交时间线

按原始提交顺序列出初始键盘到Windows暂停的每一次提交，不合并掉修复/失败复盘。2026-09-03 已按用户授权清理未发布历史中的密码断言：表内显示原始短编号，链接已指向脱敏后的发布提交；旧文档中的原编号可通过[完整映射](commit-map-20260903.csv)换算。提交说明、作者和时间保持原文，GitLab 原有提交没有改写。文档追加的提交在GitLab日志继续可见。

| 日期 | 原始编号（链接至发布版本） | 原始说明 |
| --- | --- | --- |
| 2026-08-28 | [5c72047](https://github.com/wuxiulike/fix_master/-/commit/5c72047ab978d50f12015bdc286eeb90c20080a2) | Initial commit: Zero USB HID keyboard |
| 2026-08-29 | [58225e0](https://github.com/wuxiulike/fix_master/-/commit/58225e0a417f7bdbab56d2373d4613fdd6a5cafc) | docs: add TC358743 baseline setup design |
| 2026-08-29 | [34a8a4f](https://github.com/wuxiulike/fix_master/-/commit/34a8a4f6c25d6ee56ad8d70fdcb388d9e011f684) | docs: add TC358743 baseline implementation plan |
| 2026-08-29 | [e88cd40](https://github.com/wuxiulike/fix_master/-/commit/e88cd4072488deca97a04b6bba048f47c5c1ea67) | docs: record Pi 3 TC358743 baseline status |
| 2026-08-29 | [d5bd6cf](https://github.com/wuxiulike/fix_master/-/commit/d5bd6cfbb1fd7fb6982fdf74ec14da5bc7f2e93b) | docs: add AI KVM recovery design |
| 2026-08-30 | [f4b6ed4](https://github.com/wuxiulike/fix_master/-/commit/f4b6ed4d681c6f0719dd98bb633ab7319ed88f13) | docs: add phased AI KVM implementation plans |
| 2026-08-30 | [e406c26](https://github.com/wuxiulike/fix_master/-/commit/e406c269b0f1e9359c39208c2df54c398c160487) | feat: add Pi 3 HDMI signal probe |
| 2026-08-30 | [1e5f47a](https://github.com/wuxiulike/fix_master/-/commit/1e5f47ad6a0fdadb86bf352078140929b2441043) | fix: keep capture artifacts under root |
| 2026-08-30 | [f0bb0b2](https://github.com/wuxiulike/fix_master/-/commit/f0bb0b2e71ef4cb6844a6e43c53c08e88a0efafe) | feat: capture stills and short HDMI clips |
| 2026-08-30 | [f409f26](https://github.com/wuxiulike/fix_master/-/commit/f409f26c059b889b1feacfd2b475ef35c0a101b6) | feat: expose capture over a local allowlisted socket |
| 2026-08-30 | [abe37be](https://github.com/wuxiulike/fix_master/-/commit/abe37be355d57cec0a1c70a0cb913cef2ddca78a) | feat: package Pi 3 capture service |
| 2026-08-30 | [49f9c7c](https://github.com/wuxiulike/fix_master/-/commit/49f9c7c2e0491db601c306a19d69c2b3e3d63093) | fix: stabilize Pi 3 HDMI capture |
| 2026-08-30 | [5958993](https://github.com/wuxiulike/fix_master/-/commit/5958993dd52b925981fbca0a001caf6980c4c101) | docs: record Pi 3 capture acceptance |
| 2026-08-30 | [6b5dc45](https://github.com/wuxiulike/fix_master/-/commit/6b5dc45d670e24e7dcc281591cd0cf40c79bb35d) | feat: encode relative and absolute mouse reports |
| 2026-08-30 | [34303de](https://github.com/wuxiulike/fix_master/-/commit/34303dee372889143271924d455fa5afb49b98d7) | feat: add Zero HID mouse service |
| 2026-08-30 | [1f8e289](https://github.com/wuxiulike/fix_master/-/commit/1f8e28940ebeafe0b2d5dda2d842aa55db4b54a2) | feat: add Zero panel state machine |
| 2026-08-30 | [df9c055](https://github.com/wuxiulike/fix_master/-/commit/df9c0553715501f91490ebc73927716b7f5ff750) | feat: add Zero status panel and emergency stop |
| 2026-08-30 | [b138bae](https://github.com/wuxiulike/fix_master/-/commit/b138bae495d34c1cb0cc6fee9d122b98003ecc47) | fix: harden Zero HID emergency release |
| 2026-08-30 | [2d9e30c](https://github.com/wuxiulike/fix_master/-/commit/2d9e30c1d5a35102d70ab76193fd7a9839278f3f) | fix: preserve absolute HID state on failures |
| 2026-08-30 | [a0a2944](https://github.com/wuxiulike/fix_master/-/commit/a0a2944d850ed69e816df232ae95dd94c33397c6) | docs: record Zero local IO acceptance |
| 2026-08-30 | [4dd9d73](https://github.com/wuxiulike/fix_master/-/commit/4dd9d73e71873706491fd73e4f0e0af3978a43b4) | feat: define Zero USB profile contract |
| 2026-08-30 | [b887f6f](https://github.com/wuxiulike/fix_master/-/commit/b887f6f3f7b7fcf7fe54a0edb235d20b34db4d32) | feat: build atomic Zero USB gadget profiles |
| 2026-08-30 | [b6f12bc](https://github.com/wuxiulike/fix_master/-/commit/b6f12bc1e53f94413cd3b7d3c25b2966647b7a3d) | feat: verify ISO images and manage USB profiles |
| 2026-08-30 | [985ad38](https://github.com/wuxiulike/fix_master/-/commit/985ad387dbdc77caf795d8c3b14db721f54588ec) | feat: share Wi-Fi through isolated USB networking |
| 2026-08-30 | [916b90f](https://github.com/wuxiulike/fix_master/-/commit/916b90fdce5c568f0f9586227b31fe7832807e2f) | fix: harden USB profile recovery |
| 2026-08-30 | [5d84242](https://github.com/wuxiulike/fix_master/-/commit/5d8424282536d58f898511a2a1597891572dd7d2) | chore: package Zero USB profile assets |
| 2026-08-30 | [ec85e16](https://github.com/wuxiulike/fix_master/-/commit/ec85e1644c2a48376369b161b8d44ded180f4f19) | fix: keep Zero USB profile control fail-safe |
| 2026-08-30 | [6b8b303](https://github.com/wuxiulike/fix_master/-/commit/6b8b30308a158ae504bf8c993ebf1605e658ce2a) | fix: recover SAFE after USB network failure |
| 2026-08-30 | [8fe7c36](https://github.com/wuxiulike/fix_master/-/commit/8fe7c36bf66fe4c060999de2561a9fd52e2663d7) | docs: record Zero USB profile readiness |
| 2026-08-30 | [bffe95d](https://github.com/wuxiulike/fix_master/-/commit/bffe95d77e85f6c12ca30f52777e8d63315dd0f3) | fix: clear pending USB action on emergency SAFE |
| 2026-08-30 | [71b82f7](https://github.com/wuxiulike/fix_master/-/commit/71b82f7e9794a8c396500daf5d45a987ac9ac070) | fix: align SAFE recovery timeout |
| 2026-08-30 | [4b39604](https://github.com/wuxiulike/fix_master/-/commit/4b39604280695a5351cdbbb8ab789adb5045f0bb) | docs: design SH1106 OLED migration |
| 2026-08-30 | [b28de20](https://github.com/wuxiulike/fix_master/-/commit/b28de201d47f33571c0ce6fe19c1a7da117b9c5f) | docs: plan SH1106 OLED implementation |
| 2026-08-30 | [e18d8cb](https://github.com/wuxiulike/fix_master/-/commit/e18d8cbb4909aa3e12519d251f68956a8d09745a) | feat: add SH1106 OLED driver |
| 2026-08-30 | [6f16db0](https://github.com/wuxiulike/fix_master/-/commit/6f16db0140c4e779d98bb0b750ceee0da72f30fe) | feat: render Zero status on SH1106 OLED |
| 2026-08-30 | [b7149ab](https://github.com/wuxiulike/fix_master/-/commit/b7149abe8b2f5fd994e60e6a12cce5da831f81c4) | docs: correct Zero OLED hardware record |
| 2026-08-30 | [1272a8f](https://github.com/wuxiulike/fix_master/-/commit/1272a8f91aebd9ffd27ff3a23b61cb9747e8e577) | fix: release panel resources after display error |
| 2026-08-30 | [da9ea15](https://github.com/wuxiulike/fix_master/-/commit/da9ea156b4161b925efbd1258cbbcfeb6b4ef084) | docs: record Zero KVM hardware acceptance |
| 2026-08-30 | [55ff94d](https://github.com/wuxiulike/fix_master/-/commit/55ff94d65f59c0ff6cfa0e1592d6d56db1891f57) | docs: record settled Zero load |
| 2026-08-30 | [305c1c9](https://github.com/wuxiulike/fix_master/-/commit/305c1c92d4c0e1db9721417677874991e649fc57) | fix: keep Zero keyboard service alive for long input |
| 2026-08-30 | [1b842fc](https://github.com/wuxiulike/fix_master/-/commit/1b842fc3f81ddcbf512545d4af2fdf9242000da7) | fix: make Windows RNDIS coexist with HID |
| 2026-08-30 | [3e61c05](https://github.com/wuxiulike/fix_master/-/commit/3e61c05bfbb7d9ebe39b79fd9dc180c3413c0372) | feat: define versioned KVM plan protocol |
| 2026-08-30 | [185d436](https://github.com/wuxiulike/fix_master/-/commit/185d4366599634ea0726bfef4cf020a925b20e91) | feat: enforce allowlisted KVM plans on Zero |
| 2026-08-30 | [ed34009](https://github.com/wuxiulike/fix_master/-/commit/ed34009bfd9e0ddbee04b5102899ceab008b5570) | feat: restrict Zero remote control with forced SSH |
| 2026-08-30 | [022c607](https://github.com/wuxiulike/fix_master/-/commit/022c607f572472bceb980e58c753a1c6c3af2fe7) | feat: add one-time approval state machine |
| 2026-08-30 | [6277db4](https://github.com/wuxiulike/fix_master/-/commit/6277db49ea558b3c6b3403f3d5d2178badb96758) | feat: approve and dispatch constrained KVM plans |
| 2026-08-30 | [96658c1](https://github.com/wuxiulike/fix_master/-/commit/96658c11b7a4e72ccafeda7c596eb3bd536eda27) | docs: harden AI KVM control design |
| 2026-08-30 | [9b136d4](https://github.com/wuxiulike/fix_master/-/commit/9b136d455d57c9ee82361a813c50f48e4ce00f35) | docs: plan secure KVM control hardening |
| 2026-08-30 | [190def9](https://github.com/wuxiulike/fix_master/-/commit/190def9a1824b3afcb7a722cb118c979c1b00335) | fix: isolate executor and preempt keyboard input |
| 2026-08-30 | [bc4722d](https://github.com/wuxiulike/fix_master/-/commit/bc4722da6ae18ac66ef6fb90c5eb9a2519ce88ea) | fix: make Zero stop sticky and preemptive |
| 2026-08-30 | [ed4a94b](https://github.com/wuxiulike/fix_master/-/commit/ed4a94b615549ee602b5ce84325a194ba1229979) | fix: wire panel emergency stop to executor |
| 2026-08-30 | [73e48d2](https://github.com/wuxiulike/fix_master/-/commit/73e48d2b5bba201cd66e7b460f1cfa6381bc7eb3) | fix: derive execution context on Pi 3 |
| 2026-08-30 | [94ab2d2](https://github.com/wuxiulike/fix_master/-/commit/94ab2d2bc08d0b2574e3b9edc47748e5ff3bf3a0) | fix: isolate KVM planning and approval authority |
| 2026-08-30 | [3e6b55a](https://github.com/wuxiulike/fix_master/-/commit/3e6b55ab049b82a3ff5489d324c99fd499150fcf) | fix: archive KVM audit records and tighten schema |
| 2026-08-30 | [a106d47](https://github.com/wuxiulike/fix_master/-/commit/a106d4787572415891441010c4241529d815e699) | feat: add reproducible secure control installers |
| 2026-08-31 | [8c7f693](https://github.com/wuxiulike/fix_master/-/commit/8c7f6939e243b905ae5e68e3a417e3b3d2976d9f) | fix: install capture EDID with secure assets |
| 2026-08-31 | [f24e668](https://github.com/wuxiulike/fix_master/-/commit/f24e66871e3901abd5b9eca1b7aa2ac5e0c2cf83) | fix: bound remote execution lifecycle |
| 2026-08-31 | [bd60a5d](https://github.com/wuxiulike/fix_master/-/commit/bd60a5d00ef7f95ec7a81d67ad4c13b6fe60d5f7) | fix: preserve Linux deployment line endings |
| 2026-08-31 | [a79347d](https://github.com/wuxiulike/fix_master/-/commit/a79347d767ac6caff1f1bd5909e8eec3fda8baf0) | fix: close secure KVM deployment races |
| 2026-08-31 | [ec3c3a2](https://github.com/wuxiulike/fix_master/-/commit/ec3c3a2eee9b005f2b30820328c8e845f2cb6c0e) | fix: separate executor state from SSH home |
| 2026-08-31 | [5e9614f](https://github.com/wuxiulike/fix_master/-/commit/5e9614f84c042b5e151611b9e4fcabe740be7e58) | feat: prepare bounded visual media for analysis |
| 2026-08-31 | [f4a9582](https://github.com/wuxiulike/fix_master/-/commit/f4a95826c78df9f65269c1e96ee6386abe81be41) | feat: call DeepSeek vision with verified image payloads |
| 2026-08-31 | [9e6eda7](https://github.com/wuxiulike/fix_master/-/commit/9e6eda7015c0e9d7261b336da0e49342e0b5dd67) | feat: validate and risk-rank visual action plans |
| 2026-08-31 | [6cfe40c](https://github.com/wuxiulike/fix_master/-/commit/6cfe40c1975a746c75bc650d098366428b721a8f) | feat: add visual repair state machine core |
| 2026-08-31 | [1b936da](https://github.com/wuxiulike/fix_master/-/commit/1b936dac71f9f5674ff10ae4f48858dc7df8b09b) | feat: close the visual repair feedback loop |
| 2026-08-31 | [eb15e0a](https://github.com/wuxiulike/fix_master/-/commit/eb15e0ad1b079e11ef7e165b91380fa36a4d474b) | fix: isolate and harden visual repair loop |
| 2026-08-31 | [a385027](https://github.com/wuxiulike/fix_master/-/commit/a3850271e8f0163b5683994b807a8da304bfff96) | fix: separate emergency stop authority |
| 2026-08-31 | [6b79cf9](https://github.com/wuxiulike/fix_master/-/commit/b89c0fcfb549619bace8e7ce0d53cc026d500a7f) | feat: add constrained Hermes visual repair skill |
| 2026-08-31 | [819ded0](https://github.com/wuxiulike/fix_master/-/commit/2fac9bbf3f48fc1d0cc1384e0c050fea72f8d6d9) | fix: isolate Hermes from KVM execution authority |
| 2026-08-31 | [37f6c32](https://github.com/wuxiulike/fix_master/-/commit/3fcedaca3f6305ea4bbbed1600547d8f7037e95a) | docs: specify structured Hermes KVM tools |
| 2026-08-31 | [fdc1c93](https://github.com/wuxiulike/fix_master/-/commit/422b3e382a2b95a9d662bc46e722957624cd29cf) | feat: expose fixed Hermes KVM tools |
| 2026-08-31 | [7dd886e](https://github.com/wuxiulike/fix_master/-/commit/8fd8c4de81cdee0c72efcb171a0dba9db882c17d) | fix: remove shell tools from Hermes KVM channels |
| 2026-08-31 | [598af8b](https://github.com/wuxiulike/fix_master/-/commit/ac9e8119733aee4eed6e02a8105ce7667d1162f5) | build: install constrained Hermes KVM assets |
| 2026-08-31 | [95bc2c0](https://github.com/wuxiulike/fix_master/-/commit/71627feb36a3d1c49f81b4eda33a0674fead7501) | fix: harden Hermes KVM gateway config |
| 2026-08-31 | [3e7c05a](https://github.com/wuxiulike/fix_master/-/commit/100d084cab15a508fc3f52479fb4f407722834e1) | feat: approve KVM plans from the Zero panel |
| 2026-08-31 | [2e7c594](https://github.com/wuxiulike/fix_master/-/commit/58aca70609a879be30b9dc871bd7e3c78ceceeb4) | fix: install constrained Hermes runtime assets |
| 2026-08-31 | [9178bb1](https://github.com/wuxiulike/fix_master/-/commit/7e3ec4a9d8ea53fde091ef72570107e8743d90bb) | fix: serialize local approval sync and publish health |
| 2026-08-31 | [9d661b5](https://github.com/wuxiulike/fix_master/-/commit/4b991dfa8395afdfdc0cf15c133473bd89ae2ad0) | fix: bound and configure KVM health heartbeat |
| 2026-08-31 | [6c957c4](https://github.com/wuxiulike/fix_master/-/commit/9b4e4df7a3461c4c44ba610fb98040884002f3bb) | build: keep Pi 3 configs in LF format |
| 2026-08-31 | [e0995eb](https://github.com/wuxiulike/fix_master/-/commit/3c9d486355f84ae7c6709c0fef405aeb050e95e8) | fix: load Hermes messaging platform credentials |
| 2026-08-31 | [c5ada9d](https://github.com/wuxiulike/fix_master/-/commit/3640a2a2c9117531efa613bbf0151d0feb4723c6) | docs: record current AI KVM acceptance |
| 2026-08-31 | [62c18bf](https://github.com/wuxiulike/fix_master/-/commit/6764b5a74ef350c4eb82f204c1b5fe91c5aad4db) | docs: record repeated KEY2 timeout |
| 2026-08-31 | [09d2ec4](https://github.com/wuxiulike/fix_master/-/commit/70325ff558a982ce645977683b5f347e13e03f18) | fix: stabilize HDMI context validation |
| 2026-08-31 | [4200d42](https://github.com/wuxiulike/fix_master/-/commit/2654ce64d8c44cd468940950a8002b5dbc5ad0c7) | fix: load Hermes provider credentials |
| 2026-08-31 | [537d4dd](https://github.com/wuxiulike/fix_master/-/commit/0edcfe82590e78ee6cfa6e681d2fbd17069d1025) | fix: accept formatted KVM tool responses |
| 2026-08-31 | [f80a5ca](https://github.com/wuxiulike/fix_master/-/commit/62afad385a3da269c476f408507b27eb065cb34f) | docs: record Hermes KVM MCP recovery |
| 2026-08-31 | [323108d](https://github.com/wuxiulike/fix_master/-/commit/60a32b83cbbfffdc4d2792cd5becdd86595292c0) | fix: separate visual and content digests |
| 2026-08-31 | [89a8096](https://github.com/wuxiulike/fix_master/-/commit/a9e13782ebc627645213c5f7620d90f6026ea08f) | docs: record KVM observation recovery |
| 2026-08-31 | [5559dfe](https://github.com/wuxiulike/fix_master/-/commit/02db940f4aa53386756cfc1de4aa9e0d34678650) | docs: complete messaging KVM validation |
| 2026-08-31 | [dffa3e5](https://github.com/wuxiulike/fix_master/-/commit/960e9bd1b8f0e23400174d9ead6dfd125aca67c4) | docs: record stable observation checks |
| 2026-08-31 | [8a5e737](https://github.com/wuxiulike/fix_master/-/commit/49a9b4c398ca335006fd2472e640a0ccbed9e345) | fix: tolerate one-bit visual fingerprint jitter |
| 2026-08-31 | [dc3ebd4](https://github.com/wuxiulike/fix_master/-/commit/2bb63d0e9200f1d20d07dd9f76a93232679821d3) | docs: record ISO and emergency-stop validation |
| 2026-08-31 | [bf025e1](https://github.com/wuxiulike/fix_master/-/commit/77a235bc6aab710db1450ac09046505daabc00aa) | docs: record verification-stop fault injection |
| 2026-09-01 | [f4a43af](https://github.com/wuxiulike/fix_master/-/commit/f3554c84955500e796a43aabd610e3052eba1b17) | fix: support BIOS HID after safe boot |
| 2026-09-01 | [56a535c](https://github.com/wuxiulike/fix_master/-/commit/4c09528bcee72267353a151217d6976b3b7b3774) | docs: design task-authorized KVM console |
| 2026-09-01 | [0185a35](https://github.com/wuxiulike/fix_master/-/commit/f12666fdcab87b5416bf80022b95fa62c703fa82) | docs: harden KVM console channel design |
| 2026-09-01 | [9ed2a1a](https://github.com/wuxiulike/fix_master/-/commit/1caf897f737a90bd4c1e3e6a349a55a86947385d) | docs: plan automatic KVM task console |
| 2026-09-02 | [4c9a1b0](https://github.com/wuxiulike/fix_master/-/commit/d8494cfa8833bd90cb05d5a4ca5f6997a7ca55ca) | docs: design single-zero WSL2 KVM |
| 2026-09-02 | [1270497](https://github.com/wuxiulike/fix_master/-/commit/d8b68314f36b5694702cdefe983c8093114e268a) | docs: plan single Zero KVM endpoint |
| 2026-09-02 | [17a93c0](https://github.com/wuxiulike/fix_master/-/commit/4bf3597b05a583c274e93a2727830ebff136f182) | feat: define minimal Zero KVM profiles |
| 2026-09-02 | [89240c5](https://github.com/wuxiulike/fix_master/-/commit/afdff5aa270101fdfa1a6d0c07ab074d10c48c85) | feat: build and manage minimal Zero USB profiles |
| 2026-09-02 | [6755d1d](https://github.com/wuxiulike/fix_master/-/commit/f3794b932ae6457c28c651839ed6d6ef793dc7ce) | feat: gate KVM actions by USB profile |
| 2026-09-02 | [0b9bbeb](https://github.com/wuxiulike/fix_master/-/commit/fd772ad602f9240630d98ccc5215e3d21ac35482) | docs: make Zero plan test commands self-contained |
| 2026-09-02 | [82c2cdd](https://github.com/wuxiulike/fix_master/-/commit/b623d124ceedeaf88593cf8046128ea6a3bd590b) | feat: expose bounded Zero HDMI still capture |
| 2026-09-02 | [74d471e](https://github.com/wuxiulike/fix_master/-/commit/a88adc51b477caa1e6c287caa5c09dd893c579a9) | feat: persist Zero TC358743 capture setup |
| 2026-09-02 | [7124b3f](https://github.com/wuxiulike/fix_master/-/commit/e05b557ba493f43cf7c27fac8070ddd85dff4b36) | fix: harden Zero capture deployment |
| 2026-09-02 | [f845bbc](https://github.com/wuxiulike/fix_master/-/commit/aea66da733e9cba93cc569f21e4b6b073331d829) | fix: bound capture setup retries |
| 2026-09-02 | [7b6d9bd](https://github.com/wuxiulike/fix_master/-/commit/f2541f35a3a2db2ddb494088c1618983cac59827) | fix: close capture ssh upgrade race |
| 2026-09-02 | [5f7abd0](https://github.com/wuxiulike/fix_master/-/commit/724dec8f6d62b010e5a782809ac3a9518c37ed84) | feat: add offline Windows RNDIS rescue media |
| 2026-09-02 | [2afae63](https://github.com/wuxiulike/fix_master/-/commit/793db5123cc736616f1b919842d94f4afd204f74) | feat: update Zero local profile panel |
| 2026-09-02 | [118a31b](https://github.com/wuxiulike/fix_master/-/commit/28cbad7388a0346242a7d16de2a2403ebdba16d8) | docs: record blocked Zero endpoint preflight |
| 2026-09-02 | [f697610](https://github.com/wuxiulike/fix_master/-/commit/3ac1711a2447da2f12783504ec5c8cc78c7a2169) | fix: stabilize deployment archive line endings |
| 2026-09-02 | [f948f7b](https://github.com/wuxiulike/fix_master/-/commit/cc3e0383c6b09bd95cb2845c183c7a5c0f75d7f4) | test: verify committed deployment archive |
| 2026-09-02 | [acaa3a7](https://github.com/wuxiulike/fix_master/-/commit/03adf28a0b90657211831f78cbabbb0a865637a2) | test: skip archive check outside Git checkout |
| 2026-09-02 | [016dd6a](https://github.com/wuxiulike/fix_master/-/commit/0c35a2cab4a7cc6f6db1fdb7f0f4394ac6889717) | fix(zero-kvm): preserve installer executable mode |
| 2026-09-02 | [29989fe](https://github.com/wuxiulike/fix_master/-/commit/f9ba7d5fa413e5036ab554b58081c78ad734c16e) | fix(zero-kvm): tolerate absent mouse during release |
| 2026-09-02 | [45f2df6](https://github.com/wuxiulike/fix_master/-/commit/fb10a9d0e442dc08ef723f9f91b051cea3e9988e) | fix(zero-kvm): make root-managed SSH keys readable |
| 2026-09-02 | [a9902c8](https://github.com/wuxiulike/fix_master/-/commit/f65fc7dd99bddb3e477d6f061e055f0fe387c9d1) | fix(zero-kvm): skip HID release when host is detached |
| 2026-09-02 | [387d704](https://github.com/wuxiulike/fix_master/-/commit/e6659f03939dfe48ac616bbb572b7b48d3f98021) | fix(zero-kvm): enforce mass-storage media bounds |
| 2026-09-02 | [a2e35c4](https://github.com/wuxiulike/fix_master/-/commit/5414bd7b40a7fca6ecef436ddc7609b1bc637824) | fix(zero-kvm): pad small driver image portably |
| 2026-09-02 | [49a8871](https://github.com/wuxiulike/fix_master/-/commit/f98dd74f76dde2ca6d1babdd2a94d3d0c30fa1b5) | test(zero-kvm): exercise storage media policy |
| 2026-09-02 | [460cadd](https://github.com/wuxiulike/fix_master/-/commit/801ed12752050b434002984730fc0ae741528593) | docs(zero-kvm): record single-endpoint validation |
| 2026-09-03 | [9ab0afe](https://github.com/wuxiulike/fix_master/-/commit/1ed91d58d5ace7c7c42c9d172f9b9a5b749ffb3a) | fix(zero-kvm): deprioritize boot ISO verification I/O |
| 2026-09-03 | [88b0baa](https://github.com/wuxiulike/fix_master/-/commit/3b7af06fe8c6e39dd2f582e22aff09cd9f7bd452) | docs(zero-kvm): record cold-boot capture validation |
| 2026-09-03 | [bd9a07f](https://github.com/wuxiulike/fix_master/-/commit/4f71b5e2103da78c3c6b0e71e796446674260c29) | docs(zero-kvm): define Windows UEFI disk-image design |
| 2026-09-03 | [bd1b059](https://github.com/wuxiulike/fix_master/-/commit/5b1fed5dffd5606b022c350ef78ac9b175a346dd) | docs(zero-kvm): plan Windows UEFI image implementation |
| 2026-09-03 | [c9f6f7d](https://github.com/wuxiulike/fix_master/-/commit/1c199ca687f1a8a355247ba5d6be191efef67602) | feat(zero-kvm): support explicit Windows disk media |
| 2026-09-03 | [e4a73ad](https://github.com/wuxiulike/fix_master/-/commit/1c83ca35b8352d33465d0e324f2a851dd0a06be0) | feat(zero-kvm): build verified Windows UEFI disk images |
| 2026-09-03 | [1bd7913](https://github.com/wuxiulike/fix_master/-/commit/fa17e595ee8f128c5facfec3be7877afb25172b8) | docs(zero-kvm): record verified Windows UEFI image build |
| 2026-09-03 | [9b23ad5](https://github.com/wuxiulike/fix_master/-/commit/756ffd0188782bd4ed95ba65f1e643df931697c4) | docs(zero-kvm): record Windows disk deployment and BIOS blocker |
| 2026-09-03 | [b13cba6](https://github.com/wuxiulike/fix_master/-/commit/6c51593ba926fef22d89039d5827a2f0a032229e) | docs(zero-kvm): record Windows installer boot and test pause |

## 4. 已审核入库的截图/参考图片

逐一计算当前原始文件字节数和SHA256。摘要证明文件一致性，不替代图像内容识别；时间点和实际画面解读以对应硬件记录为准。

| 文件 | 字节数 | SHA256 |
| --- | ---: | --- |
| [outputs/zero-kvm-20260903-after-f7.png](../../outputs/zero-kvm-20260903-after-f7.png) | 370365 | `e811db611e404ad7023fabd3c91cfbfa4ef0543332134e9572da337966cb053a` |
| [outputs/zero-kvm-20260903-before.png](../../outputs/zero-kvm-20260903-before.png) | 412419 | `ff45c681601835b72eb904db10145ab17bab90700435591b850d1d754ba0a02e` |
| [outputs/zero-kvm-20260903-boot-1.png](../../outputs/zero-kvm-20260903-boot-1.png) | 411720 | `00d6485de71ce24e8cba4fa535f905847ea8061bdb476390b77f7b76aec7bf30` |
| [outputs/zero-kvm-20260903-boot-2.png](../../outputs/zero-kvm-20260903-boot-2.png) | 412094 | `332df8aca48b89ad876568c1102c5351ad4329d12ed9f2cca31646370f8cedf0` |
| [outputs/zero-kvm-20260903-boot-3.png](../../outputs/zero-kvm-20260903-boot-3.png) | 411807 | `39774a72065e033a7cd1a27af032b83909562ddfac00070e367de6144c751692` |
| [outputs/zero-kvm-20260903-return.png](../../outputs/zero-kvm-20260903-return.png) | 412378 | `a5ccaa79b339d028cda1849413fc0395e2e1c99afd47d63cdc7ea6ec6fb91d39` |
| [outputs/zero-win-delete-loop-frame1-20260903.png](../../outputs/zero-win-delete-loop-frame1-20260903.png) | 804084 | `27353d77c2baedbfbd2e6e40312ddffbaea7cea05d58465a9c78a1b07987e514` |
| [outputs/zero-win-delete-loop-frame3-20260903.png](../../outputs/zero-win-delete-loop-frame3-20260903.png) | 423904 | `2c67da25cc9f3f181d961517ac58a668c9a0afba93ac21f1027ec844e9c8c037` |
| [outputs/zero-win-f8-20260903.png](../../outputs/zero-win-f8-20260903.png) | 255550 | `16fd54c9f9243fbe6ff66de896dac5e84ab943aadc3bfa443b083e58151b681a` |
| [outputs/zero-win-final-bios-20260903.png](../../outputs/zero-win-final-bios-20260903.png) | 412199 | `fc6d9a42224960a0318981852ea4b5b24f900a9d3f75642fd0e63784a832b32e` |
| [outputs/zero-win-pre-deploy-20260903.png](../../outputs/zero-win-pre-deploy-20260903.png) | 412079 | `5a8c97dc91da578a3d6106e441c01512c4c7df9f6eb4f0aba14dc12558a49943` |
| [outputs/zero-win-uefi-selected-20260903.png](../../outputs/zero-win-uefi-selected-20260903.png) | 266554 | `d710f3f950137c618aa89aa53659374c24b709946066f91aab0f6c1168f6cd90` |
| [outputs/zero-win-usb-boot-loading-20260903.png](../../outputs/zero-win-usb-boot-loading-20260903.png) | 69681 | `761e4c7d81885c528ac03fcd06da2162bf456a7ed6810d7d1d47295b0d6cd7f4` |
| [outputs/zero-win-usb-info-20260903.png](../../outputs/zero-win-usb-info-20260903.png) | 344410 | `5faa6a26cb0e7fd207172289c9b714651099cc2e58f3406c22872f0a1c3428a0` |
| [references/images/codex-clipboard-407268a8-e2f4-4cf0-8290-620d8c8ba0c5.png](../../references/images/codex-clipboard-407268a8-e2f4-4cf0-8290-620d8c8ba0c5.png) | 18856 | `db03069117bd357510b30e4dde7821ffa77fd9e5614d87eb5ad72c3661fa29fa` |
| [references/images/codex-clipboard-6646a096-a925-4e65-9625-ddce41962867.png](../../references/images/codex-clipboard-6646a096-a925-4e65-9625-ddce41962867.png) | 184086 | `a11d453cbeb6f2fcf29d82c0ca535e3e4afa5a6726325f80c010a78f917db868` |
| [references/images/codex-clipboard-68db7136-929d-46e3-9c87-5de5835235f2.png](../../references/images/codex-clipboard-68db7136-929d-46e3-9c87-5de5835235f2.png) | 118617 | `714239cf5cb9cf27ce4691f108e63e0d74a23d9549202df0e0770bc117167209` |
| [references/images/codex-clipboard-c3925e88-937e-43b9-9699-892cdeb010bd.png](../../references/images/codex-clipboard-c3925e88-937e-43b9-9699-892cdeb010bd.png) | 428118 | `496051783dd4a0f6b2bef88e2a0646d4f15a20f8d4ab104130b132aed3f827bc` |

## 5. Windows正式构建证据

原件在 `H:\py\fix_master\artifacts\windows-uefi\build-20260903\`，归档副本按原始字节复制，三项摘要与源件一致：

| 文件 | 字节数 | SHA256 |
| --- | ---: | --- |
| [build-report.json](evidence/windows-uefi-20260903/build-report.json) | 230436 | `b9e3d1ef1686f9cda1d03d571dc693787f6f6e2b7bb363e65a67c803e26f986c` |
| [commands.log](evidence/windows-uefi-20260903/commands.log) | 865423 | `be9f862a51f4c0865145bf2886b52e6873415013e573ef43d95437a04b52a950` |
| [wim-answer-check.json](evidence/windows-uefi-20260903/wim-answer-check.json) | 1434 | `3aa75d731aa19d403e79ce7bac79f25210c6b4e2363d9dc8d0ff4a4d905efb92` |
| wim-answer-check.log（仅本地） | 131990794 | `4e3d80ce2320b82891b5a1372f48d3f179dcd863c9aa4604fdd333e3cdb40420` |

最后一项是完整WIM目录枚举输出，体积大，不加入Git；其补充结论JSON已入库。[归档说明](evidence/windows-uefi-20260903/README.md)说明这些文件的适用边界。

正式镜像：`H:\py\fix_master\artifacts\windows-uefi\windows-uefi.img`，8589934592字节，SHA256 `d3b740eef954c0dc574d6f773e61ea11309096747c302a225c5a7b2e6f60c7aa`，本地与Zero已完整核验。原ISO：`F:\迅雷下载\Win11_25H2_Chinese_Simplified_x64_v2.iso`，8543608832字节，SHA256 `7408581e67bc455ebaafb9230e531abf45b1c8864a22114a1b03893f897102e4`。二者都不提交Git。

本地 `pre-deploy-20260903\` 是旧配置/清单快照，不等于远端部署备份。远端六受管文件备份位于 `/var/backups/zero-windows-uefi-20260903.hMklAw`，具体SHA256见[runbook](../hardware/windows-uefi-usb-runbook.md)。不把暂存文件名当成仍存在的正式文件；旧镜像暂存路径已在发布时移动。

## 6. 本次文档归档的验证记录

- WSL Zero：运行325项，全部通过，无跳过，6.016秒。
- WSL Pi 3：运行212项，1项因缺少jsonschema跳过，其余通过，2.497秒；不把跳过当schema集成通过。
- 两套WSL Python编译通过，Shell语法通过；Zero发布摘要44/44通过。
- Windows首次命令漏设PYTHONPATH：运行271项，14跳过、1个模块导入错误（kvm_executor）。这是调用环境错误，不是通过记录。
- Windows设置正确PYTHONPATH后：Zero运行325项，18项平台/依赖跳过，其余通过，23.943秒；Pi 3运行212项全部通过，2.041秒；编译通过。没有改运行时代码来规避失败。
- 大ISO构建、Zero上部署及目标BIOS/安装程序实测属于此前硬件记录，本次归档未重做。
- 独立文档复核：Critical 0、Important 0；一个Minor为capture_busy字段说明，已明确顶层error=capture_error、detail=capture_busy。结论只适用于文档，不扩展为产品验收。
- 新文档全部相对文件链接已验证存在，三份原始证据在Git暂存区的摘要与本地源件一致；旧硬件记录中的仓库内绝对链接已改为GitLab可解析的相对链接。
- 首次归档提交范围24文件，不含运行时代码、用户原有未提交文字、临时截图、RAW或大型介质。当时因敏感历史暂停推送；随后用户明确授权脱敏，处理过程和本轮验证见[发布记录](release-sanitization-20260903.md)。

## 7. 未入库但保留本地的资料

- `.superpowers/brainstorm` 临时预览/会话状态。
- 未跟踪的 `outputs/*.raw`（JSON+二进制采集原始流）及未审核临时PNG；可能重复或含目标桌面信息，不批量上传。
- 用户已有未提交文档修改：`docs/superpowers/plans/2026-08-29-ai-kvm-03-zero-usb-profiles.md`，不擅自提交其中新增的无关文字。
- 大型ISO、IMG、WIM/SWM、FAT32中间文件与完整回读目录，保留在本地/Zero；不删除来腾空间。
- 真实密码、API Key、私钥、渠道令牌与私有运行状态，不作为开发细节公开归档。

## 8. 后续维护本索引

新增功能应追加设计/实现/测试/实机证据，不能把旧快照日期改成今天来冒充新测。修改介质要有新大小/摘要；修改固件/HID/网络要有目标侧验证；每次结束要明确活动Profile、剩余任务与用户授权边界。历史文档保留，现行入口指向最新结论。
