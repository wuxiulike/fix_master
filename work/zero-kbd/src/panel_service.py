#!/usr/bin/python3
from __future__ import annotations

import json
import ipaddress
import logging
import os
import signal
import socket
import stat
import subprocess
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

from panel_model import MENU, PanelModel
from sh1106 import HEIGHT, WIDTH, SH1106

KEY1 = 21
KEY2 = 20
KEY3 = 16
UP = 6
DOWN = 19
LEFT = 5
RIGHT = 26
PRESS = 13
PINS = {
    KEY1: "key1",
    KEY2: "key2",
    KEY3: "key3",
    UP: "up",
    DOWN: "down",
    LEFT: "left",
    RIGHT: "right",
    PRESS: "press",
}
LONG_PRESS_MS = 1500
RENDER_INTERVAL_SECONDS = 5.0
STATUS_PATH = Path("/run/zero-kvm/status.json")
PEER_STATUS_PATH = Path("/run/zero-kvm/peer-status.json")
DNSMASQ_LEASES_PATH = Path("/var/lib/misc/dnsmasq.leases")
USB_RX_PATH = Path("/sys/class/net/usb0/statistics/rx_bytes")
USB_TX_PATH = Path("/sys/class/net/usb0/statistics/tx_bytes")
EXECUTOR_SOCKET_PATH = "/run/zero-kvm-executor/executor.sock"
AF_UNIX = getattr(socket, "AF_UNIX", 1)


def parse_cpu_stat(line: str) -> tuple[int, int]:
    fields = line.split()
    if not fields or fields[0] != "cpu" or len(fields) < 5:
        raise ValueError("/proc/stat CPU 行无效")
    values = [int(value) for value in fields[1:9]]
    total = sum(values)
    idle = values[3] + (values[4] if len(values) > 4 else 0)
    return total, idle


def cpu_percent(previous: tuple[int, int] | None, current: tuple[int, int]) -> float | None:
    if previous is None:
        return None
    total_delta = current[0] - previous[0]
    idle_delta = current[1] - previous[1]
    if total_delta <= 0:
        return None
    return round(100.0 * (total_delta - idle_delta) / total_delta, 1)


def parse_meminfo(text: str) -> float:
    values = {}
    for line in text.splitlines():
        name, separator, rest = line.partition(":")
        if separator and rest.split():
            values[name] = int(rest.split()[0])
    total = values.get("MemTotal")
    available = values.get("MemAvailable")
    if not total or available is None:
        raise ValueError("/proc/meminfo 缺少 MemTotal 或 MemAvailable")
    return round(100.0 * (total - available) / total, 1)


def load_external_status(path: Path = STATUS_PATH) -> dict[str, Any]:
    if not path.exists():
        return {"usb_profile": "SAFE"}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("状态文件必须是 JSON 对象")
    return data


def safe_external_status(path: Path = STATUS_PATH) -> dict[str, Any]:
    try:
        return load_external_status(path)
    except (OSError, ValueError, json.JSONDecodeError):
        return {"usb_profile": "--", "status_error": "INVALID"}


def load_peer_status(
    path: Path = PEER_STATUS_PATH,
    *,
    now: Callable[[], int] | None = None,
) -> dict[str, bool]:
    offline = {"pi3": False, "hermes": False, "internet": False}
    try:
        info = path.lstat()
    except FileNotFoundError:
        return offline
    if not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
        raise ValueError("对端状态文件无效")
    value = json.loads(path.read_bytes())
    if not isinstance(value, dict) or set(value) != {
        "pi3",
        "hermes",
        "internet",
        "timestamp",
    }:
        raise ValueError("对端状态字段无效")
    if any(type(value[name]) is not bool for name in ("pi3", "hermes", "internet")):
        raise ValueError("对端状态值无效")
    timestamp = value["timestamp"]
    if not isinstance(timestamp, int) or isinstance(timestamp, bool) or timestamp < 0:
        raise ValueError("对端状态时间无效")
    current = int(time.time()) if now is None else now()
    if abs(current - timestamp) > 15:
        return offline
    return {name: value[name] for name in ("pi3", "hermes", "internet")}


def safe_peer_status(path: Path = PEER_STATUS_PATH) -> dict[str, bool]:
    try:
        return load_peer_status(path)
    except (OSError, ValueError, json.JSONDecodeError):
        return {"pi3": False, "hermes": False, "internet": False}


