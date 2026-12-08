import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from pi3_kvm.media_prepare import (
    MediaError,
    image_data_url,
    verified_image_data_url,
    video_to_gif,
)


class MediaPrepareTests(TestCase):
    def test_png_becomes_data_url(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "frame.png"
            path.write_bytes(b"\x89PNG\r\n\x1a\nbody")

            self.assertTrue(image_data_url(path).startswith("data:image/png;base64,"))

    def test_unknown_media_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "x.bin"
            path.write_bytes(b"x")

            with self.assertRaisesRegex(MediaError, "媒体格式"):
                image_data_url(path)

    def test_verified_image_uses_the_exact_bytes_bound_to_the_plan_hash(self):
        import hashlib

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "frame.png"
            data = b"\x89PNG\r\n\x1a\nbody"
            path.write_bytes(data)
            digest = hashlib.sha256(data).hexdigest()

            self.assertTrue(
                verified_image_data_url(path, digest).startswith(
                    "data:image/png;base64,"
                )
            )
            with self.assertRaisesRegex(MediaError, "SHA-256"):
                verified_image_data_url(path, "0" * 64)

    def test_video_conversion_is_bounded(self):
        run = Mock(return_value=Mock(returncode=0, stderr=""))

        video_to_gif(Path("clip.mp4"), Path("clip.gif"), run)

        argv = run.call_args.args[0]
        self.assertIn("fps=2,scale=800:-2", argv)
        self.assertIn("10", argv)
