"""演示后端：用 Pillow 渲染可交互的 1280x720 虚拟目标机画面。"""
from __future__ import annotations

import io
import random
import time
import uuid
from collections import deque
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .base import (PROFILES, ActionResult, FrameData, KVMBackend, SystemStatus, normalize_key)

W, H = 1280, 720
SCENES = ("bios", "ubuntu_live", "desktop_repair", "arcade_game")
ISO_PATHS = {"boot-ubuntu": "/srv/zero-kvm/images/ubuntu-26.04.1-desktop-amd64.iso",
             "boot-windows": "/srv/zero-kvm/images/windows11.iso"}

BIOS_TABS = ["Main", "Advanced", "Boot", "Security", "Save & Exit"]
BIOS_ITEMS = {
    0: ["BIOS Vendor            American Megatrends", "Project Version        1090NP-12-GMR-V142",
        "Processor             Intel(R) Celeron(R) J4125 @ 2.00GHz", "Total Memory          8192 MB",
        "System Date           [Fri 11/27/2026]", "System Time           [21:05:00]"],
    1: ["USB Configuration", "CSM Support           [Disabled]", "Secure Boot           [Disabled]",
        "Network Stack         [Disabled]"],
    2: ["Boot Option #1        [ubuntu]", "Boot Option #2        [UEFI: USB Virtual CDROM]", "Fast Boot             [Disabled]",
        "Setup Prompt Timeout  1"],
    3: ["Administrator Password   Not Installed", "User Password            Not Installed"],
    4: ["Save Changes and Reset", "Discard Changes and Reset", "Boot Override: ubuntu (HITACHI HTS545025B9A300)",
        "Boot Override: UEFI: Built-in EFI Shell", "Boot Override: UEFI: USB Virtual CDROM"],
}
LIVE_STEPS = ["Welcome", "Keyboard", "Disk setup", "Account", "Ready to install", "Installing", "Complete"]

TERM_HELP = "命令: lsblk, uname -a, lsb_release -ds, ip a, df -h, free -h, findmnt /, dmesg | tail, clear"