def parse_dnsmasq_leases(
    text: str,
    *,
    now: Callable[[], int] | None = None,
) -> str | None:
    current = int(time.time()) if now is None else now()
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 3:
            continue
        try:
            expires_at = int(fields[0])
        except ValueError:
            continue
        if expires_at != 0 and expires_at <= current:
            continue
        try:
            address = ipaddress.ip_address(fields[2])
        except ValueError:
            continue
        if address.version == 4 and address in ipaddress.ip_network("10.55.0.0/24"):
            return str(address)
    return None


class StatusErrorReporter:
    def __init__(self, log: Any = logging):
        self.log = log
        self.previous: str | None = None

    def report(self, status: dict[str, Any]) -> None:
        current = status.get("status_error")
        if current == self.previous:
            return
        if isinstance(current, str):
            self.log.warning("external status error: %s", current)
        elif self.previous is not None:
            self.log.info("external status recovered")
        self.previous = current if isinstance(current, str) else None


class ButtonTracker:
    def __init__(self) -> None:
        self._pressed: dict[str, tuple[int, bool]] = {}

    def update(self, name: str, pressed: bool, now_ms: int) -> tuple[str, int] | None:
        state = self._pressed.get(name)
        if pressed:
            if state is None:
                self._pressed[name] = (now_ms, False)
                return None
            started_ms, long_fired = state
            held_ms = now_ms - started_ms
            if name in {"key2", "key3"} and not long_fired and held_ms >= LONG_PRESS_MS:
                self._pressed[name] = (started_ms, True)
                return name, held_ms
            return None
        if state is None:
            return None
        started_ms, long_fired = self._pressed.pop(name)
        if long_fired:
            return None
        return name, max(0, now_ms - started_ms)


