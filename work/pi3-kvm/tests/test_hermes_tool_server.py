from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from pi3_kvm.hermes_tool_server import (
    MAX_IMAGE_BYTES,
    RepairToolError,
    RepairTools,
    Screenshot,
)


class RepairToolsTests(TestCase):
    @staticmethod
    def completed(result: object, returncode: int = 0):
        return Mock(
            returncode=returncode,
            stdout=(
                json.dumps(
                    {"ok": returncode == 0, "result": result}
                    if returncode == 0
                    else {"ok": False, "error": str(result)},
                    separators=(",", ":"),
                ).encode("utf-8")
                + b"\n"
            ),
            stderr=b"",
        )

    def test_methods_use_only_fixed_repair_tool_argv(self):
        run = Mock(
            side_effect=[
                self.completed({"state": "idle"}),
                self.completed({"state": "idle"}),
                self.completed({"state": "idle"}),
                self.completed({"plan_id": "4821", "status": "pending"}),
                self.completed({"released": True}),
            ]
        )
        tools = RepairTools(run=run)

        tools.status()
        tools.observe(False)
        tools.observe(True)
        tools.plan_status("4821")
        tools.stop()

        self.assertEqual(
            [call.args[0] for call in run.call_args_list],
            [
                ["/usr/local/bin/repair-tool", "status"],
                ["/usr/local/bin/repair-tool", "observe"],
                ["/usr/local/bin/repair-tool", "observe-5s"],
                ["/usr/local/bin/repair-tool", "plan-status", "4821"],
                ["/usr/local/bin/repair-tool", "stop"],
            ],
        )
        for call in run.call_args_list:
            self.assertFalse(call.kwargs["shell"])

    def test_plan_id_and_dynamic_flag_are_strict(self):
        tools = RepairTools(run=Mock())

        for plan_id in ("48;1", "12345", "１２３４", 4821):
            with self.subTest(plan_id=plan_id), self.assertRaises(RepairToolError):
                tools.plan_status(plan_id)  # type: ignore[arg-type]
        with self.assertRaises(RepairToolError):
            tools.observe(1)  # type: ignore[arg-type]

    def test_response_is_one_exact_bounded_envelope(self):
        invalid = (
            b'{"ok":true}\n',
            b'{"ok":true,"result":{},"extra":1}\n',
            b'{"ok":false,"error":""}\n',
            b'{"ok":true,"result":{}}\n{}\n',
            b"x" * 65537 + b"\n",
        )
        for response in invalid:
            completed = Mock(returncode=0, stdout=response, stderr=b"")
            with self.subTest(response=response[:40]), self.assertRaises(
                RepairToolError
            ):
                RepairTools(run=Mock(return_value=completed)).status()

    def test_pretty_printed_single_json_envelope_is_accepted(self):
        completed = Mock(
            returncode=0,
            stdout=(
                json.dumps(
                    {"ok": True, "result": {"state": "idle"}},
                    indent=2,
                ).encode("utf-8")
                + b"\n"
            ),
            stderr=b"",
        )

        self.assertEqual(
            RepairTools(run=Mock(return_value=completed)).status(),
            {"state": "idle"},
        )

    def test_nonzero_or_timeout_is_a_structured_failure(self):
        tools = RepairTools(run=Mock(return_value=self.completed("denied", 1)))
        with self.assertRaisesRegex(RepairToolError, "denied"):
            tools.status()

        tools = RepairTools(
            run=Mock(side_effect=subprocess.TimeoutExpired(["repair-tool"], 5))
        )
        with self.assertRaisesRegex(RepairToolError, "超时"):
            tools.status()

    def test_screenshot_is_rehashed_and_returned_as_bounded_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "frame.png"
            data = b"\x89PNG\r\n\x1a\nimage"
            path.write_bytes(data)
            result = {
                "kind": "still",
                "path": str(path),
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
            }
            tools = RepairTools(
                run=Mock(return_value=self.completed(result)),
                capture_root=root,
            )

            screenshot = tools.screenshot()

            self.assertEqual(
                screenshot,
                Screenshot(metadata=result, data=data, format="png"),
            )

    def test_screenshot_rejects_escape_hash_change_nonfile_and_oversize(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / "captures"
            root.mkdir()
            outside = base / "outside.png"
            outside.write_bytes(b"outside")

            def invoke(path: Path, size: int, digest: str):
                result = {
                    "kind": "still",
                    "path": str(path),
                    "sha256": digest,
                    "bytes": size,
                }
                return RepairTools(
                    run=Mock(return_value=self.completed(result)),
                    capture_root=root,
                ).screenshot()

            with self.assertRaises(RepairToolError):
                invoke(outside, 7, hashlib.sha256(b"outside").hexdigest())

            changed = root / "changed.png"
            changed.write_bytes(b"new")
            with self.assertRaises(RepairToolError):
                invoke(changed, 3, hashlib.sha256(b"old").hexdigest())

            folder = root / "folder.png"
            folder.mkdir()
            with self.assertRaises(RepairToolError):
                invoke(folder, 1, "a" * 64)

            large = root / "large.png"
            large.write_bytes(b"x" * (MAX_IMAGE_BYTES + 1))
            with self.assertRaises(RepairToolError):
                invoke(
                    large,
                    MAX_IMAGE_BYTES + 1,
                    hashlib.sha256(large.read_bytes()).hexdigest(),
                )

    def test_no_signal_screenshot_does_not_read_a_file(self):
        tools = RepairTools(run=Mock(return_value=self.completed("no_signal")))

        self.assertEqual(tools.screenshot(), "no_signal")
