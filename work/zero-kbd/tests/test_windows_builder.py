from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "tools/build_windows_usb.py"


class WindowsBuilderTests(TestCase):
    def builder(self):
        self.assertTrue(SCRIPT.is_file(), "Windows image builder not implemented")
        spec = importlib.util.spec_from_file_location("windows_builder", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_archive_paths_are_confined_and_unique(self):
        builder = self.builder()
        valid = "----------\nPath = sources/install.wim\nSize = 10\nFolder = -\n"
        self.assertEqual(builder.archive_paths(valid), {"sources/install.wim"})
        for name in ("../outside", "/outside", "C:/outside", "a/../../outside", "a\\b", "a//b", "./a"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                builder.archive_paths(valid.replace("sources/install.wim", name))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            builder.archive_paths(valid + "\nPath = SOURCES/INSTALL.WIM\nSize = 10\nFolder = -\n")

    def test_archive_rejects_links_and_unattended_setup(self):
        builder = self.builder()
        valid = "----------\nPath = safe\nSize = 10\nFolder = -\n"
        for extra in ("Symbolic Link = outside\n", "Hard Link = outside\n", "Attributes = L\n", "Mode = lrwxrwxrwx\n"):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                builder.archive_paths(valid + extra)
        for name in ("AUTOUNATTEND.XML", "sources/unattend.xml"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "unattended"):
                builder.archive_paths(valid.replace("Path = safe", "Path = " + name))

    def test_archive_rejects_missing_listing_and_bad_metadata(self):
        builder = self.builder()
        for text in ("", "----------\n", "----------\nPath = a\n", "----------\nPath = a\nFolder = -\nSize = -1\n"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                builder.archive_paths(text)

    def test_image_size_has_a_hard_cap(self):
        builder = self.builder()
        self.assertEqual(builder.image_size(1, 1), 512 * 1024**2)
        self.assertEqual(builder.image_size(8 * 1024**3, 1000) % (128 * 1024**2), 0)
        with self.assertRaisesRegex(ValueError, "budget"):
            builder.image_size(9 * 1024**3, 1)

    def test_space_budget_uses_full_required_size(self):
        builder = self.builder()
        self.assertIsNone(builder.require_space(1000, 1000))
        with self.assertRaisesRegex(ValueError, "insufficient space"):
            builder.require_space(999, 1000)

    def test_existing_output_is_never_overwritten(self):
        builder = self.builder()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root / "keep.img"
            output.write_bytes(b"keep")
            with self.assertRaises(ValueError):
                builder.new_path(output)
            self.assertEqual(output.read_bytes(), b"keep")
            self.assertEqual(builder.new_path(root / "new.img"), root / "new.img")
            with self.assertRaises(ValueError):
                builder.new_path(root / "missing-parent/new.img")

    def test_output_traversal_and_symlinks_are_rejected(self):
        builder = self.builder()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "subdir").mkdir()
            with self.assertRaises(ValueError):
                builder.new_path(root / "subdir/../new.img")
            link = root / "link"
            try:
                link.symlink_to(root / "subdir", target_is_directory=True)
            except OSError:
                self.skipTest("symlinks unavailable")
            with self.assertRaises(ValueError):
                builder.new_path(link / "new.img")
            with self.assertRaises(ValueError):
                builder.new_path(link)

    def test_tree_records_hashes_files_and_empty_directories(self):
        builder = self.builder()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "empty").mkdir()
            (root / "hello.txt").write_bytes(b"hello")
            self.assertEqual(builder.tree_records(root), {
                "empty": {"type": "directory"},
                "hello.txt": {"type": "file", "size": 5, "sha256": hashlib.sha256(b"hello").hexdigest()},
            })

    def test_tree_records_rejects_fifo(self):
        builder = self.builder()
        if not hasattr(os, "mkfifo"):
            self.skipTest("FIFO unavailable")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            os.mkfifo(root / "pipe")
            with self.assertRaisesRegex(ValueError, "non-regular"):
                builder.tree_records(root)

    def test_wim_metadata_keeps_all_indexes(self):
        builder = self.builder()
        raw = '<WIM><IMAGE INDEX="1"><NAME>first</NAME></IMAGE><IMAGE INDEX="2"><NAME>second</NAME></IMAGE></WIM>'
        images = builder.wim_images(raw.encode("utf-16"))
        self.assertEqual([item[0] for item in images], ["1", "2"])
        for invalid in (b"broken", b"<WIM/>" ):
            with self.subTest(invalid=invalid), self.assertRaises((ValueError, ET.ParseError)):
                builder.wim_images(invalid)

    def test_wim_paths_reject_answers_and_unparseable_output(self):
        builder = self.builder()
        self.assertIsNone(builder.validate_wim_listing(b"/\n/Windows\n/Windows/file.dll\n"))
        for path in (b"/Windows/Panther/Unattend.xml", b"/AUTOUNATTEND.XML"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "unattended"):
                builder.validate_wim_listing(b"/\n" + path + b"\n")
        for invalid in (b"", b"warning: missing listing\n", b"/\n/bad\x00name\n", b"/\n/\xff\n"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                builder.validate_wim_listing(invalid)

    def test_builder_rejects_nonregular_input_before_using_tools(self):
        builder = self.builder()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaisesRegex(ValueError, "regular file"):
                builder.build(root, "a" * 64, root / "out.img", root / "work")
            self.assertFalse((root / "out.img").exists())
            if hasattr(os, "mkfifo"):
                os.mkfifo(root / "input.iso")
                with self.assertRaisesRegex(ValueError, "regular file"):
                    builder.build(root / "input.iso", "a" * 64, root / "out.img", root / "work")

    def _integration_fixture(self, root):
        for command in ("7z", "wimlib-imagex", "mkfs.fat", "fsck.fat", "mcopy", "xorriso"):
            if shutil.which(command) is None:
                self.skipTest(f"integration dependency missing: {command}")
        tree = root / "input"
        (tree / "efi/boot").mkdir(parents=True)
        (tree / "sources").mkdir()
        (tree / "efi/boot/bootx64.efi").write_bytes(b"fixture, not a bootable OS")
        (tree / "empty").mkdir()
        payload = root / "wim-source"
        payload.mkdir()
        (payload / "hello.txt").write_text("unchanged test data", encoding="utf-8")
        wim = tree / "sources/install.wim"
        subprocess.run(["wimlib-imagex", "capture", str(payload), str(wim), "first"], check=True, capture_output=True)
        subprocess.run(["wimlib-imagex", "append", str(payload), str(wim), "second"], check=True, capture_output=True)
        shutil.copyfile(wim, tree / "sources/boot.wim")
        return tree

    def _make_iso(self, root, tree):
        iso = root / "fixture.iso"
        subprocess.run(["xorriso", "-as", "mkisofs", "-R", "-J", "-o", str(iso), str(tree)], check=True, capture_output=True)
        return iso

    def test_real_tools_roundtrip_keeps_source_and_image_indexes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tree = self._integration_fixture(root)
            builder = self.builder()
            iso = self._make_iso(root, tree)
            expected = builder.sha256(iso)
            result = subprocess.run([
                sys.executable, str(SCRIPT), "--iso", str(iso), "--sha256", expected,
                "--output", str(root / "out.img"), "--work-dir", str(root / "work"),
            ], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            report = json.loads((root / "work/build-report.json").read_text(encoding="utf-8"))
            self.assertEqual(builder.sha256(iso), expected)
            self.assertEqual(builder.sha256(root / "out.img"), report["image_sha256"])
            self.assertEqual(report["wim_images_before"], report["wim_images_after"])
            self.assertEqual(len(report["wim_images_after"]), 2)
            self.assertNotIn("sources/install.wim", report["files"])
            self.assertIn("sources/install.swm", report["files"])
            self.assertEqual(report["checks"], "passed")
            self.assertEqual((root / "out.img").stat().st_mode & 0o222, 0)
            (root / "out.img").chmod(0o600)

    def test_bad_hash_or_unattended_input_never_publishes_image(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tree = self._integration_fixture(root)
            builder = self.builder()
            (tree / "autounattend.xml").write_bytes(b"must not execute")
            iso = self._make_iso(root, tree)
            for digest, error in (("a" * 64, "SHA256 mismatch"), (builder.sha256(iso), "unattended")):
                with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                    builder.build(iso, digest, root / "out.img", root / "work")
                self.assertFalse((root / "out.img").exists())

    def test_fat32_file_limit_is_checked_before_publication(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tree = self._integration_fixture(root)
            builder = self.builder()
            builder.MAX_FILE = 1
            iso = self._make_iso(root, tree)
            with self.assertRaisesRegex(ValueError, "FAT32 size limit"):
                builder.build(iso, builder.sha256(iso), root / "out.img", root / "work")
            self.assertFalse((root / "out.img").exists())

    def test_unattended_file_inside_later_wim_index_never_publishes(self):
        for name in ("boot.wim", "install.wim"):
            with self.subTest(wim=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                tree = self._integration_fixture(root)
                builder = self.builder()
                payload = root / "wim-source"
                panther = payload / "Windows/Panther"
                panther.mkdir(parents=True)
                (panther / "Unattend.xml").write_bytes(b"must not execute")
                subprocess.run([
                    "wimlib-imagex", "append", str(payload), str(tree / "sources" / name), "third",
                ], check=True, capture_output=True)
                iso = self._make_iso(root, tree)
                try:
                    with self.assertRaisesRegex(ValueError, "unattended"):
                        builder.build(iso, builder.sha256(iso), root / "out.img", root / "work")
                    self.assertFalse((root / "out.img").exists())
                finally:
                    if (root / "out.img").exists():
                        (root / "out.img").chmod(0o600)

    def test_real_multiple_parts_and_missing_part_gate(self):
        for missing_part in (False, True):
            with self.subTest(missing_part=missing_part), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                tree = self._integration_fixture(root)
                builder = self.builder()
                payload = root / "large-payload"
                payload.mkdir()
                for number in range(3):
                    (payload / f"data{number}.bin").write_bytes(os.urandom(700000))
                large_wim = root / "large.wim"
                subprocess.run(["wimlib-imagex", "capture", str(payload), str(large_wim), "first"],
                               check=True, capture_output=True)
                subprocess.run(["wimlib-imagex", "append", str(payload), str(large_wim), "second"],
                               check=True, capture_output=True)
                shutil.copyfile(large_wim, tree / "sources/install.wim")
                iso = self._make_iso(root, tree)
                expected = builder.sha256(iso)
                real_run = subprocess.run

                def small_split(command, *args, **kwargs):
                    command = list(command)
                    splitting = command[:2] == ["wimlib-imagex", "split"]
                    if splitting:
                        command[4] = "1"
                    result = real_run(command, *args, **kwargs)
                    if splitting and result.returncode == 0 and missing_part:
                        Path(command[3]).with_name("install2.swm").rename(root / "withheld.swm")
                    return result

                try:
                    with patch.object(subprocess, "run", small_split):
                        if missing_part:
                            with self.assertRaisesRegex(ValueError, "command failed"):
                                builder.build(iso, expected, root / "out.img", root / "work")
                            self.assertFalse((root / "out.img").exists())
                        else:
                            report = builder.build(iso, expected, root / "out.img", root / "work")
                            parts = [name for name in report["files"] if name.endswith(".swm")]
                            self.assertEqual(len(parts), 3)
                            self.assertEqual(len(report["wim_images_after"]), 2)
                            self.assertEqual(report["wim_images_before"], report["wim_images_after"])
                            self.assertEqual(report["checks"], "passed")
                    self.assertEqual(builder.sha256(iso), expected)
                finally:
                    if (root / "out.img").exists():
                        (root / "out.img").chmod(0o600)
