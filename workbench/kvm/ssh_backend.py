"""真实树莓派 Zero KVM 后端：通过 SSH 执行 operations.md 中的命令。"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import re
import shlex
import socket
import struct
import threading
import time
import zlib
from pathlib import Path
from typing import Callable

import paramiko
import httpx
from PIL import Image

from ..config import SKILL_DIR, PiConnectionConfig
from .base import (DIAGNOSTIC_IDS, PROFILES, ActionResult, FrameData, KVMBackend, SystemStatus, normalize_key,
                   pixel_to_hid_abs)

KBDCTL = "/usr/local/bin/kbdctl"
MOUSECTL = "/usr/local/bin/mousectl"
PROFILECTL = "/usr/local/bin/profilectl"
KBD_SOCK = "/run/zero-kbd.sock"
MOUSE_SOCK = "/run/zero-mouse.sock"
GAMEPAD_SOCK = "/run/zero-gamepad.sock"
GADGET = "/sys/kernel/config/usb_gadget/zero_kvm"
EDID_SOURCE = "/usr/local/share/zero-kvm/two-lane.edid"

CAPTURE_CODE = (
    "import sys\nfrom zero_capture import CaptureService\n"
    "metadata, png = CaptureService().still()\nsys.stdout.buffer.write(png)\n"
)
PREVIEW_STREAM_CODE = (
    "import struct, sys\nfrom zero_capture import daemon_frames\n"
    "out = sys.stdout.buffer\n"
    "for meta, data in daemon_frames('preview-stream'):\n"
    "    w = int(meta.get('width', 1280)); h = int(meta.get('height', 720))\n"
    "    out.write(struct.pack('>III', w, h, len(data)))\n"
    "    out.write(data)\n"
    "    out.flush()\n"
)
HID_BRIDGE_CODE = (
    "import json, socket, sys\n"
    "for line in sys.stdin:\n"
    "    line = line.strip()\n"
    "    if not line: continue\n"
    "    try:\n"
    "        m = json.loads(line)\n"
    "        payload = json.dumps(m['req'], ensure_ascii=False, separators=(',', ':')).encode() + b'\\n'\n"
    "        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:\n"
    "            s.settimeout(float(m.get('timeout', 5.0)))\n"
    "            s.connect(m['sock'])\n"
    "            s.sendall(payload)\n"
    "            buf = bytearray()\n"
    "            while b'\\n' not in buf:\n"
    "                ch = s.recv(4096)\n"
    "                if not ch: break\n"
    "                buf.extend(ch)\n"
    "        resp = json.loads(bytes(buf).split(b'\\n', 1)[0].decode())\n"
    "    except Exception as e:\n"
    "        resp = {'ok': False, 'error': str(e)}\n"
    "    sys.stdout.write(json.dumps(resp, ensure_ascii=False) + '\\n')\n"
    "    sys.stdout.flush()\n"
)
SECRET_CODE = (
    "import runpy, sys\nsecret = sys.stdin.read()\n"
    "call = runpy.run_path('/usr/local/bin/kbdctl')['call_service']\n"
    "res = call('/run/zero-kbd.sock', {'command': 'type', 'text': secret})\n"
    "print('OK' if (res or {}).get('ok', True) else 'FAIL')\n"
)
STATUS_SCRIPT = f"""
echo "BOOT_ID=$(cat /proc/sys/kernel/random/boot_id)"
for udc in /sys/class/udc/*; do [ -e "$udc" ] && echo "UDC=${{udc##*/}} $(cat $udc/state)"; done
echo "LINKS=$(ls -1 {GADGET}/configs/c.1 2>/dev/null | grep -E '^(hid|mass_storage)\\.' | tr '\\n' ' ')"
echo "PROFILE_BEGIN"; {PROFILECTL} status 2>&1; echo "PROFILE_END"
lun={GADGET}/functions/mass_storage.usb0/lun.0
echo "LUN_FILE=$(cat $lun/file 2>/dev/null)"
echo "LUN_RO=$(cat $lun/ro 2>/dev/null)"
echo "TIMINGS_BEGIN"; /usr/bin/v4l2-ctl -d /dev/v4l-subdev0 --query-dv-timings 2>&1; echo "TIMINGS_END"
"""
DIAGNOSTICS = {
    "pi_health": "cat /proc/sys/kernel/random/boot_id; uptime; vcgencmd measure_temp 2>/dev/null; vcgencmd get_throttled 2>/dev/null; df -h / | tail -n 1",
    "usb_gadget": f"for u in /sys/class/udc/*; do echo ${{u##*/}} $(cat $u/state); done; ls -l {GADGET}/configs/c.1",
    "hdmi_timings": "/usr/bin/v4l2-ctl -d /dev/v4l-subdev0 --query-dv-timings 2>&1",
    "iso_list": "ls -lh /srv/zero-kvm/images/ 2>&1",
    "pi_dmesg_usb": "dmesg | grep -Ei 'dwc2|gadget|usb' | tail -n 30",
}
AMI_ENABLE = f"""set -e
G={GADGET}; C=$G/configs/c.1
UDC=$(cat $G/UDC); [ -n "$UDC" ] || UDC=$(ls /sys/class/udc | head -n1)
ls -1 $C | grep -E '^(hid|mass_storage)\\.' > /run/fixmaster-ami-links.txt
systemctl stop zero-mouse || true
echo "" > $G/UDC
rm -f $C/hid.usb1 $C/hid.usb2
echo "$UDC" > $G/UDC
sleep 1
echo "UDC=$(cat $G/UDC)"; ls -1 $C | grep -E '^(hid|mass_storage)\\.'
"""
AMI_DISABLE = f"""set -e
G={GADGET}; C=$G/configs/c.1
UDC=$(cat $G/UDC); [ -n "$UDC" ] || UDC=$(ls /sys/class/udc | head -n1)
echo "" > $G/UDC
for f in hid.usb1 hid.usb2; do [ -e $C/$f ] || ln -s $G/functions/$f $C/$f; done
echo "$UDC" > $G/UDC
systemctl start zero-mouse || true
sleep 1
echo "UDC=$(cat $G/UDC)"; ls -1 $C | grep -E '^(hid|mass_storage)\\.'
"""


def fingerprint_sha256(key_blob: bytes) -> str:
    return "SHA256:" + base64.b64encode(hashlib.sha256(key_blob).digest()).decode().rstrip("=")


class SSHKVMBackend(KVMBackend):
    name = "ssh"

    def __init__(self, cfg: PiConnectionConfig):
        self.cfg = cfg
        self._client: paramiko.SSHClient | None = None
        self._hid_client: paramiko.SSHClient | None = None
        self._conn_lock = threading.Lock()
        self._cmd_lock = threading.Lock()
        self._hid_lock = threading.Lock()
        self._hid_io: tuple | None = None
        self._stream_chan = None
        self._abs_broken = False
        self._rel_cursor: tuple[int, int] | None = None
        self.initial_boot_id = ""
        self.boot_id_changed = False
        self.edid_720p = False
        self.ami_minimal = False

    # ---------------- 连接 ----------------
    def _connect_sync(self) -> paramiko.SSHClient:
        c = self.cfg
        client = paramiko.SSHClient()
        expected = c.expected_host_fingerprint.strip()
        if c.verify_host_key and not expected:
            client.load_system_host_keys()
            client.set_missing_host_key_policy(paramiko.RejectPolicy())
        else:
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        kwargs: dict = dict(hostname=c.host, port=c.port, username=c.username, timeout=10, banner_timeout=15,
                            auth_timeout=15, look_for_keys=False, allow_agent=False)
        if c.auth_type == "key":
            kwargs["key_filename"] = str(Path(c.key_path).expanduser())
        else:
            kwargs["password"] = c.password
        client.connect(**kwargs)
        if c.verify_host_key and expected:
            key = client.get_transport().get_remote_server_key()
            actual = fingerprint_sha256(key.asbytes())
            if actual != expected:
                client.close()
                raise ConnectionError(f"SSH 主机指纹不匹配：期望 {expected}，实际 {actual}。请确认设备或更新配置。")
        tr = client.get_transport()
        tr.set_keepalive(20)
        try:
            tr.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        return client

    def _reset_client(self, expected: paramiko.SSHClient | None = None) -> None:
        with self._conn_lock:
            if expected is not None and self._client is not expected:
                return
            self._close_stream()
            if self._client is not None:
                try:
                    self._client.close()
                except Exception:  # noqa: BLE001
                    pass
                self._client = None

    def _close_hid_bridge(self) -> None:
        io_pair, self._hid_io = self._hid_io, None
        if io_pair:
            for s in io_pair:
                try:
                    s.close()
                except Exception:  # noqa: BLE001
                    pass

    def _reset_hid_client(self) -> None:
        self._close_hid_bridge()
        hc, self._hid_client = self._hid_client, None
        if hc is not None:
            try:
                hc.close()
            except Exception:  # noqa: BLE001
                pass

    def _ensure_hid_client(self) -> paramiko.SSHClient:
        t = self._hid_client.get_transport() if self._hid_client else None
        if self._hid_client is None or t is None or not t.is_active():
            self._reset_hid_client()
            self._hid_client = self._connect_sync()
        return self._hid_client

    def _ensure_client(self) -> paramiko.SSHClient:
        with self._conn_lock:
            t = self._client.get_transport() if self._client else None
            if self._client is None or t is None or not t.is_active():
                if self._client is not None:
                    try:
                        self._client.close()
                    except Exception:  # noqa: BLE001
                        pass
                self._client = self._connect_sync()
            return self._client

    def _run_sync(self, cmd: str, stdin_data: bytes | None, timeout: float) -> tuple[int, bytes, str]:
        with self._cmd_lock:
            last_exc: Exception | None = None
            for attempt in range(2):
                client = self._ensure_client()
                stdin = stdout = stderr = None
                try:
                    stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout, get_pty=False)
                    if stdin_data is not None:
                        stdin.write(stdin_data)
                        stdin.flush()
                    stdin.channel.shutdown_write()
                    out = stdout.read()
                    err = stderr.read().decode("utf-8", "replace")
                    rc = stdout.channel.recv_exit_status()
                    return rc, out, err
                except (paramiko.SSHException, EOFError, OSError) as e:
                    last_exc = e
                    self._reset_client(expected=client)
                    if attempt == 0:
                        continue
                    raise
                finally:
                    for s in (stdin, stdout, stderr):
                        if s is not None:
                            try:
                                s.close()
                            except Exception:  # noqa: BLE001
                                pass
                    if stdout is not None:
                        try:
                            stdout.channel.close()
                        except Exception:  # noqa: BLE001
                            pass
            raise last_exc or RuntimeError("SSH 执行失败")

    async def _run(self, cmd: str, stdin_data: bytes | str | None = None, timeout: float = 30) -> tuple[int, bytes, str]:
        if isinstance(stdin_data, str):
            stdin_data = stdin_data.encode("utf-8")
        return await asyncio.to_thread(self._run_sync, cmd, stdin_data, timeout)

    def _sudo_cmd(self, cmd: str) -> tuple[str, bytes | None]:
        """返回 (命令, sudo 密码行)。-k 确保 sudo 总是读取 stdin 第一行作为密码（不受时间戳缓存影响）。"""
        if not self.cfg.use_sudo:
            return cmd, None
        if self.cfg.password:
            return f"sudo -k -S -p '' {cmd}", (self.cfg.password + "\n").encode("utf-8")
        return f"sudo -n {cmd}", None

    async def _run_priv(self, cmd: str, stdin_data: bytes | str | None = None, timeout: float = 30) -> tuple[int, bytes, str]:
        scmd, pre = self._sudo_cmd(cmd)
        if isinstance(stdin_data, str):
            stdin_data = stdin_data.encode("utf-8")
        data = (pre or b"") + (stdin_data or b"") if (pre or stdin_data) else None
        return await self._run(scmd, data, timeout=timeout)

    async def _ctl(self, cmd: str, ok_msg: str, timeout: float = 30) -> ActionResult:
        try:
            code, out, err = await self._run_priv(cmd, timeout=timeout)
        except Exception as e:  # noqa: BLE001
            return ActionResult(ok=False, message=f"SSH 执行失败: {e}")
        if code != 0:
            return ActionResult(ok=False, message=(err or out.decode("utf-8", "replace")).strip()[:400] or f"退出码 {code}")
        return ActionResult(message=ok_msg, details={"stdout": out.decode("utf-8", "replace")[:2000]})

    async def connect(self) -> ActionResult:
        try:
            await asyncio.to_thread(self._ensure_client)
            st = await self.get_status()
            return ActionResult(ok=True, message=f"已连接 {self.cfg.host}", details={"boot_id": st.boot_id})
        except Exception as e:  # noqa: BLE001
            return ActionResult(ok=False, message=f"连接失败: {e}")

    def _use_bridge(self) -> bool:
        """若 _run 未被单元测试替换，则走常驻 SSH HID 桥（~15ms，无需每键 sudo）。"""
        return getattr(self._run, "__func__", None) is SSHKVMBackend._run

    def _close_stream(self) -> None:
        ch, self._stream_chan = self._stream_chan, None
        if ch is not None:
            try:
                ch.close()
            except Exception:  # noqa: BLE001
                pass

    @staticmethod
    def _fmt_hid_error(sock: str, err: str) -> str:
        if "鼠标 HID 写入重试耗尽" in err or "Errno 11" in err:
            return "鼠标 HID 写入失败（目标机未响应绝对鼠标接口；可尝试重新点一次「运行态」触发重枚举，或改用「🕹️ 相对鼠标」/ 键盘）"
        if "No such file" in err and sock == MOUSE_SOCK:
            return "鼠标服务未启动（当前可能处于 safe 安全态，请先切换到「运行态 runtime」）"
        if "No such file" in err and sock == GAMEPAD_SOCK:
            return "虚拟手柄服务未启动（请先切换到「运行态 runtime」）"
        return err[:300]

    def _hid_call_sync(self, sock: str, req: dict, timeout: float) -> dict:
        with self._hid_lock:
            last_err = ""
            for attempt in range(2):
                try:
                    if self._hid_io is None:
                        hc = self._ensure_hid_client()
                        cmd = f"python3 -u -c {shlex.quote(HID_BRIDGE_CODE)}"
                        self._hid_io = hc.exec_command(cmd, get_pty=False)
                    stdin, stdout, _ = self._hid_io
                    stdout.channel.settimeout(timeout + 5.0)
                    line = json.dumps({"sock": sock, "req": req, "timeout": timeout},
                                      ensure_ascii=False, separators=(",", ":")) + "\n"
                    stdin.write(line)
                    stdin.flush()
                    raw = stdout.readline()
                    if not raw:
                        self._reset_hid_client()
                        last_err = "HID 桥通道已关闭"
                        continue
                    return json.loads(raw)
                except (paramiko.SSHException, EOFError, OSError) as e:
                    last_err = str(e)
                    self._reset_hid_client()
                except Exception as e:  # noqa: BLE001
                    last_err = str(e)
                    self._close_hid_bridge()
            return {"ok": False, "error": last_err or "HID 桥调用失败"}

    async def _hid_call(self, sock: str, req: dict, ok_msg: str, timeout: float = 5.0) -> ActionResult:
        resp = await asyncio.to_thread(self._hid_call_sync, sock, req, timeout)
        if resp.get("ok"):
            return ActionResult(ok=True, message=ok_msg, details={"result": resp.get("result")})
        err = str(resp.get("error") or "未知错误")
        details: dict = {"raw_error": err}
        if sock == MOUSE_SOCK and ("鼠标 HID 写入重试耗尽" in err or "Errno 11" in err) and req.get("mode") == "absolute":
            details["code"] = "abs_mouse_unsupported"
        return ActionResult(ok=False, message=self._fmt_hid_error(sock, err), details=details)

    async def disconnect(self) -> None:
        def _close():
            self._close_stream()
            with self._hid_lock:
                self._reset_hid_client()
            with self._conn_lock:
                if self._client:
                    self._client.close()
                    self._client = None
        await asyncio.to_thread(_close)

    def _ustreamer_base(self) -> str:
        """若配置了外部 MJPEG（如 uStreamer http://host:8080/stream），返回其根地址。"""
        if self.cfg.video_source != "external_mjpeg":
            return ""
        url = (self.cfg.external_stream_url or "").strip().rstrip("/")
        if not url:
            return ""
        for suffix in ("/stream", "/snapshot", "/state"):
            if url.endswith(suffix):
                return url[: -len(suffix)]
        return url

    async def _ustreamer_state(self) -> dict | None:
        base = self._ustreamer_base()
        if not base:
            return None
        try:
            async with httpx.AsyncClient(timeout=3.0, trust_env=False) as cli:
                r = await cli.get(f"{base}/state")
                if r.status_code == 200:
                    data = r.json()
                    if data.get("ok") and isinstance(data.get("result"), dict):
                        return data["result"]
        except Exception:  # noqa: BLE001
            pass
        return None

    # ---------------- 状态 ----------------
    async def get_status(self) -> SystemStatus:
        try:
            code, out, err = await self._run_priv(f"bash -c {shlex.quote(STATUS_SCRIPT)}", timeout=20)
        except Exception as e:  # noqa: BLE001
            return SystemStatus(connected=False, mode="ssh", host=self.cfg.host, error=str(e))
        st = self.parse_status(out.decode("utf-8", "replace"), err)
        ust = await self._ustreamer_state()
        if ust:
            src = ust.get("source") or {}
            res = src.get("resolution") or {}
            online = bool(src.get("online"))
            w, h = int(res.get("width") or 0), int(res.get("height") or 0)
            st.hdmi_signal = online and w > 0 and h > 0
            st.hdmi_resolution = f"{w}x{h}" if st.hdmi_signal else ""
            st.hdmi_fps = float(src.get("captured_fps") or 0.0)
        return st

    def parse_status(self, text: str, err: str = "") -> SystemStatus:
        def grab(name: str) -> str:
            m = re.search(rf"^{name}=(.*)$", text, re.M)
            return m.group(1).strip() if m else ""

        def block(name: str) -> str:
            m = re.search(rf"{name}_BEGIN\n(.*?)\n?{name}_END", text, re.S)
            return m.group(1) if m else ""

        boot_id = grab("BOOT_ID")
        if boot_id and not self.initial_boot_id:
            self.initial_boot_id = boot_id
        if boot_id and self.initial_boot_id and boot_id != self.initial_boot_id:
            self.boot_id_changed = True
        udc = grab("UDC")
        prof_raw = block("PROFILE")
        timings = block("TIMINGS")
        pm = gm = None
        profile_name, generation = "", None
        try:
            pj = json.loads(prof_raw)
            profile_name = str(pj.get("profile", ""))
            generation = int(pj["generation"]) if pj.get("generation") is not None else None
        except (ValueError, TypeError, AttributeError):
            pm = re.search(r"profile\W+([\w-]+)", prof_raw, re.I)
            gm = re.search(r"generation\W+(\d+)", prof_raw, re.I)
            profile_name = pm.group(1) if pm else ""
            generation = int(gm.group(1)) if gm else None
        w = re.search(r"Active width:\s*(\d+)", timings)
        h = re.search(r"Active height:\s*(\d+)", timings)
        w_val = int(w.group(1)) if w else 0
        h_val = int(h.group(1)) if h else 0
        signal = w_val > 0 and h_val > 0
        fps = re.search(r"\(([\d.]+)\s*fps\)", timings)
        links = grab("LINKS").split()
        ro = grab("LUN_RO")
        return SystemStatus(
            connected=True, mode="ssh", host=self.cfg.host, boot_id=boot_id, boot_id_changed=self.boot_id_changed,
            udc_state=udc.split()[-1] if udc else "", usb_links=links, hdmi_signal=signal,
            hdmi_resolution=f"{w_val}x{h_val}" if signal else "",
            hdmi_fps=float(fps.group(1)) if fps else 0.0, profile=profile_name,
            generation=generation, iso_file=grab("LUN_FILE"),
            iso_ro=(ro == "1") if ro else None, edid_720p_active=self.edid_720p,
            ami_minimal_usb=bool(links) and "hid.usb1" not in links and "hid.usb0" in links,
            error=err.strip()[:200], raw={"profile_raw": prof_raw.strip()[:500]})

    # ---------------- 画面 ----------------
    async def capture_frame(self) -> FrameData:
        base = self._ustreamer_base()
        if base:
            ust = await self._ustreamer_state()
            if ust and not (ust.get("source") or {}).get("online"):
                raise RuntimeError("HDMI 无信号（目标机可能关机、休眠或未输出画面）")
            async with httpx.AsyncClient(timeout=8.0, trust_env=False) as cli:
                r = await cli.get(f"{base}/snapshot")
                r.raise_for_status()
                jpeg = r.content
            if not jpeg.startswith(b"\xff\xd8"):
                raise RuntimeError("uStreamer 未返回有效 JPEG 帧")

            def dims() -> tuple[int, int]:
                im = Image.open(io.BytesIO(jpeg))
                return im.width, im.height

            w, h = await asyncio.to_thread(dims)
            return FrameData(jpeg_bytes=jpeg, width=w, height=h, timestamp=time.time(), source="ustreamer")

        cmd = f"env PYTHONPATH=/usr/local/lib/zero-kbd python3 -c {shlex.quote(CAPTURE_CODE)}"
        code, out, err = await self._run_priv(cmd, timeout=25)
        if code != 0 or not out.startswith(b"\x89PNG"):
            if "capture unavailable" in err or "Link has been severed" in err or "no_signal" in err:
                raise RuntimeError("HDMI 无信号（目标机可能关机、休眠或未输出画面）")
            raise RuntimeError(f"采集失败(code={code}): {err.strip()[-300:] or '非 PNG 输出'}")

        def conv() -> tuple[bytes, int, int]:
            im = Image.open(io.BytesIO(out)).convert("RGB")
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=self.cfg.jpeg_quality)
            return buf.getvalue(), im.width, im.height

        jpeg, w, h = await asyncio.to_thread(conv)
        return FrameData(jpeg_bytes=jpeg, width=w, height=h, timestamp=time.time(), source="ssh", png_bytes=out)

    async def stream_frames(self, on_frame: Callable[[FrameData], None], stop_event: asyncio.Event) -> None:
        """长连接读取 Pi zero-kvm-capture 的 preview-stream（原生 ~5fps JPEG，低延迟）。"""
        loop = asyncio.get_running_loop()

        def read_exact(stream, n: int) -> bytes:
            buf = bytearray()
            while len(buf) < n:
                if stop_event.is_set():
                    return b""
                try:
                    chunk = stream.read(n - len(buf))
                except TimeoutError:
                    continue
                except OSError:
                    return b""
                if not chunk:
                    return b""
                buf.extend(chunk)
            return bytes(buf)

        def worker() -> str:
            cmd = f"env PYTHONPATH=/usr/local/lib/zero-kbd python3 -u -c {shlex.quote(PREVIEW_STREAM_CODE)}"
            scmd, pre = self._sudo_cmd(cmd)
            client = self._ensure_client()
            stdin, stdout, stderr = client.exec_command(scmd, get_pty=False)
            ch = stdout.channel
            self._stream_chan = ch
            try:
                if pre:
                    stdin.write(pre)
                    stdin.flush()
                stdin.channel.shutdown_write()
                ch.settimeout(3.0)
                while not stop_event.is_set():
                    hdr = read_exact(stdout, 12)
                    if len(hdr) < 12:
                        break
                    w, h, n = struct.unpack(">III", hdr)
                    if not (0 < w <= 4096 and 0 < h <= 4096 and 100 <= n <= 4_000_000):
                        return f"流帧头异常({w}x{h}, {n}B)"
                    data = read_exact(stdout, n)
                    if len(data) < n:
                        break
                    if not data.startswith(b"\xff\xd8"):
                        continue
                    fr = FrameData(jpeg_bytes=data, width=w, height=h, timestamp=time.time(), source="ssh-stream")
                    loop.call_soon_threadsafe(on_frame, fr)
                err = ""
                try:
                    ch.settimeout(0.5)
                    err = stderr.read().decode("utf-8", "replace").strip()
                except Exception:  # noqa: BLE001
                    pass
                return err
            finally:
                self._close_stream()

        async def watch_stop():
            await stop_event.wait()
            self._close_stream()

        watcher = asyncio.create_task(watch_stop())
        try:
            err = await asyncio.to_thread(worker)
            if not stop_event.is_set() and err:
                if "no_signal" in err or "capture unavailable" in err or "Link has been severed" in err:
                    raise RuntimeError("HDMI 无信号（目标机可能关机、休眠或未输出画面）")
                raise RuntimeError(err[-300:])
        finally:
            watcher.cancel()
            try:
                await watcher
            except asyncio.CancelledError:
                pass

    # ---------------- 输入 ----------------
    async def key_press(self, key: str) -> ActionResult:
        k = normalize_key(key)
        if self._use_bridge():
            return await self._hid_call(KBD_SOCK, {"command": "press", "keys": [k]}, f"已按下 {k}")
        return await self._ctl(f"{KBDCTL} press {k}", f"已按下 {k}")

    async def key_combo(self, keys: list[str]) -> ActionResult:
        ks = [normalize_key(k) for k in keys]
        if self._use_bridge():
            return await self._hid_call(KBD_SOCK, {"command": "combo", "keys": ks}, f"已按下组合键 {'+'.join(ks)}")
        return await self._ctl(f"{KBDCTL} combo {' '.join(ks)}", f"已按下组合键 {'+'.join(ks)}")

    async def type_text(self, text: str) -> ActionResult:
        for i in range(0, len(text), 80):
            chunk = text[i:i + 80]
            if self._use_bridge():
                r = await self._hid_call(KBD_SOCK, {"command": "type", "text": chunk}, "", timeout=60.0)
            else:
                r = await self._ctl(f"{KBDCTL} type {shlex.quote(chunk)}", "", timeout=60)
            if not r.ok:
                return r
        return ActionResult(message=f"已输入 {len(text)} 个字符")

    async def secret_type(self, secret: str) -> ActionResult:
        if self._use_bridge():
            r = await self._hid_call(KBD_SOCK, {"command": "type", "text": secret},
                                     f"已通过安全通道输入 {len(secret)} 个字符", timeout=60.0)
            return r if r.ok else ActionResult(ok=False, message="安全输入失败（键盘服务未返回 ok）")
        try:
            code, out, err = await self._run_secret(secret)
        except Exception as e:  # noqa: BLE001
            return ActionResult(ok=False, message=f"安全输入失败: {type(e).__name__}")
        if code == 0 and b"OK" in out:
            return ActionResult(message=f"已通过安全通道输入 {len(secret)} 个字符")
        return ActionResult(ok=False, message="安全输入失败（键盘服务未返回 ok）")

    async def _run_secret(self, secret: str) -> tuple[int, bytes, str]:
        # 程序经 -c 传入，机密通过 stdin 传递，绝不出现在 argv。
        # /run/zero-kbd.sock 对登录用户可读写时无需 sudo；否则回退到 sudo。
        cmd = f"python3 -c {shlex.quote(SECRET_CODE)}"
        if self.cfg.use_sudo and not self.cfg.password:
            return await self._run(f"sudo -n {cmd}", secret, timeout=60)
        res = await self._run(cmd, secret, timeout=60)
        if res[0] != 0 and self.cfg.use_sudo and self.cfg.password:
            res = await self._run(f"sudo -k -S -p '' {cmd}", self.cfg.password + "\n" + secret, timeout=60)
        return res

    async def _move_via_relative(self, x: int, y: int, width: int, height: int) -> ActionResult:
        """当目标机不响应绝对鼠标 /dev/hidg2 时，通过相对鼠标 /dev/hidg1 归零并步进定位（供 AI/宏使用）。"""
        if self._rel_cursor is None:
            for _ in range(14):
                r = await self.mouse_move_relative(-127, -127)
                if not r.ok:
                    return r
            self._rel_cursor = (0, 0)
        cx, cy = self._rel_cursor
        dx, dy = int(x) - cx, int(y) - cy
        step = 60
        while dx or dy:
            sx = max(-step, min(step, dx))
            sy = max(-step, min(step, dy))
            r = await self.mouse_move_relative(sx, sy)
            if not r.ok:
                return r
            dx -= sx
            dy -= sy
        self._rel_cursor = (max(0, min(width - 1, int(x))), max(0, min(height - 1, int(y))))
        return ActionResult(message=f"相对定位到 ({x}, {y})", details={"via": "relative_fallback"})

    async def mouse_move(self, x: int, y: int, width: int, height: int, allow_rel_fallback: bool = False) -> ActionResult:
        if self._abs_broken and allow_rel_fallback:
            return await self._move_via_relative(x, y, width, height)
        ax, ay = pixel_to_hid_abs(x, y, width, height)
        if self._use_bridge():
            r = await self._hid_call(MOUSE_SOCK, {"command": "move", "mode": "absolute", "x": ax, "y": ay},
                                     f"鼠标移动到 ({x}, {y})")
            if not r.ok and r.details.get("code") == "abs_mouse_unsupported":
                self._abs_broken = True
                if allow_rel_fallback:
                    return await self._move_via_relative(x, y, width, height)
            return r
        return await self._ctl(f"{MOUSECTL} move absolute {ax} {ay}", f"鼠标移动到 ({x}, {y})")

    async def mouse_move_relative(self, dx: int, dy: int) -> ActionResult:
        rx, ry = int(dx), int(dy)
        # 超过单包 [-127, 127] 时自动拆包，保证高速甩鼠不丢位移
        while True:
            sx = max(-127, min(127, rx))
            sy = max(-127, min(127, ry))
            if self._use_bridge():
                r = await self._hid_call(MOUSE_SOCK, {"command": "move", "mode": "relative", "x": sx, "y": sy},
                                         f"鼠标相对移动 ({dx}, {dy})")
            else:
                r = await self._ctl(f"{MOUSECTL} move relative {sx} {sy}", f"鼠标相对移动 ({dx}, {dy})")
            if not r.ok:
                return r
            rx -= sx
            ry -= sy
            if rx == 0 and ry == 0:
                return r

    async def mouse_click(self, button: str, x: int | None, y: int | None, width: int, height: int,
                          double: bool = False, allow_rel_fallback: bool = False) -> ActionResult:
        if button not in ("left", "right", "middle"):
            return ActionResult(ok=False, message="按钮必须是 left/right/middle")
        if x is not None and y is not None:
            r = await self.mouse_move(x, y, width, height, allow_rel_fallback=allow_rel_fallback)
            if not r.ok:
                return r
        if self._use_bridge():
            r = await self._hid_call(MOUSE_SOCK, {"command": "click", "button": button}, f"点击 {button}")
            if r.ok and double:
                await asyncio.sleep(0.06)
                r = await self._hid_call(MOUSE_SOCK, {"command": "click", "button": button}, f"双击 {button}")
            return r
        r = await self._ctl(f"{MOUSECTL} click {button}", f"点击 {button}")
        if r.ok and double:
            await asyncio.sleep(0.08)
            r = await self._ctl(f"{MOUSECTL} click {button}", f"双击 {button}")
        return r

    async def mouse_scroll(self, amount: int) -> ActionResult:
        a = max(-127, min(127, int(amount)))
        if self._use_bridge():
            return await self._hid_call(MOUSE_SOCK, {"command": "scroll", "amount": a}, f"滚轮 {a}")
        return await self._ctl(f"{MOUSECTL} scroll {a}", f"滚轮 {a}")

    async def gamepad_state(self, buttons: int, lx: int, ly: int, rx: int, ry: int) -> ActionResult:
        clamp = lambda v: max(-32767, min(32767, int(v)))
        req = {"command": "state", "buttons": int(buttons) & 0x1FFFF,
               "lx": clamp(lx), "ly": clamp(ly), "rx": clamp(rx), "ry": clamp(ry)}
        if self._use_bridge():
            return await self._hid_call(GAMEPAD_SOCK, req, "手柄已更新", timeout=2.0)
        return ActionResult(ok=True, message="手柄已更新(模拟)")

    async def gamepad_release(self) -> ActionResult:
        if self._use_bridge():
            return await self._hid_call(GAMEPAD_SOCK, {"command": "release_all"}, "手柄已归中释放", timeout=2.0)
        return ActionResult(ok=True, message="手柄已归中释放(模拟)")

    # ---------------- 硬件控制 ----------------
    async def boot_entry(self, key="DELETE", trigger="none", duration_ms=18000, interval_ms=250, delay_ms=0) -> ActionResult:
        k = normalize_key(key)
        if trigger not in ("none", "confirm_usb_reset", "usb_reset"):
            return ActionResult(ok=False, message="trigger 必须是 none / confirm_usb_reset / usb_reset")
        args = f"--trigger {trigger} --delay-ms {int(delay_ms)} --duration-ms {int(duration_ms)} --interval-ms {int(interval_ms)}"
        if trigger == "confirm_usb_reset":
            st = await self.get_status()
            if not (st.profile and st.generation is not None and st.boot_id):
                return ActionResult(ok=False, message="无法解析 profilectl status（需要 profile/generation/boot_id）")
            args = (f"--trigger confirm_usb_reset --expected-profile {shlex.quote(st.profile)} "
                    f"--expected-generation {st.generation} --expected-boot-id {shlex.quote(st.boot_id)} "
                    f"--delay-ms {int(delay_ms)} --duration-ms {int(duration_ms)} --interval-ms {int(interval_ms)}")
        return await self._ctl(f"{KBDCTL} boot-entry {args} {k}", f"已执行 boot-entry {k}", timeout=duration_ms / 1000 + 40)

    async def set_profile(self, profile: str) -> ActionResult:
        if profile not in PROFILES:
            return ActionResult(ok=False, message=f"profile 必须是 {PROFILES}")
        r = await self._ctl(f"{PROFILECTL} {profile}", f"已切换 {profile}", timeout=300)
        if r.ok:
            self._abs_broken = False
            self._rel_cursor = None
            st = await self.get_status()
            r.details.update(profile=st.profile, generation=st.generation, iso_file=st.iso_file, iso_ro=st.iso_ro)
        return r

    async def toggle_ami_minimal_usb(self, enable: bool) -> ActionResult:
        try:
            code, out, err = await self._run_priv(f"bash -c {shlex.quote(AMI_ENABLE if enable else AMI_DISABLE)}", timeout=45)
        except Exception as e:  # noqa: BLE001
            return ActionResult(ok=False, message=f"SSH 执行失败: {e}")
        if code != 0:
            return ActionResult(ok=False, message=(err or out.decode()).strip()[:400])
        self.ami_minimal = bool(enable)
        return ActionResult(message="AMI 精简 USB（键盘+ISO）已" + ("启用" if enable else "恢复"),
                            details={"stdout": out.decode("utf-8", "replace")})

    async def apply_720p_edid(self, enable: bool) -> ActionResult:
        if enable:
            script = (SKILL_DIR / "scripts" / "set-720p-edid.py").read_text(encoding="utf-8")
            b64 = base64.b64encode(script.encode("utf-8")).decode("ascii")
            stub = f"import base64; exec(base64.b64decode({b64!r}).decode())"
            try:
                code, out, err = await self._run_priv(f"python3 -c {shlex.quote(stub)}", timeout=40)
            except Exception as e:  # noqa: BLE001
                return ActionResult(ok=False, message=f"SSH 执行失败: {e}")
            if code != 0:
                return ActionResult(ok=False, message=(err or out.decode()).strip()[-400:])
            self.edid_720p = True
            return ActionResult(message="720p EDID 已应用（HDMI 将重新协商）", details={"stdout": out.decode()})
        r = await self._ctl(f"/usr/bin/v4l2-ctl -d /dev/v4l-subdev0 --set-edid=pad=0,file={EDID_SOURCE}", "已恢复原始 EDID", timeout=40)
        if r.ok:
            self.edid_720p = False
        return r

    @staticmethod
    def build_tap_deploy_line() -> tuple[str, str]:
        raw = (SKILL_DIR / "scripts" / "live-tap.py").read_bytes()
        payload = base64.b64encode(zlib.compress(raw)).decode("ascii")
        line = ("import base64,pathlib,zlib;pathlib.Path('/tmp/fixmaster-tap.py').write_bytes("
                f"zlib.decompress(base64.b64decode('{payload}')))")
        return f'python3 -c "{line}" && sha256sum /tmp/fixmaster-tap.py', hashlib.sha256(raw).hexdigest()

    async def deploy_live_tap(self) -> ActionResult:
        cmd, digest = self.build_tap_deploy_line()
        r = await self.key_combo(["CTRL", "ALT", "T"])
        if not r.ok:
            return r
        await asyncio.sleep(3)
        r = await self.type_text(cmd + "; sleep 8; exit")
        if not r.ok:
            return r
        r = await self.key_press("ENTER")
        return ActionResult(ok=r.ok, message="已在 Live 终端写入触控脚本，请在画面核对 SHA256", details={"expected_sha256": digest})

    async def run_live_tap(self, x: int, y: int) -> ActionResult:
        x, y = int(x), int(y)
        if not (0 <= x < 1280 and 0 <= y < 720):
            return ActionResult(ok=False, message="Live 触控仅支持 1280x720 范围")
        r = await self.key_combo(["ALT", "F2"])
        if not r.ok:
            return r
        await asyncio.sleep(0.8)
        r = await self.type_text(f"sudo -n /usr/bin/python3 /tmp/fixmaster-tap.py {x} {y}")
        if not r.ok:
            return r
        await self.key_press("ENTER")
        await asyncio.sleep(2.0)
        return ActionResult(message=f"Live 触控点击 ({x}, {y})")

    async def run_diagnostic(self, command_id: str) -> ActionResult:
        if command_id not in DIAGNOSTICS:
            return ActionResult(ok=False, message=f"未知诊断项，可选: {', '.join(DIAGNOSTIC_IDS)}")
        try:
            code, out, err = await self._run_priv(f"bash -c {shlex.quote(DIAGNOSTICS[command_id])}", timeout=30)
        except Exception as e:  # noqa: BLE001
            return ActionResult(ok=False, message=f"SSH 执行失败: {e}")
        text = (out.decode("utf-8", "replace") + err).strip()
        return ActionResult(ok=code == 0, message=text[:4000], details={"command_id": command_id})
