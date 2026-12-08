import asyncio
import hashlib
import io

import pytest
from PIL import Image

from workbench.config import SKILL_DIR, PiConnectionConfig
from workbench.kvm.base import normalize_key, pixel_to_hid_abs, split_combo
from workbench.kvm.mock_backend import SCENES, MockKVMBackend
from workbench.kvm.ssh_backend import SSHKVMBackend, fingerprint_sha256


def run(coro):
    return asyncio.run(coro)


def test_pixel_to_hid_abs():
    assert pixel_to_hid_abs(0, 0, 1280, 720) == (0, 0)
    assert pixel_to_hid_abs(1279, 719, 1280, 720) == (32767, 32767)
    assert pixel_to_hid_abs(640, 360, 1280, 720) == (round(640 * 32767 / 1279), round(360 * 32767 / 719))
    assert pixel_to_hid_abs(5000, -5, 1280, 720) == (32767, 0)


def test_key_normalization():
    assert normalize_key("del") == "DELETE" and normalize_key("Return") == "ENTER"
    assert split_combo("ctrl+alt+t") == ["CTRL", "ALT", "T"]
    with pytest.raises(ValueError):
        normalize_key("a; rm -rf /")


def test_all_scenes_render():
    async def go():
        b = MockKVMBackend()
        await b.connect()
        for s in SCENES:
            b.set_scene(s)
            fr = await b.capture_frame()
            im = Image.open(io.BytesIO(fr.jpeg_bytes))
            assert im.size == (1280, 720) and fr.scene == s
    run(go())


def test_install_flow():
    async def go():
        b = MockKVMBackend()
        await b.connect()
        r = await b.boot_entry("DELETE")
        assert r.ok and b.scene == "bios"
        # 未挂载镜像时选 USB 启动项应提示
        for _ in range(4):
            await b.key_press("DOWN")
        await b.key_press("ENTER")
        assert b.scene == "bios" and "未挂载" in b.bios_msg
        assert (await b.set_profile("boot-ubuntu")).ok
        await b.key_press("ENTER")
        assert b.scene == "ubuntu_live" and b.live_step == 0
        for _ in range(4):
            await b.key_press("ENTER")
        assert b.live_step == 4
        await b.mouse_click("left", 1100, 660, 1280, 720)  # 点击 Install
        assert b.live_step == 5
        b.live_started -= 100
        await b.capture_frame()
        assert b.live_step == 6
        await b.key_press("ENTER")
        assert b.live_step == 7 and b.installed
        await b.set_profile("runtime")
        await b.key_press("ENTER")
        assert b.scene == "desktop_repair" and not b.logged_in
        await b.secret_type("pw12345")
        await b.key_press("ENTER")
        assert b.logged_in
        await b.type_text("lsblk\n")
        assert any("sda2" in ln for ln in b.term_lines)
    run(go())


def test_game():
    async def go():
        b = MockKVMBackend()
        b.set_scene("arcade_game")
        t = b.targets[0]
        await b.mouse_click("left", t["x"], t["y"], 1280, 720)
        assert b.score >= 10 and b.combo == 1
        x0 = b.player[0]
        await b.key_press("D")
        assert b.player[0] == x0 + 56
        await b.type_text("a")
        assert b.player[0] == x0
    run(go())


def test_ssh_command_building():
    async def go():
        calls = []
        b = SSHKVMBackend(PiConnectionConfig(mode="ssh"))

        async def fake_run(cmd, stdin_data=None, timeout=30):
            calls.append((cmd, stdin_data))
            return 0, b"OK", ""
        b._run = fake_run
        await b.key_press("delete")
        await b.key_combo(["ctrl", "alt", "t"])
        await b.type_text("echo 'hi' $HOME")
        await b.mouse_click("left", 1279, 719, 1280, 720)
        cmds = [c for c, _ in calls]
        assert cmds[0] == "sudo -n /usr/local/bin/kbdctl press DELETE"
        assert cmds[1] == "sudo -n /usr/local/bin/kbdctl combo CTRL ALT T"
        assert "kbdctl type 'echo '\"'\"'hi'\"'\"' $HOME'" in cmds[2]
        assert cmds[3] == "sudo -n /usr/local/bin/mousectl move absolute 32767 32767"
        assert cmds[4] == "sudo -n /usr/local/bin/mousectl click left"
        # 机密只走 stdin
        calls.clear()
        r = await b.secret_type("S3cret!Pass")
        assert r.ok
        assert all("S3cret" not in c for c, _ in calls) and calls[0][1] in ("S3cret!Pass", b"S3cret!Pass")
        # 非法按键被拒绝
        with pytest.raises(ValueError):
            await b.key_press("A; reboot")
    run(go())


