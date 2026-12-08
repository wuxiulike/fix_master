from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from unittest import SkipTest, TestCase


ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parents[1]


def _require_git_checkout(repo_root: Path) -> None:
    try:
        result = subprocess.run(
            [
                "git",
                "rev-parse",
                "--is-inside-work-tree",
                "--show-toplevel",
            ],
            cwd=repo_root,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    except FileNotFoundError as error:
        raise SkipTest("requires Git checkout") from error

    if result.returncode != 0:
        if not (repo_root / ".git").exists():
            raise SkipTest("requires Git checkout")
        result.check_returncode()

    output = result.stdout.splitlines()
    if len(output) != 2:
        raise RuntimeError("unexpected output from git rev-parse")
    inside_work_tree, top_level = output
    is_same_checkout = Path(top_level).resolve() == repo_root.resolve()
    if inside_work_tree != "true" or not is_same_checkout:
        raise SkipTest("requires Git checkout")


class DriverAssetsTests(TestCase):
    def test_archive_check_skips_outside_a_git_checkout(self):
        with TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(SkipTest, "requires Git checkout"):
                _require_git_checkout(Path(temporary))

    def test_committed_release_archive_has_stable_line_endings_and_hashes(self):
        _require_git_checkout(REPO_ROOT)
        archive = subprocess.run(
            [
                "git",
                "archive",
                "--format=tar",
                "HEAD",
                "--",
                ".gitattributes",
                "work/zero-kbd/SHA256SUMS",
                "work/zero-kbd/drivers/windows-rndis",
                "work/zero-kbd/remote-config.txt",
            ],
            cwd=REPO_ROOT,
            check=True,
            stdout=subprocess.PIPE,
        ).stdout

        relatives = (
            "drivers/windows-rndis/README.txt",
            "drivers/windows-rndis/install.cmd",
            "drivers/windows-rndis/zero-kvm-rndis.inf",
            "remote-config.txt",
        )
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as release:
            attributes = (
                release.extractfile(".gitattributes").read().decode("ascii")
            )
            self.assertIn(
                "work/zero-kbd/drivers/windows-rndis/* text eol=crlf",
                attributes.splitlines(),
            )
            self.assertIn(
                "work/zero-kbd/remote-config.txt text eol=lf",
                attributes.splitlines(),
            )

            manifest = release.extractfile("work/zero-kbd/SHA256SUMS").read()
            entries = {}
            for line in manifest.decode("ascii").splitlines():
                digest, relative = line.split("  ", 1)
                entries[relative] = digest

            for relative in relatives:
                archived = release.extractfile(f"work/zero-kbd/{relative}").read()
                self.assertEqual(
                    hashlib.sha256(archived).hexdigest(),
                    entries[relative],
                )

                if relative.startswith("drivers/windows-rndis/"):
                    self.assertIn(b"\r\n", archived)
                    self.assertNotIn(b"\n", archived.replace(b"\r\n", b""))
                else:
                    self.assertIn(b"\n", archived)
                    self.assertNotIn(b"\r\n", archived)

    def test_committed_release_archive_marks_installer_executable(self):
        _require_git_checkout(REPO_ROOT)
        archive = subprocess.run(
            [
                "git",
                "archive",
                "--format=tar",
                "HEAD",
                "--",
                "work/zero-kbd/install-secure-control.sh",
            ],
            cwd=REPO_ROOT,
            check=True,
            stdout=subprocess.PIPE,
        ).stdout

        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as release:
            installer = release.getmember(
                "work/zero-kbd/install-secure-control.sh"
            )
            self.assertNotEqual(installer.mode & 0o111, 0)

    def test_rescue_media_contains_no_autorun_or_certificate_assets(self):
        asset_names = {
            path.name for path in (ROOT / "drivers/windows-rndis").iterdir()
        }

        self.assertEqual(
            asset_names,
            {"zero-kvm-rndis.inf", "install.cmd", "README.txt"},
        )

    def test_inf_matches_only_the_lab_windows_network_profile(self):
        text = (ROOT / "drivers/windows-rndis/zero-kvm-rndis.inf").read_text(
            encoding="ascii"
        )

        self.assertEqual(text.count("USB\\VID_1D6B&PID_0109&MI_00"), 1)
        self.assertIn("include=netrndis.inf", text.lower())
        self.assertIn("needs=usbrndis6.ndi", text.lower())
        self.assertIn("needs=usbrndis6.ndi.services", text.lower())

    def test_install_uses_only_the_packaged_inf(self):
        text = (ROOT / "drivers/windows-rndis/install.cmd").read_text(
            encoding="ascii"
        )
        lower = text.lower()

        self.assertIn(
            'pnputil /add-driver "%~dp0zero-kvm-rndis.inf" /install', lower
        )
        self.assertNotIn("http", lower)
        for network_tool in ("curl", "wget", "invoke-webrequest", "bitsadmin"):
            self.assertNotIn(network_tool, lower)

    def test_install_does_not_weaken_driver_signature_protection(self):
        text = (ROOT / "drivers/windows-rndis/install.cmd").read_text(
            encoding="ascii"
        ).lower()

        for forbidden in (
            "bcdedit",
            "testsigning",
            "nointegritychecks",
            "disable-integrity-checks",
            "loadoptions",
        ):
            self.assertNotIn(forbidden, text)

    def test_readme_sets_the_safe_windows_driver_policy(self):
        text = (ROOT / "drivers/windows-rndis/README.txt").read_text(
            encoding="ascii"
        ).lower()

        self.assertIn("experimental vid/pid", text)
        self.assertIn("vid_1d6b", text)
        self.assertIn("pid_0109", text)
        self.assertIn("prefer", text)
        self.assertIn("windows inbox rndis", text)
        self.assertIn("stop", text)
        self.assertIn("signed catalog", text)
        self.assertIn("must not disable driver signature enforcement", text)

    def test_iso_builder_accepts_exactly_one_output_and_has_fixed_inputs(self):
        text = (ROOT / "src/build-driver-iso").read_text(encoding="utf-8")

        self.assertIn('[ "$#" -eq 1 ]', text)
        self.assertIn("usage: build-driver-iso OUTPUT_ISO", text)
        self.assertIn('source_dir="$base/drivers/windows-rndis"', text)
        self.assertIn("-volid ZERO_KVM_NET", text)
        self.assertIn('xorriso=${XORRISO:-/usr/bin/xorriso}', text)
        self.assertIn('"$xorriso" -as mkisofs', text)
        self.assertIn("image_bytes=$(stat -c %s -- \"$1\")", text)
        self.assertIn('[ "$image_bytes" -ge 1048576 ]', text)
        self.assertIn("truncate -s 1M -- \"$1\"", text)
        self.assertNotIn("-padding", text)
        self.assertNotIn("$2", text)
        self.assertNotIn("${2", text)

    def test_iso_builder_pads_small_output_without_truncating_larger_output(self):
        if os.name != "posix" or shutil.which("sh") is None:
            raise SkipTest("requires POSIX shell")

        with TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            fake_xorriso = temporary_path / "fake-xorriso"
            fake_xorriso.write_text(
                "#!/bin/sh\n"
                "while [ \"$#\" -gt 0 ]; do\n"
                "  if [ \"$1\" = -o ]; then shift; output=$1; fi\n"
                "  shift\n"
                "done\n"
                "truncate -s \"$FAKE_XORRISO_BYTES\" -- \"$output\"\n",
                encoding="utf-8",
            )
            fake_xorriso.chmod(0o755)
            builder = ROOT / "src" / "build-driver-iso"

            for generated, expected in ((380_928, 1_048_576), (2_097_152, 2_097_152)):
                with self.subTest(generated=generated):
                    output = temporary_path / f"driver-{generated}.iso"
                    environment = os.environ.copy()
                    environment.update(
                        XORRISO=str(fake_xorriso),
                        FAKE_XORRISO_BYTES=str(generated),
                    )
                    subprocess.run(
                        ["sh", str(builder), str(output)],
                        check=True,
                        env=environment,
                    )
                    self.assertEqual(output.stat().st_size, expected)

    def test_iso_builder_creates_readable_driver_iso_when_xorriso_is_available(self):
        if os.name != "posix" or not Path("/usr/bin/xorriso").is_file():
            raise SkipTest("requires /usr/bin/xorriso")

        with TemporaryDirectory() as temporary:
            temporary_path = Path(temporary)
            output = temporary_path / "driver.iso"
            environment = os.environ.copy()
            environment.pop("XORRISO", None)
            subprocess.run(
                ["sh", str(ROOT / "src" / "build-driver-iso"), str(output)],
                check=True,
                env=environment,
            )
            self.assertGreaterEqual(output.stat().st_size, 1_048_576)

            information = subprocess.run(
                ["/usr/bin/xorriso", "-indev", str(output), "-pvd_info"],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertIn(
                "Volume Id    : ZERO_KVM_NET",
                information.stdout + information.stderr,
            )

            extracted = temporary_path / "extracted"
            subprocess.run(
                [
                    "/usr/bin/xorriso",
                    "-osirrox",
                    "on",
                    "-indev",
                    str(output),
                    "-extract",
                    "/",
                    str(extracted),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            for source in (ROOT / "drivers" / "windows-rndis").iterdir():
                self.assertEqual(
                    (extracted / source.name).read_bytes(),
                    source.read_bytes(),
                )

    def test_driver_media_assets_are_covered_by_real_manifest_hashes(self):
        entries = {}
        for line in (ROOT / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            digest, relative = line.split("  ", 1)
            entries[relative] = digest

        for relative in (
            "drivers/windows-rndis/zero-kvm-rndis.inf",
            "drivers/windows-rndis/install.cmd",
            "drivers/windows-rndis/README.txt",
            "src/build-driver-iso",
        ):
            path = ROOT / relative
            self.assertIn(relative, entries)
            self.assertEqual(entries[relative], hashlib.sha256(path.read_bytes()).hexdigest())
