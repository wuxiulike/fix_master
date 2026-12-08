import subprocess
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from pi3_kvm.capture import CaptureError, CaptureService


class CaptureServiceTests(TestCase):
    def test_status_reports_no_signal_without_throwing(self):
        runner = Mock(return_value=Mock(returncode=1, stdout="", stderr="Link has been severed"))
        service = CaptureService(Path("captures"), "/dev/video0", runner)
        self.assertEqual(service.status(), {"signal": False, "device": "/dev/video0"})
        runner.assert_called_once_with(
            ["v4l2-ctl", "-d", "/dev/video0", "--query-dv-timings"],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_artifact_path_is_generated_below_capture_root(self):
        service = CaptureService(Path("captures"), "/dev/video0", Mock())
        path = service.new_artifact_path("still", ".png")
        self.assertEqual(path.parent, Path("captures"))
        self.assertTrue(path.name.startswith("still-"))
        self.assertEqual(path.suffix, ".png")

    def test_unknown_artifact_kind_is_rejected(self):
        service = CaptureService(Path("captures"), "/dev/video0", Mock())
        with self.assertRaisesRegex(CaptureError, "未知产物类型"):
            service.new_artifact_path("../../tmp/x", ".png")

    def test_artifact_suffix_cannot_escape_capture_root(self):
        service = CaptureService(Path("captures"), "/dev/video0", Mock())
        with self.assertRaisesRegex(CaptureError, "未知产物扩展名"):
            service.new_artifact_path("still", "/../../../../tmp/escape.png")

    def test_still_requires_signal(self):
        runner = Mock(
            return_value=subprocess.CompletedProcess(
                args=[], returncode=1, stdout="", stderr="no signal"
            )
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "captures"
            service = CaptureService(root, "/dev/video0", runner)

            with self.assertRaisesRegex(CaptureError, "没有有效 HDMI 信号"):
                service.capture_still()

            self.assertFalse(root.exists())
            runner.assert_called_once()

    def test_clip_duration_is_allowlisted(self):
        service = CaptureService(Path("captures"), "/dev/video0", Mock())

        with self.assertRaisesRegex(CaptureError, "视频时长"):
            service.capture_clip(4)

    def test_clip_duration_rejects_non_integers_before_running_commands(self):
        runner = Mock(side_effect=AssertionError("不应调用外部命令"))
        service = CaptureService(Path("captures"), "/dev/video0", runner)

        for duration in (3.0, True, "3"):
            with self.subTest(duration=duration), self.assertRaisesRegex(
                CaptureError, "视频时长"
            ):
                service.capture_clip(duration)

        runner.assert_not_called()

    def test_still_uses_single_frame_ffmpeg_command(self):
        commands = []

        def runner(command, **_kwargs):
            commands.append(command)
            if command[0] == "ffmpeg":
                Path(command[-1]).write_bytes(b"frame")
            return subprocess.CompletedProcess(command, 0, "", "")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "captures"
            service = CaptureService(root, "/dev/video0", runner)

            metadata = service.capture_still()

            self.assertEqual(
                commands[2],
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "video4linux2",
                    "-input_format",
                    "uyvy422",
                    "-i",
                    "/dev/video0",
                    "-vf",
                    "select=gte(n\\,30),setpts=PTS-STARTPTS",
                    "-frames:v",
                    "1",
                    "-y",
                    metadata["path"],
                ],
            )
            self.assertEqual(metadata["kind"], "still")
            self.assertEqual(metadata["bytes"], 5)

    def test_allowed_clip_durations_use_fixed_ffmpeg_command(self):
        for duration in (3, 5, 10):
            with self.subTest(duration=duration), tempfile.TemporaryDirectory() as directory:
                commands = []

                def runner(command, **_kwargs):
                    commands.append(command)
                    if command[0] == "ffmpeg":
                        Path(command[-1]).write_bytes(b"clip")
                    return subprocess.CompletedProcess(command, 0, "", "")

                root = Path(directory) / "captures"
                service = CaptureService(root, "/dev/video0", runner)

                metadata = service.capture_clip(duration)

                self.assertEqual(
                    commands[2],
                    [
                        "ffmpeg",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-f",
                        "video4linux2",
                        "-input_format",
                        "uyvy422",
                        "-i",
                        "/dev/video0",
                        "-t",
                        str(duration),
                        "-vf",
                        "select=gte(n\\,30),setpts=PTS-STARTPTS,fps=5,scale=1280:-2",
                        "-an",
                        "-c:v",
                        "libx264",
                        "-preset",
                        "ultrafast",
                        "-pix_fmt",
                        "yuv420p",
                        "-movflags",
                        "+faststart",
                        "-y",
                        metadata["path"],
                    ],
                )
                self.assertEqual(metadata["kind"], "clip")
                self.assertEqual(metadata["duration"], duration)
                self.assertEqual(metadata["bytes"], 4)

    def test_still_rejects_and_removes_empty_artifact(self):
        artifacts = []

        def runner(command, **_kwargs):
            if command[0] == "ffmpeg":
                artifact = Path(command[-1])
                artifact.touch()
                artifacts.append(artifact)
            return subprocess.CompletedProcess(command, 0, "", "")

        with tempfile.TemporaryDirectory() as directory:
            service = CaptureService(Path(directory) / "captures", "/dev/video0", runner)

            with self.assertRaisesRegex(CaptureError, "截图失败"):
                service.capture_still()

            self.assertFalse(artifacts[0].exists())

    def test_still_failure_removes_partial_artifact(self):
        artifacts = []

        def runner(command, **_kwargs):
            if command[0] == "ffmpeg":
                artifact = Path(command[-1])
                artifact.write_bytes(b"partial")
                artifacts.append(artifact)
                return subprocess.CompletedProcess(command, 1, "", "ffmpeg failed")
            return subprocess.CompletedProcess(command, 0, "", "")

        with tempfile.TemporaryDirectory() as directory:
            service = CaptureService(Path(directory) / "captures", "/dev/video0", runner)

            with self.assertRaisesRegex(CaptureError, "ffmpeg failed"):
                service.capture_still()

            self.assertFalse(artifacts[0].exists())

    def test_clip_rejects_and_removes_empty_artifact(self):
        artifacts = []

        def runner(command, **_kwargs):
            if command[0] == "ffmpeg":
                artifact = Path(command[-1])
                artifact.touch()
                artifacts.append(artifact)
            return subprocess.CompletedProcess(command, 0, "", "")

        with tempfile.TemporaryDirectory() as directory:
            service = CaptureService(Path(directory) / "captures", "/dev/video0", runner)

            with self.assertRaisesRegex(CaptureError, "短视频采集失败"):
                service.capture_clip(3)

            self.assertFalse(artifacts[0].exists())

    def test_clip_failure_removes_partial_artifact(self):
        artifacts = []

        def runner(command, **_kwargs):
            if command[0] == "ffmpeg":
                artifact = Path(command[-1])
                artifact.write_bytes(b"partial")
                artifacts.append(artifact)
                return subprocess.CompletedProcess(command, 1, "", "ffmpeg failed")
            return subprocess.CompletedProcess(command, 0, "", "")

        with tempfile.TemporaryDirectory() as directory:
            service = CaptureService(Path(directory) / "captures", "/dev/video0", runner)

            with self.assertRaisesRegex(CaptureError, "ffmpeg failed"):
                service.capture_clip(3)

            self.assertFalse(artifacts[0].exists())

    def test_metadata_contains_sha256_and_byte_count(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "frame.png"
            path.write_bytes(b"frame")
            service = CaptureService(Path(directory), "/dev/video0", Mock())

            metadata = service.metadata(path, "still")

            self.assertEqual(
                metadata["sha256"],
                "9dff50df08c635815f4b19da10f756605a34a79a48d4ba48712782502975a70e",
            )
            self.assertEqual(metadata["bytes"], 5)
