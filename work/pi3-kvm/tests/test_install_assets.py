from pathlib import Path
from unittest import TestCase


ROOT = Path(__file__).resolve().parents[1]


class InstallAssetTests(TestCase):
    def test_deployment_assets_are_forced_to_lf_in_git(self):
        attributes = (ROOT.parents[1] / ".gitattributes").read_text(
            encoding="utf-8"
        )

        for pattern in (
            "work/zero-kbd/*.sh text eol=lf",
            "work/pi3-kvm/*.sh text eol=lf",
            "work/pi3-kvm/bin/* text eol=lf",
            "work/pi3-kvm/config/* text eol=lf",
            "work/pi3-kvm/systemd/*.service text eol=lf",
        ):
            self.assertIn(pattern, attributes)

    def test_pi_installer_creates_separate_authority_groups(self):
        text = (ROOT / "install-secure-control.sh").read_text(encoding="utf-8")

        self.assertIn("groupadd --system pi3-kvm-planner", text)
        self.assertIn("groupadd --system pi3-kvm-approver", text)
        self.assertIn("groupadd --system pi3-kvm-media", text)
        self.assertIn("groupadd --system pi3-kvm-emergency", text)
        self.assertIn("groupadd --system pi3-kvm-hermes", text)
        self.assertIn("usermod -g pi3-kvm-planner", text)
        self.assertIn("-G pi3-kvm-approver pi3-kvm", text)
        self.assertIn("--gid pi3-kvm-planner pi3-kvm-agent", text)
        agent_line = next(
            line for line in text.splitlines() if "pi3-kvm-agent" in line and "useradd" in line
        )
        self.assertNotIn("approver", agent_line)
        self.assertIn("usermod -a -G pi3-kvm-media pi3-kvm-agent", text)
        self.assertIn("usermod -a -G pi3-kvm-emergency pi3-kvm-agent", text)
        self.assertIn("gpasswd -d pi3-kvm-agent pi3-kvm-approver", text)
        self.assertIn("--gid pi3-kvm-media pi3-kvm-capture", text)
        self.assertIn("gpasswd -d pi3-kvm-capture pi3-kvm-approver", text)
        self.assertIn("gpasswd -d pi3-kvm-capture pi3-kvm-planner", text)
        self.assertIn("gpasswd -d pi3-kvm-capture pi3-kvm-emergency", text)
        self.assertIn("--gid pi3-kvm-hermes pi3-kvm-hermes", text)
        self.assertIn("gpasswd -d pi3-kvm-hermes pi3-kvm-planner", text)
        self.assertIn("gpasswd -d pi3-kvm-hermes pi3-kvm-approver", text)
        self.assertIn("usermod -a -G pi3-kvm-media pi3-kvm-hermes", text)
        self.assertIn("usermod -a -G pi3-kvm-emergency pi3-kvm-hermes", text)

    def test_pi_installer_uses_fixed_install_modes_and_enables_services(self):
        text = (ROOT / "install-secure-control.sh").read_text(encoding="utf-8")

        self.assertIn("-m 0755 bin/repairctl", text)
        self.assertIn("-m 0755 bin/repair-loopctl", text)
        self.assertIn("-m 0755 bin/configure-hermes-kvm-tools", text)
        self.assertIn("-m 0755 hermes/skills/visual-repair/scripts/repair-tool", text)
        self.assertIn("-m 0644 edid/two-lane.edid", text)
        self.assertIn("-m 0644 systemd/pi3-kvm-controller.service", text)
        self.assertIn("-m 0644 systemd/pi3-kvm-repair-loop.service", text)
        self.assertIn("-m 0644 systemd/pi3-kvm-hermes-gateway.service", text)
        self.assertIn("-m 0644 systemd/pi3-kvm-peer-heartbeat.service", text)
        self.assertIn("-m 0644 hermes/skills/visual-repair/SKILL.md", text)
        self.assertIn(
            "-m 0640 config/analysis-prompt.txt /etc/pi3-kvm/analysis-prompt.txt",
            text,
        )
        self.assertIn(
            "config/peer-heartbeat.env.example /etc/pi3-kvm/peer-heartbeat.env",
            text,
        )
        self.assertIn(
            "config/hermes-platforms.env.example /etc/pi3-kvm/hermes-platforms.env",
            text,
        )
        self.assertIn(
            "/var/lib/pi3-kvm-hermes/.hermes/skills/visual-repair/SKILL.md",
            text,
        )
        self.assertIn(
            "install -d -o root -g root -m 0755 /etc/pi3-kvm",
            text,
        )
        self.assertIn(
            "install -d -o pi3-kvm-hermes -g pi3-kvm-hermes -m 0700 /var/lib/pi3-kvm-hermes/.hermes",
            text,
        )
        self.assertIn("systemctl daemon-reload", text)
        self.assertIn("systemctl enable pi3-kvm-controller.service", text)
        self.assertIn("systemctl enable pi3-kvm-peer-heartbeat.service", text)
        self.assertNotIn("systemctl start pi3-kvm-controller.service", text)
        self.assertNotIn("systemctl enable pi3-kvm-hermes-gateway.service", text)

    def test_capture_artifacts_use_media_group_not_executor_credentials(self):
        text = (ROOT / "systemd/pi3-kvm-capture.service").read_text(
            encoding="utf-8"
        )

        self.assertIn("Group=pi3-kvm-media", text)
        self.assertIn("User=pi3-kvm-capture", text)
        self.assertIn("SupplementaryGroups=video", text)
        self.assertIn("StateDirectory=pi3-kvm-capture", text)
        self.assertIn("UMask=0027", text)
        self.assertIn("/var/lib/pi3-kvm-capture/captures", text)

    def test_hermes_gateway_loads_platform_and_model_credentials(self):
        text = (ROOT / "systemd/pi3-kvm-hermes-gateway.service").read_text(
            encoding="utf-8"
        )

        self.assertIn(
            "EnvironmentFile=/etc/pi3-kvm/hermes-platforms.env",
            text,
        )
        self.assertIn(
            "EnvironmentFile=/etc/pi3-kvm/deepseek.env",
            text,
        )

    def test_host_key_verifier_requires_expected_fingerprint_and_is_atomic(self):
        text = (ROOT / "verify-zero-host-key.sh").read_text(encoding="utf-8")

        self.assertIn('[ "$#" -eq 3 ]', text)
        self.assertIn("ssh-keyscan", text)
        self.assertIn("ssh-keygen -lf", text)
        self.assertIn("-E sha256", text)
        self.assertIn('[ "$actual" = "$expected" ]', text)
        self.assertIn("mktemp", text)
        self.assertIn("mv -f", text)

    def test_zero_client_keeps_strict_host_key_checking(self):
        text = (ROOT / "src/pi3_kvm/zero_client.py").read_text(encoding="utf-8")

        self.assertIn('"StrictHostKeyChecking=yes"', text)
        self.assertIn(
            '"UserKnownHostsFile=/var/lib/pi3-kvm/keys/known_hosts"', text
        )
