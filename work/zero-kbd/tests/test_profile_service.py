import hashlib
import json
import socket
import subprocess
import tempfile
from pathlib import Path
from unittest import TestCase

from profile_service import (
    IsoVerificationCache,
    ProfileManager,
    ProfileSwitchError,
    _read_request,
    _remove_socket_if_owned,
    atomic_write_status,
    load_config,
)


class ProfileManagerTests(TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.windows = root / "windows.iso"
        self.ubuntu = root / "ubuntu.iso"
        self.driver = root / "windows-rndis-driver.iso"
        self.windows.write_bytes(b"windows")
        self.ubuntu.write_bytes(b"ubuntu")
        self.driver.write_bytes(b"driver")
        self.manifest = root / "SHA256SUMS"
        self.manifest.write_text(
            f"{hashlib.sha256(b'windows').hexdigest()}  windows.iso\n"
            f"{hashlib.sha256(b'ubuntu').hexdigest()}  ubuntu.iso\n"
            f"{hashlib.sha256(b'driver').hexdigest()}  windows-rndis-driver.iso\n",
            encoding="ascii",
        )
        self.status_path = root / "status.json"
        self.switching_path = root / "switching"
        self.config = {
            "images": {
                "boot_windows": str(self.windows),
                "boot_ubuntu": str(self.ubuntu),
                "net_driver": str(self.driver),
            },
            "sha256_file": str(self.manifest),
            "status_file": str(self.status_path),
            "switching_file": str(self.switching_path),
        }
        self.calls = []

    def tearDown(self):
        self.temporary.cleanup()

    def successful_run(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, "", "")

    def manager(self, run=None):
        verifier = IsoVerificationCache(self.config)
        verifier.verify_all()
        return ProfileManager(
            self.config,
            run=run or self.successful_run,
            now=lambda: "2026-08-30T00:00:00Z",
            iso_verifier=verifier,
        )

    def test_missing_status_initializes_safe_generation_without_usb_rebuild(self):
        manager = self.manager()
        self.assertEqual(manager.status()["profile"], "safe")
        self.assertEqual(manager.status()["generation"], 1)
        self.assertEqual(manager.status()["changed_at"], "2026-08-30T00:00:00Z")
        self.assertEqual(json.loads(self.status_path.read_text(encoding="utf-8")), manager.status())
        self.assertEqual(self.calls, [])

    def test_malformed_positive_generation_status_is_replaced_with_safe_state(self):
        self.status_path.write_text('{"generation":7}\n', encoding="utf-8")
        manager = self.manager()
        self.assertEqual(
            manager.status(),
            {
                "profile": "safe",
                "target": None,
                "generation": 1,
                "changed_at": "2026-08-30T00:00:00Z",
                "usb_profile": "SAFE",
            },
        )
        self.assertEqual(json.loads(self.status_path.read_text(encoding="utf-8")), manager.status())
        self.assertEqual(self.calls, [])

    def test_invalid_status_payloads_are_replaced_with_safe_state(self):
        payloads = (
            "{\n",
            "[]\n",
            '{"profile":"safe","target":"windows","generation":7,'
            '"changed_at":"2026-08-29T00:00:00Z","usb_profile":"SAFE"}\n',
        )
        for payload in payloads:
            with self.subTest(payload=payload):
                self.status_path.write_text(payload, encoding="utf-8")
                manager = self.manager()
                self.assertEqual(manager.status()["profile"], "safe")
                self.assertEqual(manager.status()["generation"], 1)
                self.assertEqual(self.calls, [])

    def test_valid_existing_status_is_preserved_without_usb_rebuild(self):
        state = {
            "profile": "net_windows",
            "target": None,
            "generation": 7,
            "changed_at": "2026-08-29T00:00:00Z",
            "usb_profile": "NET WIN",
        }
        atomic_write_status(self.status_path, state)
        manager = self.manager()
        self.assertEqual(manager.status(), state)
        self.assertEqual(json.loads(self.status_path.read_text(encoding="utf-8")), state)
        self.assertEqual(self.calls, [])

    def test_windows_boot_is_verified_before_fixed_switch_commands(self):
        state = self.manager().apply({"profile": "boot_windows"})
        self.assertEqual(
            [call[0] for call in self.calls],
            [
                ["/usr/bin/systemctl", "stop", "zero-kvm-network.service"],
                ["/usr/bin/systemctl", "stop", "zero-mouse.service"],
                ["/usr/local/sbin/zero-kvm-gadget", "boot_windows"],
            ],
        )
        self.assertEqual(state["profile"], "boot_windows")
        self.assertEqual(state["generation"], 2)
        self.assertEqual(state["iso_sha256"], hashlib.sha256(b"windows").hexdigest())

    def test_ready_background_verification_is_reused_without_blocking_switch(self):
        class ReadyVerifier:
            def digest_for(self, profile):
                self.profile = profile
                return "a" * 64

        verifier = ReadyVerifier()
        manager = ProfileManager(
            self.config,
            run=self.successful_run,
            now=lambda: "2026-08-30T00:00:00Z",
            iso_verifier=verifier,
        )
        state = manager.apply({"profile": "boot_windows"})
        self.assertEqual(verifier.profile, "boot_windows")
        self.assertEqual(state["iso_sha256"], "a" * 64)

    def test_missing_background_verifier_rejects_iso_without_commands(self):
        manager = ProfileManager(
            self.config,
            run=self.successful_run,
            now=lambda: "2026-08-30T00:00:00Z",
        )
        with self.assertRaisesRegex(ProfileSwitchError, "未配置"):
            manager.apply({"profile": "boot_windows"})
        self.assertNotIn(
            ["/usr/local/sbin/zero-kvm-gadget", "boot_windows"],
            [call[0] for call in self.calls],
        )

    def test_runtime_starts_mouse_after_gadget(self):
        self.manager().apply({"profile": "runtime"})
        self.assertEqual(
            [call[0] for call in self.calls],
            [
                ["/usr/bin/systemctl", "stop", "zero-kvm-network.service"],
                ["/usr/bin/systemctl", "stop", "zero-mouse.service"],
                ["/usr/local/sbin/zero-kvm-gadget", "runtime"],
                ["/usr/bin/systemctl", "start", "zero-mouse.service"],
            ],
        )

    def test_network_starts_after_mouse_and_gadget(self):
        state = self.manager().apply({"profile": "net_windows"})
        self.assertEqual(
            [call[0] for call in self.calls],
            [
                ["/usr/bin/systemctl", "stop", "zero-kvm-network.service"],
                ["/usr/bin/systemctl", "stop", "zero-mouse.service"],
                ["/usr/local/sbin/zero-kvm-gadget", "net_windows"],
                ["/usr/bin/systemctl", "start", "zero-mouse.service"],
                ["/usr/bin/systemctl", "start", "zero-kvm-network.service"],
            ],
        )
        self.assertEqual((state["profile"], state["target"]), ("net_windows", None))

    def test_switch_failure_recovers_safe_and_records_error(self):
        def fail_requested_profile(argv, **kwargs):
            self.calls.append((argv, kwargs))
            if argv == ["/usr/local/sbin/zero-kvm-gadget", "boot_ubuntu"]:
                return subprocess.CompletedProcess(argv, 1, "", "gadget failed")
            return subprocess.CompletedProcess(argv, 0, "", "")

        manager = self.manager(fail_requested_profile)
        with self.assertRaisesRegex(ProfileSwitchError, "gadget failed"):
            manager.apply({"profile": "boot_ubuntu"})
        self.assertEqual(manager.status()["profile"], "safe")
        self.assertEqual(manager.status()["generation"], 2)
        self.assertFalse(self.switching_path.exists())
        self.assertIn(["/usr/local/sbin/zero-kvm-gadget", "safe"], [call[0] for call in self.calls])

    def test_stale_switching_marker_is_removed_during_initialization(self):
        self.switching_path.write_text("stale", encoding="ascii")
        self.manager()
        self.assertFalse(self.switching_path.exists())

    def test_switching_marker_exists_while_commands_run(self):
        def observe_marker(argv, **kwargs):
            self.calls.append((argv, kwargs))
            self.assertTrue(self.switching_path.exists())
            return subprocess.CompletedProcess(argv, 0, "", "")

        self.manager(observe_marker).apply({"profile": "safe"})
        self.assertFalse(self.switching_path.exists())

    def test_failed_safe_recovery_is_not_reported_as_safe(self):
        def fail_gadgets(argv, **kwargs):
            self.calls.append((argv, kwargs))
            if argv[0] == "/usr/local/sbin/zero-kvm-gadget":
                return subprocess.CompletedProcess(argv, 1, "", "failed")
            return subprocess.CompletedProcess(argv, 0, "", "")

        manager = self.manager(fail_gadgets)
        with self.assertRaises(ProfileSwitchError):
            manager.apply({"profile": "safe"})
        self.assertEqual(manager.status()["profile"], "unknown")

    def test_missing_external_command_still_records_unknown_state(self):
        def missing_command(_argv, **_kwargs):
            raise FileNotFoundError("missing command")

        manager = self.manager(missing_command)
        with self.assertRaisesRegex(ProfileSwitchError, "missing command"):
            manager.apply({"profile": "safe"})
        self.assertEqual(manager.status()["profile"], "unknown")

    def test_status_write_failure_recovers_safe(self):
        atomic_write_status(
            self.status_path,
            {
                "profile": "safe",
                "target": None,
                "generation": 1,
                "changed_at": "2026-08-29T00:00:00Z",
                "usb_profile": "SAFE",
            },
        )
        writes = 0

        def fail_first_write(path, state):
            nonlocal writes
            writes += 1
            if writes == 1:
                raise OSError("status disk failed")
            atomic_write_status(path, state)

        manager = ProfileManager(
            self.config,
            run=self.successful_run,
            now=lambda: "2026-08-30T00:00:00Z",
            write_status=fail_first_write,
            iso_verifier=type("ReadyVerifier", (), {"digest_for": lambda _self, _profile: "a" * 64})(),
        )
        with self.assertRaisesRegex(ProfileSwitchError, "status disk failed"):
            manager.apply({"profile": "boot_windows"})
        self.assertEqual(manager.status()["profile"], "safe")
        self.assertIn(["/usr/local/sbin/zero-kvm-gadget", "safe"], [call[0] for call in self.calls])

    def test_status_request_never_runs_external_command(self):
        manager = self.manager()
        result = manager.handle({"command": "status"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"]["profile"], "safe")
        self.assertEqual(self.calls, [])

    def test_request_paths_are_rejected_before_external_command(self):
        manager = self.manager()
        result = manager.handle({"profile": "boot_windows", "path": "/tmp/other.iso"})
        self.assertFalse(result["ok"])
        self.assertEqual(self.calls, [])

    def test_atomic_status_replaces_file_without_temporary_residue(self):
        state = {"profile": "safe", "target": None, "generation": 3}
        atomic_write_status(self.status_path, state)
        self.assertEqual(json.loads(self.status_path.read_text(encoding="utf-8")), state)
        self.assertEqual(list(self.status_path.parent.glob(".status.json.*")), [])


class ServiceProtocolTests(TestCase):
    def test_windows_media_type_is_optional_and_strict(self):
        example = Path(__file__).resolve().parents[1] / "config/zero-kvm.json.example"
        base = json.loads(example.read_text(encoding="utf-8"))
        base.pop("windows_media_type", None)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(base), encoding="utf-8")
            self.assertEqual(load_config(path).get("windows_media_type", "cdrom"), "cdrom")
            for value in ("cdrom", "disk", None, True, [], "raw"):
                with self.subTest(value=value):
                    path.write_text(json.dumps({**base, "windows_media_type": value}), encoding="utf-8")
                    if value in ("cdrom", "disk"):
                        self.assertEqual(load_config(path)["windows_media_type"], value)
                    else:
                        with self.assertRaisesRegex(ValueError, "windows_media_type"):
                            load_config(path)

    def test_socket_cleanup_removes_only_bound_socket_inode(self):
        if not hasattr(socket, "AF_UNIX"):
            self.skipTest("AF_UNIX unavailable")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.sock"
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                server.bind(str(path))
                bound = path.stat()
            finally:
                server.close()
            _remove_socket_if_owned(str(path), bound)
            self.assertFalse(path.exists())

    def test_incomplete_request_times_out(self):
        class TimedOutConnection:
            def recv(self, _size):
                raise socket.timeout("timed out")

        with self.assertRaisesRegex(ValueError, "请求超时"):
            _read_request(TimedOutConnection())

    def test_request_must_be_json_object(self):
        class ListConnection:
            def __init__(self):
                self.sent = False

            def recv(self, _size):
                if self.sent:
                    return b""
                self.sent = True
                return b"[]\n"

        with self.assertRaisesRegex(ValueError, "JSON 对象"):
            _read_request(ListConnection())

    def test_config_requires_fixed_absolute_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "images": {
                            "boot_windows": "/srv/zero-kvm/images/windows.iso",
                            "boot_ubuntu": "/srv/zero-kvm/images/ubuntu.iso",
                            "net_driver": "/srv/zero-kvm/images/windows-rndis-driver.iso",
                        },
                        "sha256_file": "/srv/zero-kvm/images/SHA256SUMS",
                        "status_file": "/run/zero-kvm/status.json",
                        "switching_file": "/run/zero-kvm/switching",
                    }
                ),
                encoding="utf-8",
            )
            config = load_config(path)
        self.assertEqual(config["status_file"], "/run/zero-kvm/status.json")

    def test_config_rejects_relative_managed_path(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "images": {
                            "boot_windows": "windows.iso",
                            "boot_ubuntu": "/srv/zero-kvm/images/ubuntu.iso",
                            "net_driver": "/srv/zero-kvm/images/windows-rndis-driver.iso",
                        },
                        "sha256_file": "/srv/zero-kvm/images/SHA256SUMS",
                        "status_file": "/run/zero-kvm/status.json",
                        "switching_file": "/run/zero-kvm/switching",
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "绝对路径"):
                load_config(path)

    def test_config_rejects_wrong_image_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "images": {"boot_windows": "/srv/zero-kvm/images/windows.iso"},
                        "sha256_file": "/srv/zero-kvm/images/SHA256SUMS",
                        "status_file": "/run/zero-kvm/status.json",
                        "switching_file": "/run/zero-kvm/switching",
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "镜像字段必须为"):
                load_config(path)


