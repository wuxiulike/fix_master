import os
import shutil
import subprocess
from pathlib import Path
from unittest import TestCase, skipUnless


ROOT = Path(__file__).resolve().parents[1]
POSIX_SHELL = shutil.which("sh")
if POSIX_SHELL is None and os.name == "nt":
    candidate = Path(r"C:\Program Files\Git\bin\sh.exe")
    if candidate.exists():
        POSIX_SHELL = str(candidate)


class HermesAssetsTests(TestCase):
    def test_skill_has_valid_frontmatter_and_explicit_authority_boundary(self):
        text = (
            ROOT / "hermes/skills/visual-repair/SKILL.md"
        ).read_text(encoding="utf-8")

        self.assertTrue(text.startswith("---\n"))
        self.assertIn("name: visual-repair", text)
        self.assertIn("platforms: [linux]", text)
        for tool in (
            "mcp__visual_repair__kvm_status",
            "mcp__visual_repair__kvm_screenshot",
            "mcp__visual_repair__kvm_observe",
            "mcp__visual_repair__kvm_plan_status",
            "mcp__visual_repair__kvm_stop",
        ):
            self.assertIn(tool, text)
        self.assertNotIn("terminal(command=", text)
        self.assertIn("不能批准或拒绝", text)
        self.assertIn("Zero KEY2", text)
        self.assertNotIn("192.168.1.134", text)
        self.assertNotIn("ssh ", text)

    def test_wrapper_exposes_only_planning_status_and_emergency_stop(self):
        text = (
            ROOT / "hermes/skills/visual-repair/scripts/repair-tool"
        ).read_text(encoding="utf-8")

        self.assertIn(
            "status|screenshot|observe|observe-5s",
            text,
        )
        self.assertIn("plan-status", text)
        self.assertIn("/usr/local/bin/repair-loopctl", text)
        self.assertIn("/usr/local/bin/repairctl", text)
        self.assertNotIn(" approve", text)
        self.assertNotIn(" reject", text)
        self.assertNotIn("eval", text)
        self.assertNotIn("ssh", text)

    @skipUnless(POSIX_SHELL, "requires a POSIX shell")
    def test_wrapper_rejects_extra_or_shell_like_arguments_before_dispatch(self):
        wrapper = ROOT / "hermes/skills/visual-repair/scripts/repair-tool"
        for args in (
            ["status", "extra"],
            ["plan-status", "4821", "extra"],
            ["plan-status", "48;21"],
            ["shell"],
        ):
            with self.subTest(args=args):
                completed = subprocess.run(
                    [str(POSIX_SHELL), str(wrapper), *args],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                self.assertEqual(completed.returncode, 2)

    def test_gateway_unit_runs_without_planner_or_approver_authority(self):
        text = (ROOT / "systemd/pi3-kvm-hermes-gateway.service").read_text(
            encoding="utf-8"
        )

        self.assertIn("User=pi3-kvm-hermes", text)
        self.assertIn("Group=pi3-kvm-hermes", text)
        self.assertIn(
            "SupplementaryGroups=pi3-kvm-media pi3-kvm-emergency",
            text,
        )
        self.assertNotIn("pi3-kvm-planner", text)
        self.assertNotIn("pi3-kvm-approver", text)
        self.assertIn("ProtectHome=yes", text)
        self.assertIn("NoNewPrivileges=yes", text)
        self.assertIn(
            "BindReadOnlyPaths=/etc/pi3-kvm/hermes-config.yaml:/var/lib/pi3-kvm-hermes/.hermes/config.yaml",
            text,
        )
        self.assertIn("Environment=VIRTUAL_ENV=/opt/pi3-kvm-hermes/venv", text)
        self.assertIn(
            "EnvironmentFile=/etc/pi3-kvm/hermes-platforms.env",
            text,
        )
        self.assertIn(
            "Environment=PATH=/var/lib/pi3-kvm-hermes/.hermes/node/bin:/opt/pi3-kvm-hermes/venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            text,
        )

    def test_lf_rules_cover_hermes_skill_and_scripts(self):
        text = (ROOT.parents[1] / ".gitattributes").read_text(encoding="utf-8")

        self.assertIn("work/pi3-kvm/hermes/**/*.md text eol=lf", text)
        self.assertIn("work/pi3-kvm/hermes/**/scripts/* text eol=lf", text)