def test_ssh_boot_entry_confirm_usb_reset():
    async def go():
        calls = []
        b = SSHKVMBackend(PiConnectionConfig(mode="ssh"))

        async def fake_run(cmd, stdin_data=None, timeout=30):
            calls.append(cmd)
            if "bash -c" in cmd:
                return 0, (b"BOOT_ID=abc-123\nUDC=3f980000.usb configured\nLINKS=hid.usb0 mass_storage.usb0 \n"
                           b"PROFILE_BEGIN\nprofile: boot_ubuntu\ngeneration: 3\nPROFILE_END\n"
                           b"LUN_FILE=/x.iso\nLUN_RO=1\nTIMINGS_BEGIN\nActive width: 1280\nActive height: 720\nTIMINGS_END\n"), ""
            return 0, b"", ""
        b._run = fake_run
        r = await b.boot_entry("DELETE", "confirm_usb_reset", 18000, 250, 0)
        assert r.ok
        last = calls[-1]
        assert "--trigger confirm_usb_reset" in last and "--expected-generation 3" in last
        assert "--expected-boot-id abc-123" in last and "--expected-profile boot_ubuntu" in last and last.endswith("DELETE")
    run(go())


def test_ssh_password_sudo_and_secret_isolation():
    async def go():
        calls = []
        b = SSHKVMBackend(PiConnectionConfig(mode="ssh", auth_type="password", password="PiPass-1.2"))

        async def fake_run(cmd, stdin_data=None, timeout=30):
            calls.append((cmd, stdin_data))
            return 0, b"OK", ""
        b._run = fake_run
        await b.key_press("ENTER")
        cmd, data = calls[-1]
        assert cmd == "sudo -k -S -p '' /usr/local/bin/kbdctl press ENTER" and data == b"PiPass-1.2\n"
        assert "PiPass" not in cmd
        # 诊断脚本经 bash -c，stdin 只承载 sudo 密码
        await b.run_diagnostic("pi_health")
        cmd, data = calls[-1]
        assert "bash -c" in cmd and data == b"PiPass-1.2\n"
        # 机密：先直连 socket（无 sudo），目标机密码不进入 argv
        calls.clear()
        r = await b.secret_type("Target#Pw9")
        assert r.ok and len(calls) == 1
        assert not calls[0][0].startswith("sudo") and calls[0][1] == "Target#Pw9"
        assert all("Target#Pw9" not in c and "PiPass" not in c for c, _ in calls)
        # 直连失败后回退 sudo：stdin = sudo 密码行 + 机密
        calls.clear()
        results = iter([(1, b"", "denied"), (0, b"OK", "")])

        async def fake2(cmd, stdin_data=None, timeout=30):
            calls.append((cmd, stdin_data))
            return next(results)
        b._run = fake2
        assert (await b.secret_type("Target#Pw9")).ok
        assert calls[1][0].startswith("sudo -k -S -p ''") and calls[1][1] == "PiPass-1.2\nTarget#Pw9"
        assert "Target#Pw9" not in calls[1][0]
    run(go())


def test_ssh_parse_json_profile_and_no_signal():
    b = SSHKVMBackend(PiConnectionConfig(mode="ssh"))
    st = b.parse_status('BOOT_ID=x\nUDC=3f980000.usb configured\nLINKS=hid.usb0 \nPROFILE_BEGIN\n'
                        '{"changed_at": "t", "generation": 1, "profile": "safe", "target": null}\nPROFILE_END\n'
                        'LUN_FILE=\nLUN_RO=\nTIMINGS_BEGIN\nVIDIOC_QUERY_DV_TIMINGS: failed: Link has been severed\n'
                        '\tActive width: 0\n\tActive height: 0\nTIMINGS_END\n')
    assert st.profile == "safe" and st.generation == 1
    assert st.hdmi_signal is False and st.hdmi_resolution == ""
    st2 = b.parse_status("BOOT_ID=x\nTIMINGS_BEGIN\n\tActive width: 1280\n\tActive height: 720\nTIMINGS_END\n")
    assert st2.hdmi_signal and st2.hdmi_resolution == "1280x720"


