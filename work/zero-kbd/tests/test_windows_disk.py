from __future__ import annotations

import io
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from media_policy import MediaPolicyError, validate_media


ROOT = Path(__file__).resolve().parents[1]


def disk_fixture(path: Path) -> Path:
    total = 131072
    mbr = bytearray(512)
    struct.pack_into("<B3sB3sII", mbr, 446, 0, b"\0" * 3, 0xEF, b"\0" * 3, 2048, total)
    mbr[510:512] = b"\x55\xaa"
    boot = bytearray(512)
    boot[0:3] = b"\xeb\x58\x90"
    struct.pack_into("<H", boot, 11, 512)
    boot[13] = 1
    struct.pack_into("<H", boot, 14, 32)
    boot[16] = 2
    struct.pack_into("<I", boot, 28, 2048)
    struct.pack_into("<I", boot, 32, total)
    struct.pack_into("<I", boot, 36, 1024)
    struct.pack_into("<I", boot, 44, 2)
    struct.pack_into("<H", boot, 48, 1)
    struct.pack_into("<H", boot, 50, 6)
    boot[82:90] = b"FAT32   "
    boot[510:512] = b"\x55\xaa"
    with path.open("xb") as stream:
        stream.write(mbr)
        stream.seek(1048576)
        stream.write(boot)
        stream.truncate((2048 + total) * 512)
    return path


class WindowsDiskTests(TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.image = disk_fixture(self.root / "windows.img")

    def test_explicit_disk_accepts_fat32_layout(self):
        self.assertEqual(validate_media("boot_windows", self.image, "disk"), 0)

    def test_structure_reads_do_not_prefetch_extra_sectors(self):
        opened = []
        original_open = Path.open

        def observe_open(path, *args, **kwargs):
            stream = original_open(path, *args, **kwargs)
            opened.append(stream)
            return stream

        with patch.object(Path, "open", observe_open):
            self.assertEqual(validate_media("boot_windows", self.image, "disk"), 0)
        self.assertEqual(len(opened), 1)
        self.assertIsInstance(opened[0], io.FileIO)

    def test_default_keeps_cdrom_policy(self):
        self.assertEqual(validate_media("boot_windows", self.image), 1)

    def test_renaming_iso_does_not_make_a_disk(self):
        with self.image.open("r+b") as stream:
            stream.write(b"\0" * 512)
        with self.assertRaisesRegex(MediaPolicyError, "MBR"):
            validate_media("boot_windows", self.image, "disk")

    def test_invalid_mbr_and_fat32_fields_are_rejected(self):
        mutations = (
            (510, b"\0\0", "MBR"),
            (446, b"\x7f", "MBR"),
            (450, b"\x0c", "MBR"),
            (462, b"\x01", "MBR"),
            (454, struct.pack("<I", 1), "MBR"),
            (458, struct.pack("<I", 131073), "MBR"),
            (1048576, b"\0", "FAT32"),
            (1048576 + 510, b"\0\0", "FAT32"),
            (1048576 + 11, struct.pack("<H", 4096), "FAT32"),
            (1048576 + 13, b"\0", "FAT32"),
            (1048576 + 13, b"\x03", "FAT32"),
            (1048576 + 13, b"\x80", "FAT32"),
            (1048576 + 14, struct.pack("<H", 0), "FAT32"),
            (1048576 + 16, b"\x01", "FAT32"),
            (1048576 + 17, b"\x01", "FAT32"),
            (1048576 + 19, b"\x01", "FAT32"),
            (1048576 + 22, b"\x01", "FAT32"),
            (1048576 + 28, struct.pack("<I", 0), "FAT32"),
            (1048576 + 32, struct.pack("<I", 131071), "FAT32"),
            (1048576 + 36, struct.pack("<I", 0), "FAT32"),
            (1048576 + 36, struct.pack("<I", 1), "FAT32"),
            (1048576 + 42, b"\x01", "FAT32"),
            (1048576 + 44, struct.pack("<I", 0), "FAT32"),
            (1048576 + 44, struct.pack("<I", 131072), "FAT32"),
            (1048576 + 48, struct.pack("<H", 32), "FAT32"),
            (1048576 + 50, struct.pack("<H", 0), "FAT32"),
        )
        for offset, changed, message in mutations:
            with self.subTest(offset=offset, changed=changed):
                with self.image.open("r+b") as stream:
                    stream.seek(offset)
                    original = stream.read(len(changed))
                    stream.seek(offset)
                    stream.write(changed)
                try:
                    with self.assertRaisesRegex(MediaPolicyError, message):
                        validate_media("boot_windows", self.image, "disk")
                finally:
                    with self.image.open("r+b") as stream:
                        stream.seek(offset)
                        stream.write(original)

    def test_truncated_and_unaligned_disks_are_rejected(self):
        for size in (511, 1048576, self.image.stat().st_size - 1):
            with self.subTest(size=size):
                with self.image.open("r+b") as stream:
                    stream.truncate(size)
                with self.assertRaises(MediaPolicyError):
                    validate_media("boot_windows", self.image, "disk")

    def test_other_profiles_ignore_windows_disk_choice(self):
        self.assertEqual(validate_media("boot_ubuntu", self.image, "disk"), 0)
        self.assertEqual(validate_media("net_driver", self.image, "disk"), 1)
        with self.assertRaises(MediaPolicyError):
            validate_media("safe", self.image, "disk")

    def test_invalid_mode_is_rejected(self):
        for mode in ("raw", "", None, True, []):
            with self.subTest(mode=mode), self.assertRaisesRegex(MediaPolicyError, "windows_media_type"):
                validate_media("boot_windows", self.image, mode)

    def test_directory_and_missing_image_are_rejected(self):
        for path in (self.root, self.root / "missing.img"):
            with self.subTest(path=path), self.assertRaises((MediaPolicyError, OSError)):
                validate_media("boot_windows", path, "disk")

    def test_disk_symlink_is_rejected(self):
        link = self.root / "link.img"
        try:
            link.symlink_to(self.image)
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.assertRaisesRegex(MediaPolicyError, "regular file"):
            validate_media("boot_windows", link, "disk")

    def test_disk_fifo_is_rejected_without_opening_it(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("FIFO unavailable")
        fifo = self.root / "fifo"
        os.mkfifo(fifo)
        with self.assertRaisesRegex(MediaPolicyError, "regular file"):
            validate_media("boot_windows", fifo, "disk")

    def test_cli_disk_mode_and_invalid_mode(self):
        for mode, expected in (("disk", 0), ("raw", 1)):
            result = subprocess.run(
                [sys.executable, str(ROOT / "src/media_policy.py"), "boot_windows", str(self.image), mode],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, expected, result.stderr)
            if expected == 0:
                self.assertEqual(result.stdout.strip(), "0")
