from unittest import TestCase
import inspect
from pathlib import Path
import tempfile
from unittest.mock import MagicMock, Mock

from pi3_kvm.repair_loop import (
    CaptureCommandClient,
    ControllerCommandClient,
    RepairLoop,
    RepairLoopError,
    _handle_loop_connection,
    dispatch_loop_request,
    handle_loop_line,
    load_configuration,
    perceptual_hash,
    serve_loop,
)


def valid_analysis(actions=None):
    return {
        "page_type": "bios",
        "visible_text": ["Boot"],
        "focus": "Boot",
        "confidence": 0.9,
        "goal": "移动焦点",
        "expected_change": "焦点移动",
        "risk": "low",
        "actions": actions
        if actions is not None
        else [{"kind": "press", "keys": ["DOWN"]}],
    }


def trusted_context(
    path: str,
    digest: str,
    generation: int = 19,
    content_digest: str | None = None,
):
    return {
        "kind": "still",
        "path": path,
        "bytes": 123,
        "media_sha256": digest,
        "content_sha256": content_digest or digest,
        "state_generation": generation,
    }


class RepairLoopTests(TestCase):
    def test_perceptual_hash_uses_bounded_grayscale_frame(self):
        run = Mock(return_value=Mock(returncode=0, stdout=bytes(range(64)), stderr=b""))

        digest = perceptual_hash(Path("frame.png"), run)

        argv = run.call_args.args[0]
        self.assertIn("scale=8:8,format=gray", argv)
        self.assertEqual(len(digest), 16)

    def test_no_signal_never_requests_model(self):
        capture = Mock(status=Mock(return_value={"signal": False}))
        vision = Mock()

        result = RepairLoop(capture, vision, Mock()).observe_once()

        self.assertEqual(result, "no_signal")
        vision.analyze.assert_not_called()

    def test_stable_frames_create_bound_plan_and_wait_for_approval(self):
        capture = Mock(status=Mock(return_value={"signal": True}))
        vision = Mock(analyze=Mock(return_value=valid_analysis()))
        controller = Mock(
            observe_context=Mock(
                side_effect=[
                    trusted_context(
                        "/var/lib/pi3-kvm-capture/captures/a.png",
                        "a" * 64,
                        content_digest="c" * 64,
                    ),
                    trusted_context(
                        "/var/lib/pi3-kvm-capture/captures/b.png",
                        "b" * 64,
                        content_digest="d" * 64,
                    ),
                ]
            ),
            create_plan=Mock(return_value={"plan_id": "4821", "state": "pending"}),
        )
        media_encoder = Mock(return_value="data:image/png;base64,AAAA")
        loop = RepairLoop(
            capture,
            vision,
            controller,
            prompt="analyze",
            bound_media_encoder=media_encoder,
            frame_hash=lambda _path: "same-frame",
        )

        result = loop.observe_once()

        self.assertEqual(result["plan_id"], "4821")
        self.assertEqual(loop.state, "awaiting_approval")
        self.assertEqual(loop.pending_plan_id, "4821")
        self.assertEqual(controller.observe_context.call_count, 2)
        media_encoder.assert_called_once_with(
            Path("/var/lib/pi3-kvm-capture/captures/b.png"),
            "d" * 64,
        )
        controller.create_plan.assert_called_once_with(
            "b" * 64,
            19,
            [{"kind": "press", "keys": ["DOWN"]}],
            "移动焦点",
            "low",
        )

    def test_generation_change_prevents_plan_creation(self):
        capture = Mock(status=Mock(return_value={"signal": True}))
        controller = Mock(
            observe_context=Mock(
                side_effect=[
                    trusted_context("/var/lib/pi3-kvm-capture/captures/a.png", "a" * 64, 19),
                    trusted_context("/var/lib/pi3-kvm-capture/captures/b.png", "b" * 64, 20),
                ]
            )
        )
        loop = RepairLoop(
            capture,
            Mock(analyze=Mock(return_value=valid_analysis())),
            controller,
            bound_media_encoder=lambda _path, _digest: "data:image/png;base64,AAAA",
            frame_hash=lambda _path: "same-frame",
        )

        self.assertEqual(loop.observe_once(), "state_changed")
        controller.create_plan.assert_not_called()

    def test_changing_frames_use_short_clip_for_diagnosis_without_plan(self):
        capture = Mock(
            status=Mock(return_value={"signal": True}),
            capture_clip=Mock(return_value={"path": "/clips/c.mp4"}),
        )
        vision = Mock(analyze=Mock(return_value=valid_analysis()))
        controller = Mock(
            observe_context=Mock(
                side_effect=[
                    trusted_context("/var/lib/pi3-kvm-capture/captures/a.png", "a" * 64),
                    trusted_context("/var/lib/pi3-kvm-capture/captures/b.png", "b" * 64),
                ]
            )
        )
        loop = RepairLoop(
            capture,
            vision,
            controller,
            media_encoder=lambda path: f"encoded:{path}",
            frame_hash=Mock(side_effect=["first", "second"]),
            clip_encoder=lambda path: f"gif:{path}",
        )

        result = loop.observe_once()

        self.assertEqual(result, "changing")
        capture.capture_clip.assert_called_once_with(3)
        vision.analyze.assert_called_once_with(
            loop.prompt,
            f"gif:{Path('/clips/c.mp4')}",
        )
        controller.create_plan.assert_not_called()
        self.assertEqual(loop.state, "idle")
        self.assertEqual(loop.last_analysis["actions"], [])

    def test_five_second_observation_is_diagnostic_only(self):
        capture = Mock(
            status=Mock(return_value={"signal": True}),
            capture_clip=Mock(return_value={"path": "/clips/c.mp4"}),
        )
        vision = Mock(analyze=Mock(return_value=valid_analysis()))
        controller = Mock()
        loop = RepairLoop(
            capture,
            vision,
            controller,
            clip_encoder=lambda path: f"gif:{path}",
        )

        result = loop.observe_dynamic(5)

        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["analysis"]["actions"], [])
        controller.create_plan.assert_not_called()
        capture.capture_clip.assert_called_once_with(5)

    def test_only_pending_plan_can_enter_verification(self):
        controller = Mock(execute=Mock(return_value={"state": "executed"}))
        loop = RepairLoop(Mock(), Mock(), controller)
        loop.state = "awaiting_approval"
        loop.pending_plan_id = "4821"

        result = loop.execute_approved("4821")

        self.assertEqual(result, {"state": "executed"})
        self.assertEqual(loop.state, "verifying")
        with self.assertRaisesRegex(RepairLoopError, "等待批准"):
            loop.execute_approved("9999")

    def test_pending_approval_is_polled_without_execution(self):
        controller = Mock(
            status=Mock(return_value={"plan_id": "4821", "state": "pending"})
        )
        loop = RepairLoop(Mock(), Mock(), controller)
        loop.state = "awaiting_approval"
        loop.pending_plan_id = "4821"

        self.assertEqual(loop.poll_pending(), "waiting")
        controller.execute.assert_not_called()

    def test_approved_plan_executes_once_and_is_immediately_verified(self):
        capture = Mock(
            status=Mock(return_value={"signal": True}),
            capture_still=Mock(
                return_value={"path": "/frames/after.png", "sha256": "c" * 64}
            ),
        )
        vision = Mock(
            verify=Mock(
                return_value={"achieved": True, "confidence": 0.9, "evidence": []}
            )
        )
        controller = Mock(
            status=Mock(return_value={"plan_id": "4821", "state": "approved"}),
            execute=Mock(return_value={"plan_id": "4821", "state": "executed"}),
        )
        loop = RepairLoop(
            capture,
            vision,
            controller,
            media_encoder=lambda _path: "encoded-frame",
            frame_hash=lambda _path: "after-frame",
        )
        loop.state = "awaiting_approval"
        loop.pending_plan_id = "4821"
        loop.baseline_frame_hash = "before-frame"
        loop.expected_change = "焦点移动"

        self.assertEqual(loop.poll_pending(), "verified")
        controller.execute.assert_called_once_with("4821")
        self.assertEqual(loop.state, "idle")

    def test_terminal_unexecuted_plan_returns_loop_to_idle(self):
        for state in ("rejected", "expired", "failed"):
            with self.subTest(state=state):
                controller = Mock(
                    status=Mock(return_value={"plan_id": "4821", "state": state})
                )
                loop = RepairLoop(Mock(), Mock(), controller)
                loop.state = "awaiting_approval"
                loop.pending_plan_id = "4821"

                self.assertEqual(loop.poll_pending(), state)
                self.assertEqual(loop.state, "idle")
                self.assertIsNone(loop.pending_plan_id)

    def test_verification_requires_changed_frame_and_confident_model_result(self):
        capture = Mock(
            status=Mock(return_value={"signal": True}),
            capture_still=Mock(
                return_value={"path": "/frames/after.png", "sha256": "c" * 64}
            ),
        )
        vision = Mock(
            verify=Mock(
                return_value={
                    "achieved": True,
                    "confidence": 0.91,
                    "evidence": ["焦点已移动"],
                }
            )
        )
        loop = RepairLoop(
            capture,
            vision,
            Mock(),
            media_encoder=lambda path: f"encoded:{path}",
            frame_hash=lambda _path: "after-frame",
        )
        loop.state = "verifying"
        loop.baseline_frame_hash = "before-frame"
        loop.expected_change = "焦点移动"

        result = loop.verify_once()

        self.assertEqual(result, "verified")
        vision.verify.assert_called_once_with(
            "焦点移动",
            f"encoded:{Path('/frames/after.png')}",
        )
        self.assertEqual(loop.state, "idle")

    def test_unchanged_frame_does_not_call_verification_model(self):
        capture = Mock(
            status=Mock(return_value={"signal": True}),
            capture_still=Mock(
                return_value={"path": "/frames/after.png", "sha256": "c" * 64}
            ),
        )
        vision = Mock()
        loop = RepairLoop(
            capture,
            vision,
            Mock(),
            frame_hash=lambda _path: "same-frame",
        )
        loop.state = "verifying"
        loop.baseline_frame_hash = "same-frame"
        loop.expected_change = "焦点移动"

        self.assertEqual(loop.verify_once(), "retry")
        vision.verify.assert_not_called()

    def test_three_unchanged_results_stop_loop(self):
        loop = RepairLoop(Mock(), Mock(), Mock())

        self.assertEqual(loop.record_verification(False), "retry")
        self.assertEqual(loop.record_verification(False), "retry")
        self.assertEqual(loop.record_verification(False), "stopped")
        self.assertTrue(loop.stopped)

    def test_verification_exception_counts_failure_and_survives_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "state.json"
            capture = Mock(
                status=Mock(return_value={"signal": True}),
                capture_still=Mock(
                    return_value={"path": "/frames/after.png", "sha256": "c" * 64}
                ),
            )
            loop = RepairLoop(
                capture,
                Mock(verify=Mock(side_effect=TimeoutError("timeout"))),
                Mock(),
                state_path=state_path,
                media_encoder=lambda _path: "encoded-frame",
                frame_hash=lambda _path: "changed-frame",
            )
            loop.state = "verifying"
            loop.baseline_frame_hash = "before-frame"
            loop.expected_change = "焦点移动"

            self.assertEqual(loop.verify_once(), "retry")
            self.assertEqual(loop.verification_failures, 1)

            restarted = RepairLoop(Mock(), Mock(), Mock(), state_path=state_path)
            self.assertEqual(restarted.verification_failures, 1)
            self.assertFalse(restarted.stopped)

    def test_restart_counts_interrupted_post_execution_verification(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "state.json"
            loop = RepairLoop(
                Mock(),
                Mock(),
                Mock(execute=Mock(return_value={"state": "executed"})),
                state_path=state_path,
            )
            loop.state = "awaiting_approval"
            loop.pending_plan_id = "4821"

            loop.execute_approved("4821")

            restarted = RepairLoop(Mock(), Mock(), Mock(), state_path=state_path)
            self.assertEqual(restarted.verification_failures, 1)
            self.assertFalse(restarted.stopped)

    def test_execution_never_starts_when_pending_verification_cannot_persist(self):
        with tempfile.TemporaryDirectory() as directory:
            blocker = Path(directory) / "not-a-directory"
            blocker.write_text("x", encoding="utf-8")
            controller = Mock(execute=Mock(return_value={"state": "executed"}))
            loop = RepairLoop(Mock(), Mock(), controller)
            loop.state_path = blocker / "state.json"
            loop.state = "awaiting_approval"
            loop.pending_plan_id = "4821"

            with self.assertLogs(level="ERROR"), self.assertRaisesRegex(
                RepairLoopError, "持久化"
            ):
                loop.execute_approved("4821")

            self.assertTrue(loop.stopped)
            controller.execute.assert_not_called()

    def test_trusted_context_rejects_paths_outside_capture_state_directory(self):
        with self.assertRaisesRegex(RepairLoopError, "上下文"):
            RepairLoop._context_still(
                trusted_context("/var/lib/pi3-kvm/keys/zero_executor", "a" * 64)
            )


class CommandClientTests(TestCase):
    @staticmethod
    def response(result):
        import json

        return Mock(
            returncode=0,
            stdout=json.dumps({"ok": True, "result": result}),
            stderr="",
        )

    def test_capture_client_uses_only_fixed_commands(self):
        run = Mock(
            side_effect=[
                self.response({"signal": False}),
                self.response({"path": "/capture/a.png", "sha256": "a" * 64}),
                self.response({"path": "/capture/c.mp4", "sha256": "b" * 64}),
            ]
        )
        client = CaptureCommandClient(run)

        client.status()
        client.capture_still()
        client.capture_clip(3)

        self.assertEqual(
            [item.args[0] for item in run.call_args_list],
            [
                ["/usr/local/bin/capturectl", "status"],
                ["/usr/local/bin/capturectl", "still"],
                ["/usr/local/bin/capturectl", "clip", "3"],
            ],
        )
        with self.assertRaises(RepairLoopError):
            client.capture_clip(4)

    def test_controller_client_builds_fixed_plan_and_execution_commands(self):
        run = Mock(
            side_effect=[
                self.response({"plan_id": "4821"}),
                self.response({"plan_id": "4821", "state": "approved"}),
                self.response({"plan_id": "4821", "state": "executed"}),
                self.response({"rejected_plans": 0}),
            ]
        )
        client = ControllerCommandClient(run)
        actions = [{"kind": "press", "keys": ["F2"]}]

        client.create_plan("a" * 64, 19, actions, "进入启动菜单", "medium")
        client.status("4821")
        client.execute("4821")
        client.stop()

        argv = [item.args[0] for item in run.call_args_list]
        self.assertEqual(
            argv[0],
            [
                "/usr/local/bin/repairctl",
                "create-plan",
                "a" * 64,
                "19",
                "进入启动菜单",
                "medium",
                '[{"kind":"press","keys":["F2"]}]',
            ],
        )
        self.assertEqual(argv[1:], [
            ["/usr/local/bin/repairctl", "status", "4821"],
            ["/usr/local/bin/repairctl", "execute", "4821"],
            ["/usr/local/bin/repairctl", "stop"],
        ])

    def test_controller_client_gets_context_only_through_fixed_planner_command(self):
        run = Mock(
            return_value=self.response(
                trusted_context(
                    "/var/lib/pi3-kvm-capture/captures/a.png",
                    "a" * 64,
                )
            )
        )

        result = ControllerCommandClient(run).observe_context()

        self.assertEqual(result["state_generation"], 19)
        self.assertEqual(
            run.call_args.args[0],
            ["/usr/local/bin/repairctl", "observe-context"],
        )

    def test_command_client_rejects_failed_or_malformed_responses(self):
        failed = Mock(returncode=1, stdout='{"ok":false,"error":"denied"}', stderr="")
        malformed = Mock(returncode=0, stdout='{"ok":true}', stderr="")
        for completed in (failed, malformed):
            with self.subTest(completed=completed):
                client = CaptureCommandClient(Mock(return_value=completed))
                with self.assertRaises(RepairLoopError):
                    client.status()


class RepairLoopProtocolTests(TestCase):
    def test_dispatch_accepts_only_fixed_commands_and_exact_fields(self):
        loop = Mock(
            snapshot=Mock(return_value={"state": "idle"}),
            screenshot=Mock(return_value={"path": "/capture/a.png"}),
            observe_once=Mock(return_value="no_signal"),
            observe_dynamic=Mock(return_value={"status": "observed"}),
            operation_lock=Mock(
                acquire=Mock(return_value=True),
                release=Mock(),
            ),
        )

        self.assertEqual(
            dispatch_loop_request(loop, {"command": "status"}),
            {"state": "idle"},
        )
        dispatch_loop_request(loop, {"command": "screenshot"})
        dispatch_loop_request(loop, {"command": "observe"})
        dispatch_loop_request(loop, {"command": "observe_5s"})
        with self.assertRaises(ValueError):
            dispatch_loop_request(loop, {"command": "stop"})
        loop.observe_dynamic.assert_called_once_with(5)
        self.assertEqual(loop.operation_lock.release.call_count, 3)
        with self.assertRaises(ValueError):
            dispatch_loop_request(loop, {"command": "status", "path": "/tmp/x"})
        with self.assertRaises(ValueError):
            dispatch_loop_request(loop, {"command": "shell"})

    def test_request_line_is_bounded_single_json_object(self):
        loop = Mock(snapshot=Mock(return_value={"state": "idle"}))

        response = handle_loop_line(b'{"command":"status"}\n', loop)

        self.assertEqual(
            response,
            b'{"ok":true,"result":{"state":"idle"}}\n',
        )
        for raw in (b"[]\n", b'{"command":"status"}', b"x" * 65537 + b"\n"):
            with self.subTest(raw=raw[:30]):
                self.assertIn(b'"ok":false', handle_loop_line(raw, loop))

    def test_repair_loop_service_is_local_and_hardened(self):
        root = Path(__file__).resolve().parents[1]
        text = (root / "systemd/pi3-kvm-repair-loop.service").read_text(
            encoding="utf-8"
        )

        self.assertIn("User=pi3-kvm-agent", text)
        self.assertIn("Group=pi3-kvm-hermes", text)
        self.assertIn(
            "SupplementaryGroups=pi3-kvm-planner pi3-kvm-media pi3-kvm-emergency",
            text,
        )
        self.assertIn("DevicePolicy=closed", text)
        self.assertIn("ExecStopPost=-/usr/local/bin/repairctl stop", text)
        self.assertIn("EnvironmentFile=/etc/pi3-kvm/deepseek.env", text)
        self.assertIn("NoNewPrivileges=yes", text)
        self.assertIn("ProtectSystem=strict", text)
        self.assertIn("RuntimeDirectory=pi3-kvm-repair", text)
        self.assertIn("StateDirectory=pi3-kvm-repair", text)
        self.assertNotIn("0.0.0.0", text)
        source = (root / "src/pi3_kvm/repair_loop.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("zero_executor", source)
        self.assertNotIn("ZeroClient", source)

    def test_configuration_requires_key_and_nonempty_fixed_prompt(self):
        with self.assertRaisesRegex(RepairLoopError, "DEEPSEEK_API_KEY"):
            load_configuration({}, lambda _path: "prompt")
        with self.assertRaisesRegex(RepairLoopError, "提示词"):
            load_configuration(
                {"DEEPSEEK_API_KEY": "secret"},
                lambda _path: "   ",
            )

        key, prompt = load_configuration(
            {"DEEPSEEK_API_KEY": "secret"},
            lambda path: (
                "prompt"
                if path.as_posix() == "/etc/pi3-kvm/analysis-prompt.txt"
                else ""
            ),
        )

        self.assertEqual((key, prompt), ("secret", "prompt"))

    def test_connection_handler_reads_one_bounded_line(self):
        reader = Mock()
        reader.readline.return_value = b'{"command":"status"}\n'
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.makefile.return_value.__enter__.return_value = reader
        loop = Mock(snapshot=Mock(return_value={"state": "idle"}))

        _handle_loop_connection(connection, loop)

        connection.settimeout.assert_called_once_with(5)
        reader.readline.assert_called_once_with(65537)
        connection.sendall.assert_called_once_with(
            b'{"ok":true,"result":{"state":"idle"}}\n'
        )

    def test_server_uses_only_unix_socket(self):
        source = inspect.getsource(serve_loop)

        self.assertIn("socket.AF_UNIX", source)
        self.assertNotIn("socket.AF_INET", source)
        self.assertIn("_poll_pending_forever", source)
        self.assertIn("_accept_loop_connection", source)

    def test_status_does_not_wait_for_the_operation_lock(self):
        loop = Mock(
            snapshot=Mock(return_value={"state": "executing"}),
            operation_lock=Mock(acquire=Mock(return_value=False)),
        )

        self.assertEqual(
            dispatch_loop_request(loop, {"command": "status"}),
            {"state": "executing"},
        )
        loop.operation_lock.acquire.assert_not_called()
        with self.assertRaisesRegex(RepairLoopError, "忙"):
            dispatch_loop_request(loop, {"command": "observe"})

    def test_successful_verification_resets_failure_count(self):
        loop = RepairLoop(Mock(), Mock(), Mock())
        loop.record_verification(False)

        self.assertEqual(loop.record_verification(True), "verified")
        self.assertEqual(loop.verification_failures, 0)
        self.assertEqual(loop.state, "idle")

    def test_loop_socket_never_claims_to_be_the_emergency_stop_path(self):
        loop = RepairLoop(Mock(), Mock(), Mock())

        with self.assertRaises(ValueError):
            dispatch_loop_request(loop, {"command": "stop"})

    def test_plan_status_is_read_through_the_loop_broker(self):
        loop = Mock(
            plan_status=Mock(
                return_value={"plan_id": "4821", "status": "pending"}
            )
        )

        result = dispatch_loop_request(
            loop,
            {"command": "plan_status", "plan_id": "4821"},
        )

        self.assertEqual(result, {"plan_id": "4821", "status": "pending"})
        loop.plan_status.assert_called_once_with("4821")
        with self.assertRaises(ValueError):
            dispatch_loop_request(
                loop,
                {"command": "plan_status", "plan_id": "48;21"},
            )