def test_ssh_parse_status_and_fingerprint():
    b = SSHKVMBackend(PiConnectionConfig(mode="ssh"))
    st = b.parse_status("BOOT_ID=aaa\nUDC=u configured\nLINKS=hid.usb0 mass_storage.usb0 \nPROFILE_BEGIN\nprofile=runtime generation=2\nPROFILE_END\n"
                        "LUN_FILE=\nLUN_RO=1\nTIMINGS_BEGIN\nNo signal\nTIMINGS_END\n")
    assert st.connected and st.udc_state == "configured" and st.ami_minimal_usb and not st.hdmi_signal
    assert st.profile == "runtime" and st.generation == 2
    st2 = b.parse_status("BOOT_ID=bbb\n")
    assert st2.boot_id_changed
    assert fingerprint_sha256(b"abc").startswith("SHA256:") and "=" not in fingerprint_sha256(b"abc")


def test_ssh_hid_error_formatting():
    assert "运行态" in SSHKVMBackend._fmt_hid_error("/run/zero-mouse.sock", "[Errno 11] 鼠标 HID 写入重试耗尽")
    assert "safe" in SSHKVMBackend._fmt_hid_error("/run/zero-mouse.sock", "[Errno 2] No such file or directory")


def test_ssh_abs_mouse_fallback_to_relative():
    async def go():
        b = SSHKVMBackend(PiConnectionConfig(mode="ssh"))
        sent = []

        def fake_bridge(sock, req, timeout):
            sent.append((sock, req))
            if req.get("command") == "move" and req.get("mode") == "absolute":
                return {"ok": False, "error": "[Errno 11] 鼠标 HID 写入重试耗尽"}
            return {"ok": True}

        b._hid_call_sync = fake_bridge
        # 人工模式（allow_rel_fallback=False）返回 abs_mouse_unsupported，让前端自动切相对鼠标
        r1 = await b.mouse_move(100, 100, 1280, 720, allow_rel_fallback=False)
        assert not r1.ok and r1.details.get("code") == "abs_mouse_unsupported" and b._abs_broken
        # AI/宏模式（allow_rel_fallback=True）自动改走相对鼠标归零+步进定位并点击
        sent.clear()
        r2 = await b.mouse_click("left", 120, 60, 1280, 720, allow_rel_fallback=True)
        assert r2.ok and b._rel_cursor == (120, 60)
        assert any(r["command"] == "move" and r["mode"] == "relative" for _, r in sent)
        assert sent[-1][1] == {"command": "click", "button": "left"}
    run(go())


def test_live_tap_payload():
    line, digest = SSHKVMBackend.build_tap_deploy_line()
    raw = (SKILL_DIR / "scripts" / "live-tap.py").read_bytes()
    assert digest == hashlib.sha256(raw).hexdigest()
    assert "/tmp/fixmaster-tap.py" in line and line.startswith('python3 -c "')


def test_ssh_run_auto_reconnect_on_channel_exception():
    import paramiko

    class FakeChan:
        def __init__(self):
            self.closed = False
        def shutdown_write(self): pass
        def recv_exit_status(self): return 0
        def close(self): self.closed = True

    class FakeIO:
        def __init__(self, data=b""):
            self.data = data
            self.channel = FakeChan()
        def write(self, _): pass
        def flush(self): pass
        def read(self): return self.data
        def close(self): pass

    class FakeTransport:
        def is_active(self): return True

    class FakeClient:
        def __init__(self, fail_first=False):
            self.fail_first = fail_first
            self.closed = False
        def get_transport(self): return FakeTransport()
        def exec_command(self, cmd, timeout=None, get_pty=False):
            if self.fail_first:
                raise paramiko.ChannelException(2, "Connect failed")
            return FakeIO(), FakeIO(b"OK"), FakeIO(b"")
        def close(self): self.closed = True

    b = SSHKVMBackend(PiConnectionConfig(mode="ssh"))
    clients = [FakeClient(fail_first=True), FakeClient(fail_first=False)]
    created = []

    def fake_connect():
        c = clients.pop(0)
        created.append(c)
        return c

    b._connect_sync = fake_connect
    rc, out, err = b._run_sync("echo hi", None, 5.0)
    assert rc == 0 and out == b"OK" and err == ""
    assert len(created) == 2 and created[0].closed and not created[1].closed
