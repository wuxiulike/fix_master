import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest import TestCase


ROOT = Path(__file__).resolve().parents[1]


class ForcedSshTests(TestCase):
    def _tool(self, name, windows_candidates):
        resolved = shutil.which(name)
        if resolved:
            return resolved
        for candidate in windows_candidates:
            if candidate.exists():
                return str(candidate)
        self.skipTest(f"{name} unavailable")

    def _generate_ed25519_public_key(self, directory):
        keygen = self._tool(
            "ssh-keygen",
            (
                Path("C:/Windows/System32/OpenSSH/ssh-keygen.exe"),
                Path("C:/Program Files/Git/usr/bin/ssh-keygen.exe"),
            ),
        )
        private_key = directory / "test_ed25519"
        subprocess.run(
            [keygen, "-q", "-t", "ed25519", "-N", "", "-f", str(private_key)],
            check=True,
            capture_output=True,
            timeout=10,
        )
        return private_key.with_suffix(".pub").read_text(encoding="ascii").strip()

    def _run_installer_key_validation(self, executor_text, capture_text):
        shell = self._tool(
            "sh",
            (Path("C:/Program Files/Git/usr/bin/sh.exe"),),
        )
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            executor_file = directory / "executor.pub"
            capture_file = directory / "capture.pub"
            executor_file.write_text(executor_text, encoding="ascii")
            capture_file.write_text(capture_text, encoding="ascii")
            environment = os.environ.copy()
            environment["PATH"] = str(Path(shell).parent) + os.pathsep + environment["PATH"]
            return subprocess.run(
                [
                    shell,
                    "./install-secure-control.sh",
                    str(executor_file),
                    str(capture_file),
                ],
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )

    def test_original_command_must_equal_request(self):
        text = (ROOT / "src/kvmctl-ssh").read_text(encoding="utf-8")
        self.assertIn('os.environ.get("SSH_ORIGINAL_COMMAND", "") != "request"', text)
        self.assertNotIn("shell=True", text)
        self.assertNotIn("os.system", text)
        self.assertNotIn("subprocess", text)
        self.assertIn(
            'client.connect("/run/zero-kvm-executor/executor.sock")', text
        )

    def test_forced_command_validates_bounded_single_line_response(self):
        text = (ROOT / "src/kvmctl-ssh").read_text(encoding="utf-8")
        self.assertIn("readline(65537)", text)
        self.assertIn("response.endswith", text)
        self.assertIn("len(response) > 65536", text)

    def test_executor_uses_persistent_state_directory_and_hardening(self):
        text = (ROOT / "systemd/zero-kvm-executor.service").read_text(
            encoding="utf-8"
        )
        self.assertIn("StateDirectory=zero-kvm", text)
        self.assertIn("RuntimeDirectory=zero-kvm-executor", text)
        self.assertIn("RuntimeDirectoryMode=0750", text)
        self.assertIn("Group=zero-kvm-remote", text)
        self.assertIn("Wants=time-sync.target", text)
        after = next(line for line in text.splitlines() if line.startswith("After="))
        self.assertIn("time-sync.target", after)
        self.assertIn("ExecStop=/usr/local/sbin/kvm-release-all", text)
        self.assertIn("NoNewPrivileges=yes", text)
        self.assertIn("ProtectHome=yes", text)
        self.assertIn("--serve", text)
        self.assertIn("Requires=zero-kvm-gadget.service zero-kbd.service", text)
        self.assertNotIn(
            "Requires=zero-kvm-gadget.service zero-kbd.service zero-mouse.service",
            text,
        )

    def test_deployment_manifest_covers_executor_assets(self):
        manifest = (ROOT / "SHA256SUMS").read_text(encoding="utf-8")
        self.assertIn("  src/kvm_executor.py\n", manifest)
        self.assertIn("  src/kvmctl-ssh\n", manifest)
        self.assertIn("  systemd/zero-kvm-executor.service\n", manifest)

    def test_executor_accept_loop_dispatches_connections_concurrently(self):
        text = (ROOT / "src/kvm_executor.py").read_text(encoding="utf-8")
        self.assertIn("threading.Thread", text)
        self.assertIn("_handle_connection", text)

    def test_secure_installer_creates_working_restricted_ssh_account(self):
        installer = (ROOT / "install-secure-control.sh").read_text(
            encoding="utf-8"
        )
        shell = (ROOT / "src/kvmctl-shell").read_text(encoding="utf-8")

        self.assertIn("groupadd --system zero-kvm-remote", installer)
        self.assertIn("--shell /usr/local/sbin/kvmctl-shell", installer)
        self.assertIn("--home-dir /var/lib/zero-kvm-ssh", installer)
        self.assertIn("--no-create-home", installer)
        self.assertIn("-m 0755 src/kvmctl-ssh", installer)
        self.assertIn("-m 0755 src/kvmctl-shell", installer)
        self.assertNotIn(">>.*authorized_keys", installer)
        self.assertNotIn("tee /home/", installer)
        self.assertIn(
            'restrict,command="/usr/local/sbin/kvmctl-ssh"', installer
        )
        self.assertIn("exec /usr/local/sbin/kvmctl-ssh", shell)
        self.assertNotIn("/bin/sh -c", shell)

    def test_secure_installer_requires_two_ed25519_public_key_files(self):
        installer = (ROOT / "install-secure-control.sh").read_text(
            encoding="utf-8"
        )

        self.assertIn('if [ "$#" -ne 2 ]; then', installer)
        self.assertIn(
            "EXECUTOR_ED25519_PUBLIC_KEY_FILE CAPTURE_ED25519_PUBLIC_KEY_FILE",
            installer,
        )
        self.assertIn("read_key()", installer)
        self.assertIn('$1 != "ssh-ed25519"', installer)
        self.assertIn('executor_key=$(read_key "$1" executor)', installer)
        self.assertIn('capture_key=$(read_key "$2" capture)', installer)
        self.assertIn('/usr/bin/ssh-keygen -l -f "$key_snapshot"', installer)
        self.assertNotIn("ssh-rsa", installer)

    def test_secure_installer_rejects_malformed_keys_without_echoing_them(self):
        with tempfile.TemporaryDirectory() as temporary:
            valid = self._generate_ed25519_public_key(Path(temporary))
        valid_without_comment = " ".join(valid.split()[:2])
        malformed = (
            ("garbage-only SECRET-GARBAGE", "garbage-only"),
            ("ssh-ed25519 NOT-BASE64 SECRET-BLOB", "NOT-BASE64"),
            (f"{valid}\n{valid}", valid.split()[1]),
            (f"{valid} EXTRA-FIELD", "EXTRA-FIELD"),
            (f"\n{valid}", valid.split()[1]),
            (f"{valid}\n\n", valid.split()[1]),
        )

        for role in ("executor", "capture"):
            for index, (bad_key, secret) in enumerate(malformed):
                with self.subTest(role=role, bad_key=bad_key.split()[0]):
                    accepted = valid_without_comment if index == 0 else valid
                    accepted_executor = accepted + "\n"
                    executor = bad_key if role == "executor" else accepted_executor
                    capture = bad_key if role == "capture" else valid
                    result = self._run_installer_key_validation(executor, capture)
                    self.assertEqual(
                        result.returncode, 2, msg=(result.stdout, result.stderr)
                    )
                    self.assertIn(f"invalid {role} public key file", result.stderr)
                    self.assertNotIn(secret, result.stdout + result.stderr)

    def test_secure_installer_validates_one_captured_key_record(self):
        installer = (ROOT / "install-secure-control.sh").read_text(
            encoding="utf-8"
        )

        self.assertIn('key_snapshot=$(mktemp /tmp/zero-kvm-public-key.XXXXXX)', installer)
        self.assertIn('chmod 0600 -- "$key_snapshot"', installer)
        self.assertIn('"$key_file" > "$key_snapshot"', installer)
        self.assertIn('/usr/bin/ssh-keygen -l -f "$key_snapshot"', installer)
        self.assertIn('read -r key_type key_blob key_comment < "$key_snapshot"', installer)
        self.assertNotIn('/usr/bin/ssh-keygen -l -f "$key_file"', installer)
        self.assertIn("trap cleanup_key_snapshot EXIT HUP INT TERM", installer)
        self.assertIn('rm -f -- "$key_snapshot"', installer)

    def test_secure_installer_claims_homes_before_checking_and_using_ssh_dirs(self):
        installer = (ROOT / "install-secure-control.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn("secure_root_directory()", installer)
        secure_start = installer.index("secure_root_directory()")
        secure_end = installer.index("\n}\n", secure_start)
        secure = installer[secure_start:secure_end]

        first_check = secure.index('require_real_directory "$directory"')
        claim_existing = secure.index('chown -h root:root -- "$directory"')
        claim_missing = secure.index("install -d -o root -g root")
        second_check = secure.rindex('require_real_directory "$directory"')
        self.assertLess(first_check, claim_existing)
        self.assertLess(first_check, claim_missing)
        self.assertLess(claim_existing, second_check)
        self.assertLess(claim_missing, second_check)

        users_ready = installer.index(
            "-g zero-kvm-capture -G video zero-kvm-capture"
        )
        executor_home = installer.index(
            'secure_root_directory "/var/lib/zero-kvm-ssh" 0755', users_ready
        )
        capture_home = installer.index(
            'secure_root_directory "/var/lib/zero-kvm-capture" 0755',
            executor_home,
        )
        executor_ssh = installer.index(
            'secure_root_directory "/var/lib/zero-kvm-ssh/.ssh" 0710',
            capture_home,
        )
        capture_ssh = installer.index(
            'secure_root_directory "/var/lib/zero-kvm-capture/.ssh" 0710',
            executor_ssh,
        )
        self.assertLess(users_ready, executor_home)
        self.assertLess(executor_home, capture_home)
        self.assertLess(capture_home, executor_ssh)
        self.assertLess(executor_ssh, capture_ssh)

        executor_recheck = installer.index(
            'require_real_directory "/var/lib/zero-kvm-ssh/.ssh"', capture_ssh
        )
        capture_recheck = installer.index(
            'require_real_directory "/var/lib/zero-kvm-capture/.ssh"',
            executor_recheck,
        )
        lock_install = installer.index("/var/lib/zero-kvm-capture/capture.lock")
        authorized_keys_use = installer.index(
            'executor_authorized_keys_tmp=$(mktemp', capture_recheck
        )
        self.assertLess(capture_ssh, executor_recheck)
        self.assertLess(executor_recheck, capture_recheck)
        self.assertLess(capture_recheck, lock_install)
        self.assertLess(capture_recheck, authorized_keys_use)

        self.assertIn('[ -L "$directory" ]', installer)
        self.assertIn('[ -e "$directory" ] && [ ! -d "$directory" ]', installer)
        self.assertIn('echo "unsafe directory path: $directory" >&2', installer)

    def test_secure_installer_creates_separate_capture_identity(self):
        installer = (ROOT / "install-secure-control.sh").read_text(
            encoding="utf-8"
        )

        self.assertIn("useradd --system --home-dir /var/lib/zero-kvm-capture", installer)
        self.assertIn("--shell /usr/local/sbin/kvm-capture-ssh", installer)
        self.assertIn("groupadd --system zero-kvm-capture", installer)
        self.assertIn("--gid zero-kvm-capture", installer)
        self.assertIn("--groups video zero-kvm-capture", installer)
        self.assertIn("-g zero-kvm-capture -G video zero-kvm-capture", installer)
        self.assertNotIn("--gid zero-kvm-remote zero-kvm-capture", installer)
        self.assertNotIn("usermod -a -G video zero-kvm-capture", installer)
        self.assertIn(
            'secure_root_directory "/var/lib/zero-kvm-capture" 0755',
            installer,
        )
        self.assertIn(
            'secure_root_directory "/var/lib/zero-kvm-capture/.ssh" 0710',
            installer,
        )
        self.assertIn(
            'chown root:zero-kvm-capture -- '
            '"/var/lib/zero-kvm-capture/.ssh"',
            installer,
        )
        self.assertIn(
            "install -o root -g zero-kvm-capture -m 0640 /dev/null "
            "/var/lib/zero-kvm-capture/capture.lock",
            installer,
        )

    def test_secure_installer_deploys_capture_assets_and_lock(self):
        installer = (ROOT / "install-secure-control.sh").read_text(
            encoding="utf-8"
        )

        for expected in (
            "src/zero_capture.py /usr/local/lib/zero-kbd/zero_capture.py",
            "src/kvm-capture-ssh /usr/local/sbin/kvm-capture-ssh",
            "src/zero-kvm-capture-setup /usr/local/sbin/zero-kvm-capture-setup",
            "systemd/zero-kvm-capture-ready.service "
            "/etc/systemd/system/zero-kvm-capture-ready.service",
            "../pi3-kvm/edid/two-lane.edid "
            "/usr/local/share/zero-kvm/two-lane.edid",
            "/var/lib/zero-kvm-capture/capture.lock",
            "systemctl enable zero-kvm-capture-ready.service",
        ):
            self.assertIn(expected, installer)

    def test_secure_installer_atomically_replaces_both_authorized_keys(self):
        installer = (ROOT / "install-secure-control.sh").read_text(
            encoding="utf-8"
        )

        self.assertIn(
            'restrict,command="/usr/local/sbin/kvmctl-ssh" %s controller-kvm-executor',
            installer,
        )
        self.assertIn(
            'restrict,command="/usr/local/sbin/kvm-capture-ssh" %s controller-kvm-capture',
            installer,
        )
        self.assertIn("trap cleanup_authorized_keys EXIT HUP INT TERM", installer)
        for role in ("executor", "capture"):
            final = f'${{{role}_authorized_keys}}'
            temporary = f'${{{role}_authorized_keys_tmp}}'
            self.assertIn(
                f'{role}_authorized_keys_tmp=$(mktemp "{final}.XXXXXX")', installer
            )
            self.assertIn(f'chmod 0600 -- "{temporary}"', installer)
            self.assertIn(f'chown root:root -- "{temporary}"', installer)
            self.assertIn(f'mv -fT -- "{temporary}" "{final}"', installer)
        self.assertIn(
            'chown root:zero-kvm-remote -- "${executor_authorized_keys_tmp}"',
            installer,
        )
        self.assertIn(
            'chown root:zero-kvm-capture -- "${capture_authorized_keys_tmp}"',
            installer,
        )
        self.assertEqual(installer.count('chmod 0640 -- "${'), 2)
        self.assertNotIn("authorized_keys.new", installer)
        self.assertIn(
            'secure_root_directory "/var/lib/zero-kvm-ssh" 0755',
            installer,
        )
        self.assertIn(
            'secure_root_directory "/var/lib/zero-kvm-ssh/.ssh" 0710',
            installer,
        )
        self.assertIn(
            'chown root:zero-kvm-remote -- "/var/lib/zero-kvm-ssh/.ssh"',
            installer,
        )
        self.assertNotIn("Review and append", installer)
        self.assertNotIn("printf '%s\\n' \"$executor_key\"", installer)
        self.assertNotIn("printf '%s\\n' \"$capture_key\"", installer)

    def test_secure_installer_separates_ssh_home_from_executor_state(self):
        installer = (ROOT / "install-secure-control.sh").read_text(
            encoding="utf-8"
        )

        self.assertIn(
            'secure_root_directory "/var/lib/zero-kvm-ssh" 0755',
            installer,
        )
        self.assertIn(
            'secure_root_directory "/var/lib/zero-kvm-ssh/.ssh" 0710',
            installer,
        )
        self.assertIn("/var/lib/zero-kvm-ssh/.ssh/authorized_keys", installer)
        self.assertNotIn("/var/lib/zero-kvm/.ssh", installer)

    def test_secure_installer_verifies_and_deploys_all_security_runtime_changes(self):
        installer = (ROOT / "install-secure-control.sh").read_text(
            encoding="utf-8"
        )

        self.assertIn("sha256sum -c SHA256SUMS", installer)
        self.assertIn("src/service.py /usr/local/lib/zero-kbd/service.py", installer)
        self.assertIn(
            "src/panel_service.py /usr/local/lib/zero-kbd/panel_service.py",
            installer,
        )
        self.assertIn(
            "systemd/zero-kbd.service /etc/systemd/system/zero-kbd.service",
            installer,
        )
        self.assertIn(
            "systemd/zero-kvm-panel.service /etc/systemd/system/zero-kvm-panel.service",
            installer,
        )
        self.assertIn(
            "systemctl restart zero-kbd.service zero-kvm-panel.service zero-kvm-executor.service",
            installer,
        )
        self.assertIn(
            "systemctl is-active --quiet zero-kbd.service zero-kvm-panel.service zero-kvm-executor.service",
            installer,
        )

    def test_secure_install_assets_are_in_manifest(self):
        manifest = (ROOT / "SHA256SUMS").read_text(encoding="utf-8")
        for path in (
            "install-secure-control.sh",
            "src/kvmctl-shell",
        ):
            self.assertIn(f"  {path}\n", manifest)