class IsoVerificationCacheTests(TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.windows = root / "windows.iso"
        self.ubuntu = root / "ubuntu.iso"
        self.driver = root / "windows-rndis-driver.iso"
        self.windows.write_bytes(b"windows")
        self.ubuntu.write_bytes(b"ubuntu")
        self.driver.write_bytes(b"driver")
        self.manifest = root / "SHA256SUMS"
        self.manifest.write_text(
            f"{hashlib.sha256(b'windows').hexdigest()}  windows.iso\n"
            f"{hashlib.sha256(b'ubuntu').hexdigest()}  ubuntu.iso\n"
            f"{hashlib.sha256(b'driver').hexdigest()}  windows-rndis-driver.iso\n",
            encoding="ascii",
        )
        self.config = {
            "images": {
                "boot_windows": str(self.windows),
                "boot_ubuntu": str(self.ubuntu),
                "net_driver": str(self.driver),
            },
            "sha256_file": str(self.manifest),
            "status_file": str(root / "status.json"),
            "switching_file": str(root / "switching"),
        }

    def tearDown(self):
        self.temporary.cleanup()

    def test_iso_request_is_rejected_until_background_hash_finishes(self):
        cache = IsoVerificationCache(self.config)
        with self.assertRaisesRegex(ValueError, "尚未完成"):
            cache.digest_for("boot_windows")
        cache.verify_all()
        self.assertEqual(cache.digest_for("boot_windows"), hashlib.sha256(b"windows").hexdigest())

    def test_file_change_after_hash_is_rejected(self):
        cache = IsoVerificationCache(self.config)
        cache.verify_all()
        self.windows.write_bytes(b"changed!")
        with self.assertRaisesRegex(ValueError, "已变更"):
            cache.digest_for("boot_windows")

    def test_hash_failure_is_retained_without_blocking_other_iso(self):
        self.manifest.write_text(
            f"{'0' * 64}  windows.iso\n"
            f"{hashlib.sha256(b'ubuntu').hexdigest()}  ubuntu.iso\n"
            f"{hashlib.sha256(b'driver').hexdigest()}  windows-rndis-driver.iso\n",
            encoding="ascii",
        )
        cache = IsoVerificationCache(self.config)
        cache.verify_all()
        with self.assertRaisesRegex(ValueError, "不匹配"):
            cache.digest_for("boot_windows")
        self.assertEqual(cache.digest_for("boot_ubuntu"), hashlib.sha256(b"ubuntu").hexdigest())
        self.assertEqual(cache.digest_for("net_driver"), hashlib.sha256(b"driver").hexdigest())

    def test_manifest_change_after_hash_is_rejected(self):
        cache = IsoVerificationCache(self.config)
        cache.verify_all()
        self.manifest.write_text(
            f"{'f' * 64}  windows.iso\n"
            f"{hashlib.sha256(b'ubuntu').hexdigest()}  ubuntu.iso\n",
            encoding="ascii",
        )
        with self.assertRaisesRegex(ValueError, "清单已变更"):
            cache.digest_for("boot_windows")
