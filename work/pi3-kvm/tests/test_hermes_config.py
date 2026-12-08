import os
import runpy
import stat
import tempfile
from pathlib import Path
from unittest import TestCase

import yaml


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "bin/configure-hermes-kvm-tools"
DANGEROUS = {
    "terminal",
    "file",
    "code_execution",
    "browser",
    "computer_use",
    "delegation",
    "cronjob",
    "vision",
    "skills",
}


class HermesConfigTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = runpy.run_path(str(SCRIPT), run_name="hermes_config_test")

    def test_configure_preserves_credentials_and_other_platforms(self):
        original = {
            "model": {
                "default": "deepseek-v4-flash-vision-exp",
                "api_key": "keep-secret",
            },
            "platforms": {
                "feishu": {"enabled": True, "app_secret": "keep-feishu"},
                "weixin": {"enabled": True, "token": "keep-weixin"},
            },
            "platform_toolsets": {
                "telegram": ["terminal"],
                "feishu": ["terminal"],
            },
            "unrelated": {"keep": True},
        }

        configured = self.module["configure"](original)

        self.assertEqual(configured["model"], original["model"])
        self.assertEqual(configured["platforms"], original["platforms"])
        self.assertEqual(configured["unrelated"], {"keep": True})
        self.assertEqual(
            configured["platform_toolsets"]["telegram"],
            ["terminal"],
        )
        expected = list(self.module["MESSAGE_TOOLSETS"])
        self.assertEqual(configured["platform_toolsets"]["feishu"], expected)
        self.assertEqual(configured["platform_toolsets"]["weixin"], expected)
        self.assertFalse(DANGEROUS.intersection(expected))

    def test_mcp_server_has_fixed_stdio_command_and_exact_tool_include(self):
        configured = self.module["configure"]({})
        server = configured["mcp_servers"]["visual-repair"]

        self.assertEqual(
            server["command"],
            "/opt/pi3-kvm-hermes/venv/bin/python",
        )
        self.assertEqual(
            server["args"],
            ["/usr/local/lib/pi3-kvm/pi3_kvm/hermes_tool_server.py"],
        )
        self.assertEqual(
            server["tools"]["include"],
            [
                "kvm_status",
                "kvm_screenshot",
                "kvm_observe",
                "kvm_plan_status",
                "kvm_stop",
            ],
        )
        serialized = repr(server)
        for forbidden in ("approve", "reject", "execute", "ssh", "url"):
            self.assertNotIn(forbidden, serialized.lower())

    def test_write_is_atomic_mode_0640_and_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.yaml"
            path.write_text(
                yaml.safe_dump({"model": {"default": "keep"}}),
                encoding="utf-8",
            )
            os.chmod(path, 0o640)

            self.module["configure_path"](path)
            first = path.read_bytes()
            self.module["configure_path"](path)

            self.assertEqual(path.read_bytes(), first)
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
            self.assertEqual(yaml.safe_load(first)["model"], {"default": "keep"})
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_non_object_or_symlink_config_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            invalid = root / "invalid.yaml"
            invalid.write_text("- not\n- an\n- object\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                self.module["configure_path"](invalid)

            target = root / "target.yaml"
            target.write_text("{}\n", encoding="utf-8")
            link = root / "link.yaml"
            try:
                link.symlink_to(target)
            except OSError:
                return
            with self.assertRaises(ValueError):
                self.module["configure_path"](link)

    def test_cli_uses_only_root_managed_fixed_config_path(self):
        self.assertEqual(
            self.module["CONFIG_PATH"],
            Path("/etc/pi3-kvm/hermes-config.yaml"),
        )
        with self.assertRaises(ValueError):
            self.module["validate_managed_path"](
                self.module["CONFIG_PATH"],
                effective_uid=1000,
            )
        with self.assertRaises(SystemExit):
            self.module["main"](["/tmp/other.yaml"])