@lru_cache(maxsize=64)
def font(size: int, mono: bool = False, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    names = (["consola.ttf", "DejaVuSansMono.ttf", "cour.ttf"] if mono else
             ["msyhbd.ttc" if bold else "msyh.ttc", "segoeuib.ttf" if bold else "segoeui.ttf",
              "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", "arial.ttf"])
    for n in names:
        for base in ("C:/Windows/Fonts/", "/usr/share/fonts/truetype/dejavu/", ""):
            try:
                return ImageFont.truetype(base + n, size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def in_rect(x: float, y: float, r: tuple[int, int, int, int]) -> bool:
    return r[0] <= x <= r[2] and r[1] <= y <= r[3]


class MockKVMBackend(KVMBackend):
    name = "mock"

    def __init__(self, jpeg_quality: int = 80):
        self.jpeg_quality = jpeg_quality
        self.connected = False
        self.boot_id = str(uuid.uuid4())
        self.profile = "runtime"
        self.generation = 1
        self.edid_720p = False
        self.ami_minimal = False
        self.scene = "bios"
        self.cursor = (W // 2, H // 2)
        self.recent_keys: deque[str] = deque(maxlen=6)
        self.rnd = random.Random(7)
        self.installed = False
        self.typed_secret_len = 0
        # BIOS
        self.bios_tab = 4
        self.bios_item = 0
        self.bios_msg = ""
        # Live installer
        self.live_step = 0
        self.live_started = 0.0
        self.live_terminal = False
        # Desktop
        self.logged_in = False
        self.term_lines: list[str] = ["Ubuntu 26.04.1 LTS fixmaster-j4125 tty1", TERM_HELP]
        self.term_input = ""
        # Game
        self.game_reset()

    # ---------------- 生命周期 ----------------
    async def connect(self) -> ActionResult:
        self.connected = True
        return ActionResult(message="演示模式已就绪（虚拟目标机）")

    async def disconnect(self) -> None:
        self.connected = False

    async def get_status(self) -> SystemStatus:
        links = ["hid.usb0", "mass_storage.usb0"] if self.ami_minimal else [
            "hid.usb0", "hid.usb1", "hid.usb2", "mass_storage.usb0"]
        return SystemStatus(
            connected=self.connected, mode="mock", host="demo", boot_id=self.boot_id, udc_state="configured",
            usb_links=links, hdmi_signal=True, hdmi_resolution=f"{W}x{H}", hdmi_fps=60.0, profile=self.profile,
            generation=self.generation, iso_file=ISO_PATHS.get(self.profile, ""), iso_ro=True if self.profile in ISO_PATHS else None,
            edid_720p_active=self.edid_720p, ami_minimal_usb=self.ami_minimal, scene=self.scene)

    def set_scene(self, scene: str) -> None:
        if scene not in SCENES:
            raise ValueError(f"未知场景: {scene}")
        self.scene = scene
        if scene == "arcade_game":
            self.game_reset()
        if scene == "desktop_repair":
            self.logged_in = True
            self.installed = True
        if scene == "ubuntu_live":
            self.live_step, self.live_terminal = 0, False

    # ---------------- 输入 ----------------
    async def key_press(self, key: str) -> ActionResult:
        k = normalize_key(key)
        self.recent_keys.append(k)
        self._on_key(k)
        return ActionResult(message=f"已按下 {k}")

    async def key_combo(self, keys: list[str]) -> ActionResult:
        ks = [normalize_key(k) for k in keys]
        self.recent_keys.append("+".join(ks))
        if ks == ["CTRL", "ALT", "T"]:
            if self.scene == "ubuntu_live":
                self.live_terminal = True
            elif self.scene == "desktop_repair" and self.logged_in:
                self.term_lines.append("(终端已就绪)")
        elif ks == ["ALT", "F4"] and self.scene == "ubuntu_live":
            self.live_terminal = False
        elif ks == ["CTRL", "ALT", "DELETE"] and self.scene != "bios":
            self._reboot_to_bios()
        return ActionResult(message=f"已按下组合键 {'+'.join(ks)}")

    async def type_text(self, text: str) -> ActionResult:
        self.recent_keys.append(f"“{text[:12]}”")
        if self.scene == "arcade_game":
            for ch in text:
                self._game_key("SPACE" if ch == " " else ch.upper())
        elif self._terminal_active():
            for ch in text:
                if ch == "\n":
                    self._term_exec()
                else:
                    self.term_input += ch
        elif self.scene == "ubuntu_live" and self.live_step == 3:
            self.typed_secret_len += len(text)
        return ActionResult(message=f"已输入 {len(text)} 个字符")

    async def secret_type(self, secret: str) -> ActionResult:
        n = len(secret)
        self.recent_keys.append("●" * min(n, 8))
        if self.scene == "ubuntu_live" and self.live_step == 3:
            self.typed_secret_len = n
        elif self.scene == "desktop_repair" and not self.logged_in:
            self.typed_secret_len = n
        return ActionResult(message=f"已通过安全通道输入 {n} 个字符")

    async def mouse_move(self, x: int, y: int, width: int, height: int, allow_rel_fallback: bool = False) -> ActionResult:
        self.cursor = (max(0, min(W - 1, int(x))), max(0, min(H - 1, int(y))))
        return ActionResult(message=f"鼠标移动到 ({self.cursor[0]}, {self.cursor[1]})")

    async def mouse_move_relative(self, dx: int, dy: int) -> ActionResult:
        nx = max(0, min(W - 1, self.cursor[0] + int(dx)))
        ny = max(0, min(H - 1, self.cursor[1] + int(dy)))
        self.cursor = (nx, ny)
        return ActionResult(message=f"鼠标相对移动 ({dx}, {dy}) → ({nx}, {ny})")

    async def mouse_click(self, button: str, x: int | None, y: int | None, width: int, height: int,
                          double: bool = False, allow_rel_fallback: bool = False) -> ActionResult:
        if x is not None and y is not None:
            self.cursor = (max(0, min(W - 1, int(x))), max(0, min(H - 1, int(y))))
        cx, cy = self.cursor
        self._on_click(cx, cy, button)
        return ActionResult(message=f"点击 {button} @ ({cx}, {cy})")

    async def mouse_scroll(self, amount: int) -> ActionResult:
        a = max(-127, min(127, int(amount)))
        self.recent_keys.append(f"SCROLL{'+' if a > 0 else ''}{a}")
        return ActionResult(message=f"滚轮 {a}")

    async def gamepad_state(self, buttons: int, lx: int, ly: int, rx: int, ry: int) -> ActionResult:
        self.gp_state = (int(buttons), int(lx), int(ly), int(rx), int(ry))
        if self.scene == "arcade_game":
            if lx < -10000:
                self._game_key("A")
            elif lx > 10000:
                self._game_key("D")
            if ly < -10000:
                self._game_key("W")
            elif ly > 10000:
                self._game_key("S")
            if buttons & ((1 << 0) | (1 << 7)):
                self._game_key("SPACE")
        return ActionResult(message="手柄状态已更新")

    async def gamepad_release(self) -> ActionResult:
        self.gp_state = (0, 0, 0, 0, 0)
        return ActionResult(message="手柄已归中释放")

    # ---------------- 硬件控制 ----------------
    async def boot_entry(self, key="DELETE", trigger="none", duration_ms=18000, interval_ms=250, delay_ms=0) -> ActionResult:
        if normalize_key(key) not in ("DELETE", "F2", "F12", "ESC"):
            return ActionResult(ok=False, message="该按键不是常见 BIOS 入口键")
        self._reboot_to_bios()
        return ActionResult(message=f"已在重启窗口连按 {key}，进入 BIOS")

    async def set_profile(self, profile: str) -> ActionResult:
        if profile not in PROFILES:
            return ActionResult(ok=False, message=f"未知 profile: {profile}")
        self.profile = profile
        self.generation += 1
        return ActionResult(message=f"已切换到 {profile}（generation {self.generation}）",
                            details={"profile": profile, "generation": self.generation})

    async def toggle_ami_minimal_usb(self, enable: bool) -> ActionResult:
        self.ami_minimal = bool(enable)
        return ActionResult(message="AMI 精简 USB（键盘+ISO）已" + ("启用" if enable else "恢复"))

    async def apply_720p_edid(self, enable: bool) -> ActionResult:
        self.edid_720p = bool(enable)
        return ActionResult(message="720p EDID 已" + ("应用" if enable else "恢复为原始 EDID"))

    async def deploy_live_tap(self) -> ActionResult:
        return ActionResult(message="已在 Live 的 /tmp 部署临时触控脚本（演示）")

    async def run_live_tap(self, x: int, y: int) -> ActionResult:
        self._on_click(int(x), int(y), "left")
        self.cursor = (int(x), int(y))
        return ActionResult(message=f"Live 触控点击 ({x}, {y})")

    async def run_diagnostic(self, command_id: str) -> ActionResult:
        out = {
            "pi_health": "boot_id=%s\nload average: 0.12 0.09 0.05\ntemp=41.2'C\nthrottled=0x0" % self.boot_id,
            "usb_gadget": "3f980000.usb configured\nlinks: hid.usb0 mass_storage.usb0" + ("" if self.ami_minimal else " hid.usb1 hid.usb2"),
            "hdmi_timings": f"Active width: {W}\nActive height: {H}\nPixelclock: 74250000 Hz (60.00 fps)",
            "iso_list": "\n".join(ISO_PATHS.values()),
            "pi_dmesg_usb": "[  12.3] dwc2 3f980000.usb: bound driver configfs-gadget\n[  13.1] configfs-gadget gadget: high-speed config #1",
        }.get(command_id)
        if out is None:
            return ActionResult(ok=False, message=f"未知诊断项: {command_id}")
        return ActionResult(message=out, details={"command_id": command_id})

    # ---------------- 场景逻辑 ----------------
    def _terminal_active(self) -> bool:
        return (self.scene == "desktop_repair" and self.logged_in) or (self.scene == "ubuntu_live" and self.live_terminal)

    def _reboot_to_bios(self) -> None:
        self.scene = "bios"
        self.bios_tab, self.bios_item, self.bios_msg = 4, 0, ""
        self.logged_in = False
        self.live_terminal = False

    def _boot_default(self) -> None:
        if self.profile in ISO_PATHS and not self.installed:
            self._boot_live()
        elif self.installed:
            self.scene, self.logged_in, self.typed_secret_len = "desktop_repair", False, 0
        else:
            self.bios_msg = "Reboot and Select proper Boot device (未找到可启动设备)"

    def _boot_live(self) -> None:
        if self.profile != "boot-ubuntu":
            self.bios_msg = "USB Virtual CDROM: 未挂载 Ubuntu 镜像（请先切换到 boot-ubuntu）"
            return
        self.scene, self.live_step, self.live_terminal, self.typed_secret_len = "ubuntu_live", 0, False, 0

    def _bios_activate(self) -> None:
        if self.bios_tab != 4:
            self.bios_msg = "（演示）该项只读"
            return
        i = self.bios_item
        if i == 0:
            self._boot_default()
        elif i == 1:
            self.bios_msg = "已放弃更改"
        elif i == 2:
            if self.installed:
                self.scene, self.logged_in, self.typed_secret_len = "desktop_repair", False, 0
            else:
                self.bios_msg = "ubuntu 启动项不可用：内置盘尚未安装系统"
        elif i == 3:
            self.bios_msg = "UEFI Shell 版本 2.2（演示未实现）：请用 Boot Override: USB Virtual CDROM"
        elif i == 4:
            self._boot_live()

    def _live_next(self) -> None:
        if self.live_step < 4:
            self.live_step += 1
        elif self.live_step == 4:
            self.live_step, self.live_started = 5, time.time()
        elif self.live_step == 6:
            self.installed = True
            self.live_step = 7  # 提示移除安装介质
        elif self.live_step == 7:
            if self.profile in ISO_PATHS:
                self._boot_live()
            else:
                self.scene, self.logged_in, self.typed_secret_len = "desktop_repair", False, 0

    def _on_key(self, k: str) -> None:
        if self.scene == "bios":
            if k == "RIGHT":
                self.bios_tab, self.bios_item = (self.bios_tab + 1) % 5, 0
            elif k == "LEFT":
                self.bios_tab, self.bios_item = (self.bios_tab - 1) % 5, 0
            elif k == "DOWN":
                self.bios_item = (self.bios_item + 1) % len(BIOS_ITEMS[self.bios_tab])
            elif k == "UP":
                self.bios_item = (self.bios_item - 1) % len(BIOS_ITEMS[self.bios_tab])
            elif k == "ENTER":
                self._bios_activate()
            elif k == "F10":
                self._boot_default()
        elif self.scene == "ubuntu_live":
            if self.live_terminal:
                self._term_key(k)
            elif k == "ENTER":
                self._live_next()
        elif self.scene == "desktop_repair":
            if not self.logged_in:
                if k == "ENTER":
                    if self.typed_secret_len > 0:
                        self.logged_in = True
                    else:
                        self.bios_msg = "请先输入密码"
            else:
                self._term_key(k)
        elif self.scene == "arcade_game":
            self._game_key(k)

    def _term_key(self, k: str) -> None:
        if k == "ENTER":
            self._term_exec()
        elif k == "BACKSPACE":
            self.term_input = self.term_input[:-1]
        elif len(k) == 1:
            self.term_input += k.lower()
        elif k == "SPACE":
            self.term_input += " "

    def _term_exec(self) -> None:
        cmd = self.term_input.strip()
        self.term_lines.append(f"wuxiu@fixmaster-j4125:~$ {cmd}")
        self.term_input = ""
        disk = "sda      8:0    0 232.9G  0 disk\n├─sda1   8:1    0   512M  0 part /boot/efi\n└─sda2   8:2    0 232.4G  0 part /" if self.installed else \
            "sda      8:0    0 232.9G  0 disk  (HITACHI HTS545025B9A300)"
        outs = {
            "lsblk": "NAME   MAJ:MIN RM   SIZE RO TYPE MOUNTPOINTS\n" + disk,
            "uname -a": "Linux fixmaster-j4125 7.0.0-generic #1 SMP x86_64 GNU/Linux",
            "lsb_release -ds": "Ubuntu 26.04.1 LTS",
            "ip a": "2: enp1s0: <BROADCAST,MULTICAST,UP> inet 192.168.1.88/24",
            "df -h": "/dev/sda2  229G  7.1G  210G  4% /",
            "free -h": "Mem: 7.6Gi total  1.2Gi used  5.9Gi free",
            "findmnt /": "TARGET SOURCE    FSTYPE\n/      /dev/sda2 ext4",
            "dmesg | tail": "[ 2.1] sd 0:0:0:0: [sda] Attached SCSI disk\n[ 5.4] EXT4-fs (sda2): mounted filesystem",
            "help": TERM_HELP,
        }
        if cmd == "clear":
            self.term_lines = []
        elif cmd in outs:
            self.term_lines.extend(outs[cmd].split("\n"))
        elif cmd:
            self.term_lines.append(f"{cmd.split()[0]}: command not found（演示终端）")
        self.term_lines = self.term_lines[-14:]

    def _on_click(self, x: int, y: int, button: str) -> None:
        if self.scene == "bios":
            for i in range(5):
                if in_rect(x, y, (40 + i * 170, 56, 200 + i * 170, 92)):
                    self.bios_tab, self.bios_item = i, 0
                    return
            for i in range(len(BIOS_ITEMS[self.bios_tab])):
                if in_rect(x, y, (50, 120 + i * 40, 780, 156 + i * 40)):
                    if self.bios_item == i:
                        self._bios_activate()
                    self.bios_item = i
                    return
        elif self.scene == "ubuntu_live":
            if in_rect(x, y, (1020, 636, 1220, 684)):
                self._live_next()
            elif self.live_step == 2:
                pass
        elif self.scene == "arcade_game":
            self._game_click(x, y)

    # ---------------- 游戏 ----------------
    def game_reset(self) -> None:
        self.player = [W // 2, H // 2]
        self.targets: list[dict] = []
        self.score, self.combo, self.best_combo = 0, 0, 0
        self.game_start = time.time()
        self.game_over = False
        self.trail: deque[tuple[int, int]] = deque(maxlen=18)
        for _ in range(4):
            self._spawn()

    def _spawn(self) -> None:
        self.targets.append({"x": self.rnd.randint(80, W - 80), "y": self.rnd.randint(120, H - 80), "r": 34,
                             "born": time.time()})

    def _game_tick(self) -> None:
        now = time.time()
        if self.game_over:
            return
        if now - self.game_start >= 60:
            self.game_over = True
            return
        for t in list(self.targets):
            if now - t["born"] > 6:
                self.targets.remove(t)
                self.combo = 0
        while len(self.targets) < 4:
            self._spawn()

    def _game_key(self, k: str) -> None:
        if self.game_over:
            if k == "ENTER":
                self.game_reset()
            return
        dx = {"A": -56, "LEFT": -56, "D": 56, "RIGHT": 56}.get(k, 0)
        dy = {"W": -56, "UP": -56, "S": 56, "DOWN": 56}.get(k, 0)
        if dx or dy:
            self.player[0] = max(30, min(W - 30, self.player[0] + dx))
            self.player[1] = max(110, min(H - 30, self.player[1] + dy))
            self.trail.append((self.player[0], self.player[1]))
            for t in list(self.targets):
                if (t["x"] - self.player[0]) ** 2 + (t["y"] - self.player[1]) ** 2 <= (t["r"] + 26) ** 2:
                    self._hit(t, 5)
        elif k in ("SPACE", "J", "K"):
            for t in list(self.targets):
                if (t["x"] - self.player[0]) ** 2 + (t["y"] - self.player[1]) ** 2 <= 170 ** 2:
                    self._hit(t, 8)

    def _hit(self, t: dict, base: int) -> None:
        if t in self.targets:
            self.targets.remove(t)
        self.combo += 1
        self.best_combo = max(self.best_combo, self.combo)
        self.score += base * max(1, self.combo)

    def _game_click(self, x: int, y: int) -> None:
        if self.game_over:
            self.game_reset()
            return
        for t in list(self.targets):
            if (t["x"] - x) ** 2 + (t["y"] - y) ** 2 <= (t["r"] + 8) ** 2:
                self._hit(t, 10)
                return
        self.combo = 0

    # ---------------- 渲染 ----------------
    async def capture_frame(self) -> FrameData:
        if self.scene == "ubuntu_live" and self.live_step == 5 and time.time() - self.live_started >= 12:
            self.live_step = 6
        if self.scene == "arcade_game":
            self._game_tick()
        img = {"bios": self._r_bios, "ubuntu_live": self._r_live, "desktop_repair": self._r_desktop,
               "arcade_game": self._r_game}[self.scene]()
        self._draw_cursor(img)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=self.jpeg_quality)
        return FrameData(jpeg_bytes=buf.getvalue(), width=W, height=H, timestamp=time.time(), source="mock", scene=self.scene)

    def _draw_cursor(self, img: Image.Image) -> None:
        d = ImageDraw.Draw(img)
        x, y = self.cursor
        d.polygon([(x, y), (x, y + 22), (x + 6, y + 17), (x + 11, y + 28), (x + 15, y + 26), (x + 10, y + 16), (x + 17, y + 16)],
                  fill="white", outline="black")
        if self.recent_keys:
            txt = "  ".join(self.recent_keys)
            d.rounded_rectangle((10, H - 34, 30 + len(txt) * 9, H - 6), 8, fill=(0, 0, 0, 200))
            d.text((20, H - 32), "⌨ " + txt, font=font(16), fill=(120, 230, 255))

    def _r_bios(self) -> Image.Image:
        img = Image.new("RGB", (W, H), (0, 0, 168))
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, W, 40), fill=(170, 170, 170))
        d.text((W // 2, 20), "Aptio Setup Utility - Copyright (C) 2020 American Megatrends, Inc.", font=font(20, bold=True),
               fill="black", anchor="mm")
        for i, name in enumerate(BIOS_TABS):
            sel = i == self.bios_tab
            d.rectangle((40 + i * 170, 56, 200 + i * 170, 92), fill=(255, 170, 0) if sel else (0, 0, 120),
                        outline=(200, 200, 200))
            d.text((120 + i * 170, 74), name, font=font(20, bold=True), fill="black" if sel else "white", anchor="mm")
        d.rectangle((40, 108, 800, 640), outline=(200, 200, 200), width=2)
        d.rectangle((820, 108, 1240, 640), outline=(200, 200, 200), width=2)
        for i, line in enumerate(BIOS_ITEMS[self.bios_tab]):
            y = 120 + i * 40
            if i == self.bios_item:
                d.rectangle((50, y, 780, y + 36), fill=(255, 170, 0))
            d.text((64, y + 6), line, font=font(22, mono=True), fill="black" if i == self.bios_item else "white")
        d.text((840, 124), "Help", font=font(20, bold=True), fill=(255, 220, 120))
        d.text((840, 160), "←→ Select Screen\n↑↓ Select Item\nEnter Select\nF10 Save & Reset\nESC Exit", font=font(20, mono=True),
               fill="white", spacing=8)
        iso = ISO_PATHS.get(self.profile, "(无)")
        d.text((840, 340), f"USB profile: {self.profile}\nISO: {iso.split('/')[-1] if iso != '(无)' else iso}\nAMI 精简USB: {'是' if self.ami_minimal else '否'}",
               font=font(16, mono=True), fill=(160, 220, 255), spacing=6)
        if self.bios_msg:
            d.rectangle((60, 570, 780, 620), fill=(120, 0, 0), outline="white")
            d.text((74, 582), self.bios_msg[:56], font=font(18), fill="white")
        d.text((40, 660), "Version 2.20.1271. Copyright (C) 2020 American Megatrends, Inc.", font=font(16, mono=True), fill=(200, 200, 200))
        return img

    def _r_live(self) -> Image.Image:
        img = Image.new("RGB", (W, H), (245, 245, 245))
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, W, 56), fill=(119, 41, 83))
        d.text((24, 28), "Install Ubuntu 26.04.1 LTS", font=font(24, bold=True), fill="white", anchor="lm")
        step = min(self.live_step, 6)
        for i, s in enumerate(LIVE_STEPS):
            y = 100 + i * 52
            active = i == step
            d.ellipse((30, y, 52, y + 22), fill=(233, 84, 32) if active else (190, 190, 190))
            d.text((66, y + 11), s, font=font(20, bold=active), fill=(40, 40, 40) if active else (130, 130, 130), anchor="lm")
        d.line((300, 80, 300, 620), fill=(210, 210, 210), width=2)
        x0 = 340
        title, lines = self._live_content()
        d.text((x0, 100), title, font=font(34, bold=True), fill=(50, 50, 50))
        for i, ln in enumerate(lines):
            d.text((x0, 170 + i * 40), ln, font=font(22), fill=(70, 70, 70))
        if self.live_step == 5:
            p = min(1.0, (time.time() - self.live_started) / 12)
            d.rounded_rectangle((x0, 400, 1200, 430), 14, fill=(215, 215, 215))
            d.rounded_rectangle((x0, 400, x0 + int(860 * p), 430), 14, fill=(233, 84, 32))
            d.text((x0, 445), f"{int(p * 100)}%  正在复制文件 / unattended-upgrades …", font=font(20), fill=(90, 90, 90))
        label = {4: "Install", 5: None, 6: "Restart now", 7: "Enter"}.get(self.live_step, "Next")
        if label:
            d.rounded_rectangle((1020, 636, 1220, 684), 10, fill=(233, 84, 32))
            d.text((1120, 660), label, font=font(22, bold=True), fill="white", anchor="mm")
        if self.live_terminal:
            self._draw_terminal(d, 360, 220, 1180, 600, "Terminal")
        return img

    def _live_content(self) -> tuple[str, list[str]]:
        s = self.live_step
        if s == 0:
            return "Welcome", ["Language: English (US)", "选择 Install Ubuntu 并点击 Next。"]
        if s == 1:
            return "Keyboard layout", ["English (US) - English (US)"]
        if s == 2:
            return "Disk setup", ["(●) Erase disk and install Ubuntu", "    Disk: HITACHI HTS545025B9A300  232.9 GiB", "    无磁盘加密"]
        if s == 3:
            dots = "●" * min(self.typed_secret_len, 20) or "(未输入)"
            return "Create your account", ["Name: wuxiu", "Computer name: fixmaster-j4125", f"Password: {dots}"]
        if s == 4:
            return "Ready to install", ["Installation disk: HITACHI HTS545025B9A300 (sda)", "  sda1 EFI 512MB  /  sda2 ext4 root",
                                        "USB 安装介质: Unchanged", "Timezone: Asia/Shanghai"]
        if s == 5:
            return "Installing", ["请保持 USB 安装介质稳定……"]
        if s == 6:
            return "Installation complete", ["Installation complete", "点击 Restart now 重启进入新系统。"]
        return "Please remove the installation medium", ["Please remove the installation medium, then press ENTER.",
                                                         "（先把 Pi 切回 runtime/safe，再点 Enter）"]

    def _draw_terminal(self, d: ImageDraw.ImageDraw, x0: int, y0: int, x1: int, y1: int, title: str) -> None:
        d.rounded_rectangle((x0, y0, x1, y1), 10, fill=(30, 20, 36), outline=(120, 120, 120))
        d.rectangle((x0, y0, x1, y0 + 30), fill=(70, 50, 70))
        d.text((x0 + 12, y0 + 15), title, font=font(16), fill="white", anchor="lm")
        y = y0 + 40
        for ln in self.term_lines[-12:]:
            d.text((x0 + 14, y), ln[:90], font=font(18, mono=True), fill=(220, 220, 220))
            y += 24
        d.text((x0 + 14, y), f"wuxiu@fixmaster-j4125:~$ {self.term_input}█", font=font(18, mono=True), fill=(120, 255, 140))

    def _r_desktop(self) -> Image.Image:
        if not self.logged_in:
            img = Image.new("RGB", (W, H), (60, 20, 60))
            d = ImageDraw.Draw(img)
            d.ellipse((580, 200, 700, 320), fill=(233, 84, 32))
            d.text((640, 360), "wuxiu", font=font(32, bold=True), fill="white", anchor="mm")
            d.rounded_rectangle((520, 400, 760, 446), 8, fill=(250, 250, 250))
            d.text((540, 423), "●" * min(self.typed_secret_len, 20) or "Password", font=font(22),
                   fill=(40, 40, 40) if self.typed_secret_len else (150, 150, 150), anchor="lm")
            d.text((640, 480), self.bios_msg or "输入密码后按 Enter 登录", font=font(18), fill=(230, 230, 230), anchor="mm")
            d.text((640, 40), "Ubuntu 26.04.1 LTS", font=font(24), fill="white", anchor="mm")
            return img
        img = Image.new("RGB", (W, H), (44, 0, 30))
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, W, 34), fill=(20, 20, 20))
        d.text((W // 2, 17), "Fri 27 Nov 21:06", font=font(16), fill="white", anchor="mm")
        d.rectangle((0, 34, 70, H), fill=(30, 30, 30))
        for i in range(5):
            d.rounded_rectangle((12, 60 + i * 70, 58, 106 + i * 70), 10, fill=(233, 84, 32) if i == 0 else (90, 90, 90))
        self._draw_terminal(d, 110, 70, 900, 560, "wuxiu@fixmaster-j4125: ~")
        d.rounded_rectangle((930, 70, 1240, 300), 12, fill=(60, 30, 60), outline=(120, 80, 120))
        d.text((950, 86), "系统健康", font=font(20, bold=True), fill="white")
        for i, t in enumerate(["CPU  J4125  12%", "内存  1.2 / 7.6 GiB", "磁盘  / 4% 已用", "网络  192.168.1.88", "Ubuntu 26.04.1 LTS"]):
            d.text((950, 126 + i * 32), t, font=font(18), fill=(220, 220, 220))
        return img

    def _r_game(self) -> Image.Image:
        img = Image.new("RGB", (W, H), (8, 12, 30))
        d = ImageDraw.Draw(img)
        for gx in range(0, W, 64):
            d.line((gx, 100, gx, H), fill=(18, 26, 56))
        for gy in range(100, H, 64):
            d.line((0, gy, W, gy), fill=(18, 26, 56))
        left = max(0, 60 - (time.time() - self.game_start))
        d.rectangle((0, 0, W, 92), fill=(14, 20, 48))
        d.text((30, 46), f"SCORE {self.score}", font=font(34, bold=True), fill=(250, 220, 80), anchor="lm")
        d.text((400, 46), f"COMBO x{self.combo}  (best {self.best_combo})", font=font(26, bold=True), fill=(80, 230, 200), anchor="lm")
        d.text((W - 30, 46), f"TIME {left:04.1f}s", font=font(30, bold=True), fill=(255, 110, 110), anchor="rm")
        tr = list(self.trail)
        for i, (tx, ty) in enumerate(tr):
            a = 40 + i * 8
            d.ellipse((tx - 8, ty - 8, tx + 8, ty + 8), fill=(a // 2, a, 255))
        now = time.time()
        for t in self.targets:
            life = max(0.0, 1 - (now - t["born"]) / 6)
            r = t["r"]
            d.ellipse((t["x"] - r, t["y"] - r, t["x"] + r, t["y"] + r), fill=(255, 200, 40), outline=(255, 255, 255), width=3)
            d.ellipse((t["x"] - r * 0.5, t["y"] - r * 0.5, t["x"] + r * 0.5, t["y"] + r * 0.5), fill=(255, 120, 30))
            d.arc((t["x"] - r - 8, t["y"] - r - 8, t["x"] + r + 8, t["y"] + r + 8), -90, -90 + 360 * life, fill=(120, 255, 160), width=4)
        px, py = self.player
        d.polygon([(px, py - 26), (px - 22, py + 20), (px, py + 10), (px + 22, py + 20)], fill=(90, 200, 255), outline="white")
        d.text((W // 2, H - 22), "WASD/方向键移动，空格范围收集，鼠标点击金球得分", font=font(18), fill=(130, 150, 200), anchor="mm")
        if self.game_over:
            d.rectangle((340, 240, 940, 480), fill=(0, 0, 0), outline=(250, 220, 80), width=4)
            d.text((640, 320), "GAME OVER", font=font(56, bold=True), fill=(250, 220, 80), anchor="mm")
            d.text((640, 390), f"最终得分 {self.score}  ·  最高连击 {self.best_combo}", font=font(28), fill="white", anchor="mm")
            d.text((640, 440), "按 Enter 或点击屏幕重新开始", font=font(22), fill=(150, 220, 255), anchor="mm")
        return img
