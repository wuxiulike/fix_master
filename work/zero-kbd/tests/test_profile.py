import hashlib
import tempfile
from pathlib import Path
from unittest import TestCase

from profile import load_manifest, next_generation, parse_request, verify_iso


class ProfileRequestTests(TestCase):
    def test_profiles_are_allowlisted(self):
        for profile in (
            "safe",
            "boot_windows",
            "boot_ubuntu",
            "runtime",
            "net_driver",
            "net_windows",
            "net_linux",
        ):
            self.assertEqual(parse_request({"profile": profile}), profile)

    def test_target_and_paths_are_rejected(self):
        for request in (
            {"profile": "net_windows", "target": "windows"},
            {"profile": "boot_windows", "path": "/tmp/windows.iso"},
        ):
            with self.assertRaisesRegex(ValueError, "不允许的字段"):
                parse_request(request)

    def test_unknown_profile_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "未知 profile"):
            parse_request({"profile": "os_link"})

    def test_non_string_profile_is_rejected_without_type_error(self):
        with self.assertRaisesRegex(ValueError, "未知 profile"):
            parse_request({"profile": []})

class IsoTests(TestCase):
    def test_hash_must_match_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "windows.iso"
            image.write_bytes(b"iso")
            expected = hashlib.sha256(b"iso").hexdigest()
            self.assertEqual(verify_iso(image, {"windows.iso": expected}), expected)

    def test_missing_manifest_entry_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "windows.iso"
            image.write_bytes(b"iso")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                verify_iso(image, {})

    def test_mismatched_hash_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "ubuntu.iso"
            image.write_bytes(b"iso")
            with self.assertRaisesRegex(ValueError, "不匹配"):
                verify_iso(image, {"ubuntu.iso": "0" * 64})

    def test_manifest_accepts_standard_sha256sum_format(self):
        expected = hashlib.sha256(b"iso").hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "SHA256SUMS"
            path.write_text(f"{expected}  windows.iso\n", encoding="ascii")
            self.assertEqual(load_manifest(path), {"windows.iso": expected})

    def test_manifest_rejects_paths_and_duplicate_names(self):
        expected = hashlib.sha256(b"iso").hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "SHA256SUMS"
            path.write_text(
                f"{expected}  ../windows.iso\n{expected}  ../windows.iso\n",
                encoding="ascii",
            )
            with self.assertRaisesRegex(ValueError, "文件名"):
                load_manifest(path)


class GenerationTests(TestCase):
    def test_generation_increments_only_valid_non_negative_integer(self):
        self.assertEqual(next_generation({"generation": 4}), 5)
        self.assertEqual(next_generation({"generation": True}), 1)
        self.assertEqual(next_generation({"generation": -1}), 1)
        self.assertEqual(next_generation(None), 1)
