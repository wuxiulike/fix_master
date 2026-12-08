from __future__ import annotations

import json
import subprocess
from unittest import TestCase
from unittest.mock import Mock

from pi3_kvm.context_observer import ContextObserver, ContextObserverError
from pi3_kvm.zero_client import ZeroClient


def zero_status(generation: int) -> dict[str, object]:
    return {
        "ok": True,
        "result": {"profile": "safe", "generation": generation},
    }


def capture_response(sha256: str = "a" * 64) -> bytes:
    return json.dumps(
        {
            "ok": True,
            "result": {
                "kind": "still",
                "path": "/var/lib/pi3-kvm-capture/captures/still.png",
                "sha256": sha256,
                "bytes": 1234,
            },
        }
    ).encode("utf-8")


class ContextObserverTests(TestCase):
    def make_observer(
        self,
        before: int = 7,
        after: int = 7,
        capture_sha256: str = "a" * 64,
        visual_frame: bytes = bytes(17 * 16),
    ):
        zero = Mock(spec=ZeroClient)
        zero.status.side_effect = [zero_status(before), zero_status(after)]

        def run_command(command, **_kwargs):
            stdout = (
                capture_response(capture_sha256)
                if command[0] == "/usr/local/bin/capturectl"
                else visual_frame
            )
            return Mock(returncode=0, stdout=stdout, stderr=b"")

        run = Mock(side_effect=run_command)
        return ContextObserver(zero, run=run), zero, run

    def test_observe_reads_zero_before_and_after_fixed_still_capture(self):
        observer, zero, run = self.make_observer()

        context = observer.observe()

        self.assertEqual(
            context,
            {
                "kind": "still",
                "path": "/var/lib/pi3-kvm-capture/captures/still.png",
                "bytes": 1234,
                "media_sha256": "0" * 64,
                "content_sha256": "a" * 64,
                "state_generation": 7,
            },
        )
        self.assertEqual(zero.status.call_count, 2)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(
            run.call_args_list[0].args[0],
            ["/usr/local/bin/capturectl", "still"],
        )
        self.assertEqual(
            run.call_args_list[1].args[0],
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                "/var/lib/pi3-kvm-capture/captures/still.png",
                "-vf",
                "scale=17:16,format=gray",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "gray",
                "-",
            ],
        )

    def test_png_byte_changes_do_not_change_identical_visual_fingerprint(self):
        first, _zero, _run = self.make_observer(capture_sha256="a" * 64)
        second, _zero, _run = self.make_observer(capture_sha256="b" * 64)
        first_context = first.observe()
        second_context = second.observe()

        self.assertEqual(
            first_context["media_sha256"],
            second_context["media_sha256"],
        )
        self.assertNotEqual(
            first_context["content_sha256"],
            second_context["content_sha256"],
        )

    def test_visual_fingerprint_preserves_coarse_brightness_change(self):
        dark, _zero, _run = self.make_observer(visual_frame=bytes(17 * 16))
        light, _zero, _run = self.make_observer(visual_frame=bytes([255]) * (17 * 16))

        self.assertNotEqual(
            dark.observe()["media_sha256"],
            light.observe()["media_sha256"],
        )

    def test_generation_change_rejects_captured_context(self):
        observer, zero, _run = self.make_observer(before=7, after=8)

        with self.assertRaisesRegex(ContextObserverError, "状态已变化"):
            observer.observe()

        self.assertEqual(zero.status.call_count, 2)

    def test_capture_timeout_is_wrapped(self):
        observer, zero, run = self.make_observer()
        run.side_effect = subprocess.TimeoutExpired(["capturectl"], 20)

        with self.assertRaisesRegex(ContextObserverError, "截图超时"):
            observer.observe()

        zero.status.assert_called_once_with()

    def test_invalid_capture_hash_is_rejected(self):
        observer, zero, _run = self.make_observer(capture_sha256="not-a-hash")

        with self.assertRaisesRegex(ContextObserverError, "截图响应无效"):
            observer.observe()

        zero.status.assert_called_once_with()

    def test_invalid_zero_generation_is_rejected_before_capture(self):
        observer, zero, run = self.make_observer()
        zero.status.side_effect = [zero_status(0)]

        with self.assertRaisesRegex(ContextObserverError, "Zero 状态无效"):
            observer.observe()

        run.assert_not_called()
