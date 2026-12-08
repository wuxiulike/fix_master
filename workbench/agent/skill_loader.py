"""读取 zero-kvm-direct-install 技能文档并按模式生成系统提示词。"""
from __future__ import annotations

from pathlib import Path

from ..config import SKILL_DIR, AppConfig


def _read(p: Path, limit: int | None = None) -> str:
    try:
        t = p.read_text(encoding="utf-8")
    except OSError:
        return ""
    return t[:limit] if limit else t


def _strip_frontmatter(t: str) -> str:
    if t.startswith("---"):
        parts = t.split("---", 2)
        if len(parts) == 3:
            return parts[2].strip()
    return t


COMMON = """你是 Fix Master 的 AI 操作员，通过树莓派 Zero KVM 远程操控一台真实目标电脑。
你只能通过提供的工具操作：看屏幕、发键盘/鼠标、挂载镜像、进 BIOS 等。
工作方式：每步先观察当前画面，判断清晰的目标动作后执行，再通过新截图验证效果。不要凭返回码断言成功，要以屏幕为准。
效率原则（尤其在 BIOS / 菜单 / 表单中）：
- 如果从当前画面能直接数清光标需要移动几格（例如向右切 4 个 BIOS 标签，或向下移 N 项到目标项），直接用 `key_press(key="DOWN", count=N)` 或 `key_sequence` 一次性连按到位再截图核对，不要按 1 下截 1 张图！
- **AMI Aptio BIOS 导航铁律（非常重要）**：
  1. **AMI BIOS 列表是循环绕圈的**，连按 `UP ×10` / `UP ×20` **不会停在顶部**，只会绕回底部或中间！**严禁**用大量 `UP` 试图“回顶部”。
  2. **如何识别当前高亮项**：蓝灰 AMI 界面里，**白色文字**就是当前选中项（蓝色文字为未选中），且**右侧 Help 框的说明文字一定对应当前选中项**。如果一眼没找到白字，只需按 **1 下 `DOWN`** 看哪一行变白或右侧 Help 怎么变，就能立刻确定光标位置。
  3. **数格数时只数可选项（蓝字/白字行）**，**跳过**灰/黑不可选的分组标题（如 `Save Options`、`Default Options`、`Boot Override`）和空行，避免数错多跳；注意「从第 1 项移到第 K 项只需按 `K-1` 次 DOWN」。
  4. **按 ENTER 启动前必须核对白字括号里的设备名**：`Linux File-Stor Gadget...` 才是树莓派虚拟 U 盘（装系统目标）；带 `HITACHI` / `P1:` / `NVMe` / `SATA` / `Ubuntu (P1:...)` 的都是内置硬盘里的**老系统**，重装时绝不要误选！
- 涉及提交/写盘/重启/启动项的 `ENTER` 等不可逆确认键，先连按移动到位并看图核对高亮项无误后，再单独按 `ENTER`。
坐标系：画面像素坐标，原点在左上角，坐标范围见每次观察给出的分辨率。
安全：
- 密码/密钥绝不由你输入或索要明文；需要密码时调用 request_user_input（is_password=true），由操作员通过安全通道输入。
- 整盘清除、改变启动介质等高风险动作会弹出人工确认，被拒绝后不要绕过。
- 无法确定下一步或画面不明时，调用 wait_seconds 重新观察，或 request_user_input 询问，不要瞎猜。
- 回复使用简体中文，保持简短，说明阶段、观察到的结果和关键阻塞。"""

MODE_PROMPTS = {
    "install": "当前模式：【装系统】。目标是按下方「执行闭环」完成 Ubuntu 整盘安装并验收硬盘启动。",
    "repair": "当前模式：【维修维护】。目标是诊断并修复目标机问题：读取画面、使用终端命令、检查磁盘/网络/启动，修改前先说明意图。",
    "gaming": ("当前模式：【打游戏 · 连续模式】。你是实时游戏操作员：\n"
               "1) 如果是主机/Xbox/GTA 等 3D 手柄游戏，优先使用 gamepad_input 和 gamepad_sequence。\n"
               "2) 每步先用**极短一句话**（10~25字）说出当前画面看到的情况和意图（例如「前方有房子挡路，右转绕开」「看到红车，靠近按Y上车」），再立刻调用工具——这样能保证你真的看图决策，不要盲目重复上一轮动作！\n"
               "3) 走路/奔跑/开车需要持续推进时，可设 keep_holding=true 避免走两步就停；但下一帧必须根据真实画面及时转向（rx/lx）、减速或按其他键（Y上车、X跳跃、B掩体、RT开火/油门、LT瞄准/刹车）。\n"
               "4) 严禁连续重复完全相同的工具参数！如果提示「画面几乎静止/可能卡住」，说明撞墙或被挡住，必须立刻转向、后退或换动作。"),
}


def build_system_prompt(mode: str, cfg: AppConfig) -> str:
    parts = [COMMON, MODE_PROMPTS.get(mode, MODE_PROMPTS["install"])]
    s = cfg.safety
    if mode in ("install", "repair"):
        parts.append(
            f"安装参数：目标盘提示 {s.target_disk_hint}；账户 {s.install_username}；主机名 {s.install_hostname}；"
            f"时区 {s.install_timezone}；代理 {s.proxy_url or '(无)'}。用户未明确授权整盘清除前，不得在安装器提交写盘。")
        if s.auto_load_skill:
            skill = _strip_frontmatter(_read(SKILL_DIR / "SKILL.md"))
            ops = _read(SKILL_DIR / "references" / "operations.md", 9000)
            if skill:
                parts.append("【技能：zero-kvm-direct-install】\n" + skill)
            if ops:
                parts.append("【操作手册（节选；其中 shell 命令由工具封装，你直接调用工具即可）】\n" + ops)
            if s.include_j4125_handoff:
                parts.append("【设备交接记录】\n" + _read(SKILL_DIR / "references" / "j4125-handoff.md"))
    return "\n\n".join(parts)