def signal_executor_cancel(timeout_seconds: float = 0.5) -> None:
    request = b'{"operation":"emergency_release"}\n'
    with socket.socket(AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(timeout_seconds)
        connection.connect(EXECUTOR_SOCKET_PATH)
        connection.sendall(request)


def emergency_stop(
    run: Callable[..., Any] = subprocess.run,
    timeout_seconds: float = 3.0,
    signal_cancel: Callable[[], None] = signal_executor_cancel,
) -> None:
    try:
        signal_cancel()
    except OSError as error:
        logging.error("executor cancel signal failed: %s", error)

    commands = (
        ["/usr/local/sbin/kvm-release-all"],
        ["/usr/local/bin/profilectl", "safe"],
    )
    for command in commands:
        try:
            completed = run(command, check=False, timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            logging.error("emergency command timed out after %.1fs: %s", timeout_seconds, command[0])
            continue
        except OSError as error:
            logging.error("emergency command failed: %s", error)
            continue
        if getattr(completed, "returncode", 0) != 0:
            logging.error("emergency command returned non-zero status: %s", command[0])


class ProfileCommandRunner:
    COMMANDS = {
        "safe",
        "boot-windows",
        "boot-ubuntu",
        "runtime",
        "net-driver",
        "net-windows",
        "net-linux",
    }

    def __init__(self, popen: Callable[..., Any] = subprocess.Popen) -> None:
        self.popen = popen
        self.process: Any | None = None

    def poll(self) -> int | None:
        if self.process is None:
            return None
        returncode = self.process.poll()
        if returncode is None:
            return None
        self.process = None
        if returncode == 0:
            logging.info("USB profile command completed")
        else:
            logging.error("USB profile command failed: exit %d", returncode)
        return returncode

    def start(self, action: str) -> bool:
        if action not in self.COMMANDS:
            raise ValueError(f"未知 USB profile 动作: {action}")
        self.poll()
        if self.process is not None:
            return False
        self.process = self.popen(["/usr/local/bin/profilectl", action], close_fds=True)
        return True


class LGPIOAdapter:
    def __init__(self, module: Any):
        self.module = module
        self.handle = module.gpiochip_open(0)

    def setup_output(self, pin: int, initial: int) -> None:
        self.module.gpio_claim_output(self.handle, pin, initial)

    def setup_input(self, pin: int) -> None:
        self.module.gpio_claim_input(self.handle, pin, self.module.SET_PULL_UP)

    def write(self, pin: int, value: int) -> None:
        self.module.gpio_write(self.handle, pin, value)

    def read(self, pin: int) -> int:
        return self.module.gpio_read(self.handle, pin)

    def close(self) -> None:
        self.module.gpiochip_close(self.handle)


class SystemStatusReader:
    def __init__(self) -> None:
        self._previous_cpu: tuple[int, int] | None = None

    def _cpu(self) -> float | None:
        line = Path("/proc/stat").read_text(encoding="ascii").splitlines()[0]
        current = parse_cpu_stat(line)
        usage = cpu_percent(self._previous_cpu, current)
        self._previous_cpu = current
        return usage

    @staticmethod
    def _memory() -> float:
        return parse_meminfo(Path("/proc/meminfo").read_text(encoding="ascii"))

    @staticmethod
    def _disk() -> float:
        stat = os.statvfs("/")
        if stat.f_blocks <= 0:
            raise ValueError("根文件系统容量无效")
        return round(100.0 * (stat.f_blocks - stat.f_bavail) / stat.f_blocks, 1)

    @staticmethod
    def _temperature() -> float:
        raw = Path("/sys/class/thermal/thermal_zone0/temp").read_text(encoding="ascii")
        return round(int(raw.strip()) / 1000.0, 1)

    @staticmethod
    def _wifi_ip() -> str:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b"wlan0\0")
            probe.connect(("8.8.8.8", 80))
            return str(probe.getsockname()[0])

    @staticmethod
    def _usb_counter(path: Path) -> int:
        value = int(path.read_text(encoding="ascii").strip())
        if value < 0:
            raise ValueError("USB 流量计数无效")
        return value

    @staticmethod
    def _usb_target() -> str | None:
        return parse_dnsmasq_leases(DNSMASQ_LEASES_PATH.read_text(encoding="utf-8"))

    @staticmethod
    def _try(reader: Callable[[], Any]) -> Any:
        try:
            return reader()
        except (OSError, ValueError, IndexError):
            return None

    def read(self) -> dict[str, Any]:
        return {
            "ip": self._try(self._wifi_ip),
            "cpu": self._try(self._cpu),
            "temperature": self._try(self._temperature),
            "memory": self._try(self._memory),
            "disk": self._try(self._disk),
            "usb_target": self._try(self._usb_target),
            "usb_rx_bytes": self._try(lambda: self._usb_counter(USB_RX_PATH)),
            "usb_tx_bytes": self._try(lambda: self._usb_counter(USB_TX_PATH)),
        }


@lru_cache(maxsize=4)
def _font(size: int):
    from PIL import ImageFont

    path = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


def _format_percent(value: Any) -> str:
    return "--" if value is None else f"{value:.0f}%"


def _format_bytes(value: Any) -> str:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        return "--"
    for suffix, divisor in (("G", 1024**3), ("M", 1024**2), ("K", 1024)):
        if value >= divisor:
            return f"{value // divisor}{suffix}"
    return f"{value}B"


def status_lines(local: dict[str, Any], external: dict[str, Any]) -> tuple[str, ...]:
    profile = str(external.get("usb_profile", "--"))
    temperature = local.get("temperature")
    target = local.get("usb_target")
    usb_line = f"USB {profile}"
    if isinstance(target, str) and target:
        usb_line = (
            f"{target} R{_format_bytes(local.get('usb_rx_bytes'))} "
            f"T{_format_bytes(local.get('usb_tx_bytes'))}"
        )
    peer = external.get("peer_status")
    if not isinstance(peer, dict):
        peer = {"pi3": False, "hermes": False, "internet": False}
    return (
        f"ZERO KVM {profile}",
        f"IP {local.get('ip') or '--'}",
        f"CPU {_format_percent(local.get('cpu'))} MEM {_format_percent(local.get('memory'))}",
        f"DSK {_format_percent(local.get('disk'))} TMP {'--' if temperature is None else f'{temperature:.0f}C'}",
        usb_line,
        f"P3{'+' if peer.get('pi3') is True else '-'} "
        f"H{'+' if peer.get('hermes') is True else '-'} "
        f"NET{'+' if peer.get('internet') is True else '-'} K3:SAFE",
    )


def _visible_menu(index: int, rows: int = 5) -> tuple[int, tuple[str, ...]]:
    start = max(0, min(index - rows // 2, len(MENU) - rows))
    return start, MENU[start : start + rows]


def render(model: PanelModel, local: dict[str, Any], external: dict[str, Any], now: float):
    from PIL import Image, ImageDraw

    image = Image.new("1", (WIDTH, HEIGHT), 1)
    draw = ImageDraw.Draw(image)
    title_font = _font(10)
    body_font = _font(9)
    if model.page == "menu":
        draw.text((0, 0), "MENU", font=title_font, fill=0)
        start, items = _visible_menu(model.index)
        for row, item in enumerate(items):
            index = start + row
            y = 13 + row * 10
            selected = model.index == index
            if selected:
                draw.rectangle((0, y - 1, WIDTH - 1, y + 8), fill=0)
            draw.text((2, y), item, font=body_font, fill=1 if selected else 0)
        return image
    if model.page == "confirm":
        action = (model.pending_action or "--").upper()
        draw.text((0, 0), "CONFIRM", font=title_font, fill=0)
        draw.text((0, 15), action[:21], font=body_font, fill=0)
        draw.text((0, 34), "HOLD K2 1.5S", font=body_font, fill=0)
        draw.text((0, 53), "K1/K3:CANCEL", font=body_font, fill=0)
        return image

    lines = status_lines(local, external)
    for index, line in enumerate(lines):
        y = (0, 10, 20, 30, 40, 53)[index]
        draw.text((0, y), line, font=title_font if index == 0 else body_font, fill=0)
    return image


class PanelApp:
    def __init__(
        self,
        display: SH1106,
        gpio: LGPIOAdapter,
        profile_runner: ProfileCommandRunner | None = None,
    ):
        self.display = display
        self.gpio = gpio
        self.model = PanelModel()
        self.tracker = ButtonTracker()
        self.reader = SystemStatusReader()
        self.status_errors = StatusErrorReporter()
        self.profile_runner = profile_runner or ProfileCommandRunner()
        self.local: dict[str, Any] = {}
        self.external: dict[str, Any] = {"usb_profile": "SAFE"}
        self.running = True

    def stop(self, _signum: int, _frame: Any) -> None:
        self.running = False

    def _handle(self, name: str, held_ms: int) -> None:
        action = self.model.handle(name, held_ms)
        if action == "emergency_stop":
            emergency_stop()
        elif action and action.startswith("execute:"):
            profile = action.removeprefix("execute:")
            try:
                started = self.profile_runner.start(profile)
            except (OSError, ValueError) as error:
                logging.error("profile action failed to start: %s", error)
            else:
                if not started:
                    logging.warning("profile action ignored while another action is running")
        elif action and action.startswith("select:"):
            logging.info("menu action not implemented: %s", action)

    def run(self) -> None:
        for pin in PINS:
            self.gpio.setup_input(pin)
        self.display.initialize()
        next_status = 0.0
        next_external = 0.0
        next_render = 0.0
        while self.running:
            self.profile_runner.poll()
            now = time.monotonic()
            now_ms = int(now * 1000)
            for pin, name in PINS.items():
                event = self.tracker.update(name, self.gpio.read(pin) == 0, now_ms)
                if event:
                    self._handle(*event)
                    next_render = 0.0
            if now >= next_external:
                external = safe_external_status()
                external["peer_status"] = safe_peer_status()
                if external != self.external:
                    self.external = external
                    next_render = 0.0
                self.status_errors.report(self.external)
                next_external = now + 0.2
            if now >= next_status:
                local = self.reader.read()
                if local != self.local:
                    self.local = local
                    next_render = 0.0
                next_status = now + 1.0
            if now >= next_render:
                self.display.display(render(self.model, self.local, self.external, now))
                next_render = now + RENDER_INTERVAL_SECONDS
            time.sleep(0.05)


def configure_spi(spi: Any) -> None:
    spi.open(0, 0)
    spi.max_speed_hz = 1_000_000
    spi.mode = 3


def close_resources(display: Any, spi: Any, gpio: Any) -> None:
    for name, resource in (("display", display), ("SPI", spi), ("GPIO", gpio)):
        try:
            resource.close()
        except Exception as error:
            logging.error("failed to close %s: %s", name, error)


def main() -> None:
    import lgpio
    import spidev

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    gpio = LGPIOAdapter(lgpio)
    spi = spidev.SpiDev()
    configure_spi(spi)
    display = SH1106(spi, gpio)
    app = PanelApp(display, gpio)
    signal.signal(signal.SIGTERM, app.stop)
    signal.signal(signal.SIGINT, app.stop)
    try:
        app.run()
    finally:
        close_resources(display, spi, gpio)


if __name__ == "__main__":
    main()
