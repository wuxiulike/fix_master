from __future__ import annotations

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from media_policy import (  # noqa: E402
    CDROM_MAX_BYTES,
    CDROM_MIN_BYTES,
    MediaPolicyError,
    validate_media,
)


class MediaPolicyTests(TestCase):
    def image_with_size(self, directory: str, size: int) -> Path:
        image = Path(directory) / "image.iso"
        with image.open("wb") as output:
            output.truncate(size)
        return image

    def test_cdrom_profiles_enforce_both_kernel_boundaries(self):
        cases = (
            (CDROM_MIN_BYTES - 1, False),
            (CDROM_MIN_BYTES, True),
            (CDROM_MAX_BYTES, True),
            (CDROM_MAX_BYTES + 1, False),
        )
        for profile in ("boot_windows", "net_driver"):
            for size, accepted in cases:
                with self.subTest(profile=profile, size=size), TemporaryDirectory() as temporary:
                    image = self.image_with_size(temporary, size)
                    if accepted:
                        self.assertEqual(validate_media(profile, image), 1)
                    else:
                        with self.assertRaisesRegex(MediaPolicyError, "outside kernel CD-ROM size bounds"):
                            validate_media(profile, image)

    def test_ubuntu_hybrid_image_uses_disk_mode_without_cdrom_limit(self):
        with TemporaryDirectory() as temporary:
            image = self.image_with_size(temporary, CDROM_MAX_BYTES + 1)
            self.assertEqual(validate_media("boot_ubuntu", image), 0)

    def test_missing_image_is_rejected(self):
        with TemporaryDirectory() as temporary:
            image = Path(temporary) / "missing.iso"
            with self.assertRaisesRegex(MediaPolicyError, "not a regular file"):
                validate_media("boot_windows", image)

    def test_cli_reports_mode_and_rejects_out_of_range_cdrom(self):
        script = ROOT / "src" / "media_policy.py"
        with TemporaryDirectory() as temporary:
            image = self.image_with_size(temporary, CDROM_MIN_BYTES)
            accepted = subprocess.run(
                [sys.executable, str(script), "boot_windows", str(image)],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(accepted.returncode, 0, accepted.stderr)
            self.assertEqual(accepted.stdout.strip(), "1")

            image = self.image_with_size(temporary, CDROM_MIN_BYTES - 1)
            rejected = subprocess.run(
                [sys.executable, str(script), "boot_windows", str(image)],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(rejected.returncode, 1)
            self.assertIn("outside kernel CD-ROM size bounds", rejected.stderr)
