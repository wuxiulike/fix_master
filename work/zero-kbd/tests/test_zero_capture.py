from __future__ import annotations

import hashlib
import io
import json
import struct
import subprocess
import sys
import zlib
from contextlib import redirect_stdout
from unittest import TestCase
from unittest.mock import Mock, patch

from zero_capture import CaptureError, CaptureService


PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def png_chunk(kind: bytes, data: bytes) -> bytes:
    checksum = zlib.crc32(kind + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", checksum)


def png(width: int = 1280, height: int = 720) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    scanlines = b"".join(b"\x00" + (b"\x00" * (width * 3)) for _ in range(height))
    return (
        PNG_MAGIC
        + png_chunk(b"IHDR", ihdr)
        + png_chunk(b"IDAT", zlib.compress(scanlines))
        + png_chunk(b"IEND", b"")
    )


def completed(returncode: int, stdout: object = "", stderr: object = ""):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


class CaptureServiceTests(TestCase):
    def test_no_signal_is_structured(self):
        run = Mock(return_value=completed(1, "", "Link has been severed"))

        self.assertEqual(
            CaptureService(run).status(),
            {"ok": True, "signal": False, "error": "no_signal"},
        )
        run.assert_called_once_with(
            [
                "/usr/bin/v4l2-ctl",
                "-d",
                "/dev/v4l-subdev0",
                "--query-dv-timings",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )

    def test_status_reports_bounded_timings(self):
        run = Mock(return_value=completed(0, "D" * 2048, ""))

        status = CaptureService(run).status()

        self.assertEqual(status["ok"], True)
        self.assertEqual(status["signal"], True)
        self.assertEqual(status["timings"], "D" * 1024)

    def test_still_returns_metadata_and_png(self):
        payload = png()
        run = Mock(
            side_effect=[
                completed(0, "DV timings: 1280x720p60", ""),
                completed(0, "", ""),
                completed(0, payload, b""),
            ]
        )

        with patch("zero_capture.time.time_ns", return_value=1788336000123456789):
            metadata, captured = CaptureService(run).still()

        self.assertEqual(captured, payload)
        self.assertEqual(
            metadata,
            {
                "ok": True,
                "signal": True,
                "width": 1280,
                "height": 720,
                "bytes": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
                "captured_at_ns": 1788336000123456789,
            },
        )

    def test_still_uses_only_fixed_devices_format_and_size(self):
        payload = png()
        run = Mock(
            side_effect=[
                completed(0, "locked", ""),
                completed(0, "", ""),
                completed(0, payload, b""),
            ]
        )

        CaptureService(run).still()

        self.assertEqual(
            [call.args[0] for call in run.call_args_list],
            [
                [
                    "/usr/bin/v4l2-ctl",
                    "-d",
                    "/dev/v4l-subdev0",
                    "--query-dv-timings",
                ],
                [
                    "/usr/bin/v4l2-ctl",
                    "-d",
                    "/dev/video0",
                    "--set-dv-bt-timings",
                    "query",
                ],
                [
                    "/usr/bin/ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "video4linux2",
                    "-input_format",
                    "uyvy422",
                    "-video_size",
                    "1280x720",
                    "-i",
                    "/dev/video0",
                    "-vf",
                    "select=gte(n\\,30)",
                    "-frames:v",
                    "1",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    "png",
                    "pipe:1",
                ],
            ],
        )

    def test_capture_api_accepts_no_path_device_or_encoding_parameters(self):
        run = Mock(return_value=completed(1))
        service = CaptureService(run)

        with self.assertRaises(TypeError):
            service.status("/dev/video9")
        with self.assertRaises(TypeError):
            service.still("/tmp/frame.png")
        with self.assertRaises(TypeError):
            CaptureService(run, device="/dev/video9")

    def test_still_rejects_invalid_png_magic_and_ihdr(self):
        cases = (
            b"not-png",
            PNG_MAGIC + struct.pack(">I", 13) + b"NOPE" + (b"\x00" * 17),
        )
        for payload in cases:
            with self.subTest(payload=payload[:16]):
                run = Mock(
                    side_effect=[
                        completed(0, "locked", ""),
                        completed(0, "", ""),
                        completed(0, payload, b""),
                    ]
                )

                with self.assertRaisesRegex(CaptureError, "PNG"):
                    CaptureService(run).still()

    def test_still_rejects_png_larger_than_eight_mib(self):
        payload = png() + (b"x" * (8 * 1024 * 1024))
        run = Mock(
            side_effect=[
                completed(0, "locked", ""),
                completed(0, "", ""),
                completed(0, payload, b""),
            ]
        )

        with self.assertRaisesRegex(CaptureError, "PNG"):
            CaptureService(run).still()

    def test_still_rejects_non_1280_by_720_png(self):
        for width, height in ((1920, 1080), (0, 720), (1280, 0)):
            with self.subTest(width=width, height=height):
                payload = png(width, height) if width and height else (
                    PNG_MAGIC
                    + struct.pack(">I", 13)
                    + b"IHDR"
                    + struct.pack(">II", width, height)
                    + b"\x08\x02\x00\x00\x00"
                )
                run = Mock(
                    side_effect=[
                        completed(0, "locked", ""),
                        completed(0, "", ""),
                        completed(0, payload, b""),
                    ]
                )

                with self.assertRaisesRegex(CaptureError, "分辨率"):
                    CaptureService(run).still()

    def test_still_reports_timing_failure(self):
        run = Mock(
            side_effect=[
                completed(0, "locked", ""),
                completed(1, "", "timing failed"),
            ]
        )

        with self.assertRaisesRegex(CaptureError, "timing failed"):
            CaptureService(run).still()
        self.assertEqual(run.call_count, 2)

    def test_still_reports_bounded_ffmpeg_failure(self):
        run = Mock(
            side_effect=[
                completed(0, "locked", ""),
                completed(0, "", ""),
                completed(1, b"partial", b"f" * 2048),
            ]
        )

        with self.assertRaises(CaptureError) as caught:
            CaptureService(run).still()
        self.assertEqual(str(caught.exception), "f" * 1024)

    def test_still_does_not_capture_when_signal_is_missing(self):
        run = Mock(return_value=completed(1, "", "no signal"))

        with self.assertRaisesRegex(CaptureError, "^no_signal$"):
            CaptureService(run).still()
        self.assertEqual(run.call_count, 1)


class CaptureCliTests(TestCase):
    def test_capture_errors_are_one_structured_json_line(self):
        for detail, error in (
            ("no_signal", "no_signal"),
            ("ffmpeg failed", "capture_error"),
        ):
            with self.subTest(detail=detail):
                service = Mock()
                service.still.side_effect = CaptureError(detail)
                output = io.StringIO()
                with (
                    patch("zero_capture.CaptureService", return_value=service),
                    patch.object(sys, "argv", ["zero_capture.py", "still"]),
                    redirect_stdout(output),
                    self.assertRaises(SystemExit) as stopped,
                ):
                    from zero_capture import main

                    main()

                self.assertEqual(stopped.exception.code, 1)
                self.assertEqual(
                    output.getvalue(),
                    json.dumps(
                        {"ok": False, "error": error, "detail": detail},
                        separators=(",", ":"),
                    )
                    + "\n",
                )

    def test_still_protocol_is_json_line_followed_by_png(self):
        from zero_capture import main

        payload = png()
        metadata = {
            "ok": True,
            "signal": True,
            "width": 1280,
            "height": 720,
            "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "captured_at_ns": 1788336000123456789,
        }
        service = Mock()
        service.still.return_value = (metadata, payload)
        raw = io.BytesIO()
        output = io.TextIOWrapper(raw, encoding="utf-8")

        with (
            patch("zero_capture.CaptureService", return_value=service),
            patch.object(sys, "argv", ["zero_capture.py", "still"]),
            patch.object(sys, "stdout", output),
        ):
            main()
        output.flush()

        line, captured = raw.getvalue().split(b"\n", 1)
        self.assertEqual(json.loads(line), metadata)
        self.assertEqual(captured, payload)

    def test_non_allowlisted_action_is_rejected_before_service_creation(self):
        from zero_capture import main

        with (
            patch("zero_capture.CaptureService", side_effect=AssertionError("must not run")),
            patch.object(sys, "argv", ["zero_capture.py", "clip"]),
            self.assertRaisesRegex(SystemExit, r"usage: zero_capture.py \{status\|still\}"),
        ):
            main()
