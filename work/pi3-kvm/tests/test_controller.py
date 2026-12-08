from __future__ import annotations

import io
import runpy
import sqlite3
import threading
from contextlib import redirect_stderr
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from pi3_kvm.approval import ApprovalError, ApprovalStore
from pi3_kvm.context_observer import CAPTURE_TIMEOUT_SECONDS, ContextObserver
from pi3_kvm.controller_server import (
    Controller,
    ControllerError,
    _accept_connection,
    _connection_limiters,
    dispatch,
    handle_line,
    recover_startup,
)
from pi3_kvm.zero_client import (
    EMERGENCY_TIMEOUT_SECONDS,
    EXECUTE_TIMEOUT_SECONDS,
    STATUS_TIMEOUT_SECONDS,
    ZeroClient,
    ZeroClientError,
)


ACTIONS = [{"kind": "press", "keys": ["F2"]}]


class ControllerTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = ApprovalStore(
            Path(self.temp.name) / "approval.sqlite3", now=lambda: 1100
        )
        self.zero = Mock(spec=ZeroClient)
        self.zero.execute.return_value = {"ok": True, "result": {"executed": True}}
        self.zero.emergency_release.return_value = {
            "ok": True,
            "result": {"released": True},
        }
        self.zero.announce.side_effect = lambda summary: {
            "ok": True,
            "result": {"announced": summary},
        }
        self.zero.poll_local_approval.return_value = {
            "ok": True,
            "result": {"approval": None},
        }
        self.observer = Mock(spec=ContextObserver)
        self.observer.observe.return_value = {
            "media_sha256": "a" * 64,
            "state_generation": 7,
        }
        self.controller = Controller(
            self.store,
            self.zero,
            self.observer,
            now=lambda: 1100,
            id_start=lambda: 4821,
        )

    def tearDown(self):
        self.temp.cleanup()

    def create(self) -> dict[str, object]:
        return self.controller.create_plan(
            "a" * 64,
            7,
            ACTIONS,
            "进入启动菜单",
            "medium",
        )

    def test_create_plan_uses_four_digits_and_fixed_120_second_expiry(self):
        plan = self.create()

        self.assertEqual(plan["plan_id"], "4821")
        self.assertEqual(plan["created_at"], 1100)
        self.assertEqual(plan["expires_at"], 1220)
        self.assertEqual(plan["status"], "pending")
        self.zero.announce.assert_called_once_with(
            {
                "plan_id": "4821",
                "expires_at": 1220,
                "goal": "进入启动菜单",
                "risk": "medium",
            }
        )

    def test_announce_failure_rejects_plan_instead_of_leaving_it_approvable(self):
        self.zero.announce.side_effect = ZeroClientError("offline")

        with self.assertRaisesRegex(ControllerError, "offline"):
            self.create()

        self.assertEqual(self.store.get("4821")["status"], "rejected")

    def test_status_consumes_matching_local_approval_once(self):
        plan = self.create()
        self.zero.poll_local_approval.return_value = {
            "ok": True,
            "result": {
                "approval": {"plan_id": "4821", "approved_at": 1101}
            },
        }

        result = self.controller.status(str(plan["plan_id"]))

        self.assertEqual(result["status"], "approved")
        self.assertEqual(result["approved_by"], "local_key2")
        self.zero.poll_local_approval.assert_called_once_with()

    def test_mismatched_local_approval_is_consumed_but_not_applied(self):
        plan = self.create()
        self.zero.poll_local_approval.return_value = {
            "ok": True,
            "result": {
                "approval": {"plan_id": "9999", "approved_at": 1101}
            },
        }

        result = self.controller.status(str(plan["plan_id"]))

        self.assertEqual(result["status"], "pending")

    def test_status_for_old_plan_does_not_discard_newer_plan_approval(self):
        first = self.create()
        second = self.create()
        self.zero.poll_local_approval.return_value = {
            "ok": True,
            "result": {
                "approval": {"plan_id": str(second["plan_id"]), "approved_at": 1101}
            },
        }

        self.controller.status(str(first["plan_id"]))

        self.assertEqual(self.store.get(str(second["plan_id"]))["status"], "approved")

    def test_plan_id_scan_skips_existing_id(self):
        first = self.create()
        second = self.create()

        self.assertEqual(first["plan_id"], "4821")
        self.assertEqual(second["plan_id"], "4822")

    def test_plan_creation_stops_when_all_four_digit_ids_are_reserved(self):
        store = Mock(spec=ApprovalStore)
        store.exists.return_value = True
        controller = Controller(store, self.zero, now=lambda: 1100, id_start=lambda: 0)

        with self.assertRaisesRegex(ControllerError, "没有可用"):
            controller.create_plan("a" * 64, 7, ACTIONS, "进入启动菜单", "medium")

        self.assertEqual(store.exists.call_count, 10000)
        store.create.assert_not_called()

    def test_concurrent_plan_id_conflict_continues_to_next_id(self):
        store = Mock(spec=ApprovalStore)
        store.exists.side_effect = [False, True, False]
        store.create.side_effect = [
            ApprovalError("计划编号已存在"),
            {"plan_id": "4822", "status": "pending"},
        ]
        controller = Controller(store, self.zero, now=lambda: 1100, id_start=lambda: 4821)

        plan = controller.create_plan(
            "a" * 64, 7, ACTIONS, "进入启动菜单", "medium"
        )

        self.assertEqual(plan["plan_id"], "4822")
        self.assertEqual(store.create.call_count, 2)

    def test_source_is_allowlisted_for_approve_and_reject(self):
        plan = self.create()
        for source in ("feishu", "weixin", "local_key2", "repairctl"):
            with self.subTest(source=source):
                plan_id = plan["plan_id"] if source == "feishu" else self.create()["plan_id"]
                if source in {"feishu", "weixin"}:
                    result = self.controller.approve(str(plan_id), source)
                    self.assertEqual(result["approved_by"], source)
                else:
                    result = self.controller.reject(str(plan_id), source)
                    self.assertEqual(result["status"], "rejected")
        with self.assertRaisesRegex(ControllerError, "来源"):
            self.controller.approve(self.create()["plan_id"], "shell")

    def test_execute_claims_context_sends_protocol_plan_and_records_success(self):
        plan = self.create()
        self.controller.approve(str(plan["plan_id"]), "feishu")

        finished = self.controller.execute(str(plan["plan_id"]))

        self.observer.observe.assert_called_once_with()
        sent = self.zero.execute.call_args.args[0]
        self.assertEqual(
            set(sent),
            {
                "version",
                "plan_id",
                "created_at",
                "expires_at",
                "media_sha256",
                "state_generation",
                "actions",
            },
        )
        self.assertEqual(finished["status"], "executed")
        self.assertEqual(finished["result"], self.zero.execute.return_value)

    def test_changed_context_never_reaches_zero(self):
        plan = self.create()
        self.controller.approve(str(plan["plan_id"]), "feishu")
        self.observer.observe.return_value = {
            "media_sha256": "b" * 64,
            "state_generation": 7,
        }

        with self.assertRaises(ApprovalError):
            self.controller.execute(str(plan["plan_id"]))

        self.zero.execute.assert_not_called()

    def test_zero_failure_is_persisted_and_not_retried(self):
        plan = self.create()
        self.controller.approve(str(plan["plan_id"]), "feishu")
        self.zero.execute.side_effect = ZeroClientError("Zero offline")

        with self.assertRaisesRegex(ControllerError, "Zero offline"):
            self.controller.execute(str(plan["plan_id"]))

        failed = self.store.get(str(plan["plan_id"]))
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["result"], {"error": "Zero offline"})
        self.zero.execute.assert_called_once()
        self.zero.emergency_release.assert_called_once_with()

    def test_zero_failure_records_emergency_release_failure(self):
        plan = self.create()
        self.controller.approve(str(plan["plan_id"]), "feishu")
        self.zero.execute.side_effect = ZeroClientError("execute timeout")
        self.zero.emergency_release.side_effect = ZeroClientError("release timeout")

        with self.assertRaisesRegex(ControllerError, "execute timeout"):
            self.controller.execute(str(plan["plan_id"]))

        failed = self.store.get(str(plan["plan_id"]))
        self.assertEqual(
            failed["result"],
            {
                "error": "execute timeout",
                "emergency_error": "release timeout",
            },
        )

    def test_only_one_plan_can_cover_observe_claim_and_zero_execution(self):
        first = self.create()
        second = self.create()
        self.controller.approve(str(first["plan_id"]), "feishu")
        self.controller.approve(str(second["plan_id"]), "feishu")
        observe_started = threading.Event()
        allow_observe = threading.Event()
        errors = []

        def observe():
            observe_started.set()
            self.assertTrue(allow_observe.wait(1))
            return {"media_sha256": "a" * 64, "state_generation": 7}

        self.observer.observe.side_effect = observe

        def execute_first():
            try:
                self.controller.execute(str(first["plan_id"]))
            except Exception as error:
                errors.append(error)

        worker = threading.Thread(target=execute_first)
        worker.start()
        self.assertTrue(observe_started.wait(1))

        with self.assertRaisesRegex(ControllerError, "已有计划执行中"):
            self.controller.execute(str(second["plan_id"]))

        allow_observe.set()
        worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(self.observer.observe.call_count, 1)
        self.assertEqual(self.zero.execute.call_count, 1)

    def test_stop_is_not_blocked_by_active_plan_execution(self):
        plan = self.create()
        self.controller.approve(str(plan["plan_id"]), "feishu")
        observe_started = threading.Event()
        allow_observe = threading.Event()

        def observe():
            observe_started.set()
            self.assertTrue(allow_observe.wait(1))
            return {"media_sha256": "a" * 64, "state_generation": 7}

        self.observer.observe.side_effect = observe
        worker = threading.Thread(
            target=lambda: self.assertRaises(
                ApprovalError,
                self.controller.execute,
                str(plan["plan_id"]),
            )
        )
        worker.start()
        self.assertTrue(observe_started.wait(1))

        result = self.controller.stop()

        self.assertEqual(result["rejected_plans"], 1)
        self.zero.emergency_release.assert_called_once_with()
        allow_observe.set()
        worker.join(1)
        self.assertFalse(worker.is_alive())

    def test_stop_rejects_waiting_plans_even_if_zero_is_offline(self):
        first = self.create()
        second = self.create()
        self.controller.approve(str(second["plan_id"]), "feishu")
        self.zero.emergency_release.side_effect = ZeroClientError("Zero offline")

        with self.assertRaisesRegex(ControllerError, "Zero offline"):
            self.controller.stop()

        self.assertEqual(self.store.get(str(first["plan_id"]))["status"], "rejected")
        self.assertEqual(self.store.get(str(second["plan_id"]))["status"], "rejected")
        self.zero.emergency_release.assert_called_once()

    def test_stop_rejects_locally_before_contacting_zero(self):
        events = []
        store = Mock(spec=ApprovalStore)
        store.reject_all.side_effect = lambda source: events.append(
            ("reject", source)
        ) or 3
        zero = Mock(spec=ZeroClient)
        zero.emergency_release.side_effect = lambda: events.append("zero") or {
            "ok": True
        }
        controller = Controller(store, zero, self.observer)

        result = controller.stop()

        self.assertEqual(events, [("reject", "stop"), "zero"])
        self.assertEqual(result["rejected_plans"], 3)

    def test_stop_closes_planner_gate_until_trusted_controller_restart(self):
        self.controller.stop()

        with self.assertRaisesRegex(ControllerError, "急停"):
            self.controller.observe_context()
        with self.assertRaisesRegex(ControllerError, "急停"):
            self.controller.create_plan(
                "a" * 64, 7, ACTIONS, "进入启动菜单", "medium"
            )
        with self.assertRaisesRegex(ControllerError, "急停"):
            self.controller.execute("4821")


class ControllerProtocolTests(TestCase):
    def setUp(self):
        self.controller = Mock(spec=Controller)

    def test_dispatch_accepts_only_fixed_commands_and_fields(self):
        self.controller.status.return_value = {"status": "pending"}
        self.assertEqual(
            dispatch(self.controller, {"command": "status", "plan_id": "4821"}),
            {"status": "pending"},
        )
        self.controller.status.assert_called_once_with("4821")

        self.controller.execute.return_value = {"status": "executed"}
        self.assertEqual(
            dispatch(self.controller, {"command": "execute", "plan_id": "4821"}),
            {"status": "executed"},
        )
        self.controller.execute.assert_called_once_with("4821")

        for request in (
            {"command": "shell"},
            {"command": "status", "plan_id": "4821", "path": "/etc/shadow"},
            {"command": ["status"], "plan_id": "4821"},
            {
                "command": "execute",
                "plan_id": "4821",
                "current_media_sha256": "a" * 64,
                "current_state_generation": 7,
            },
        ):
            with self.subTest(request=request):
                with self.assertRaises(ValueError):
                    dispatch(self.controller, request)

    def test_request_line_is_one_bounded_json_object(self):
        self.controller.status.return_value = {"status": "pending"}
        good = handle_line(
            b'{"command":"status","plan_id":"4821"}\n', self.controller
        )
        self.assertTrue(good.endswith(b"\n"))
        self.assertEqual(good.count(b"\n"), 1)
        self.assertIn(b'"ok":true', good)

        for raw in (b"{}", b"[]\n", b"x" * 65536 + b"\n"):
            with self.subTest(length=len(raw)):
                self.assertIn(b'"ok":false', handle_line(raw, self.controller))

    def test_database_error_is_returned_as_structured_failure(self):
        self.controller.status.side_effect = sqlite3.OperationalError("disk full")

        response = handle_line(
            b'{"command":"status","plan_id":"4821"}\n', self.controller
        )

        self.assertIn(b'"ok":false', response)
        self.assertIn(b"disk full", response)

    def test_planning_and_approval_commands_are_isolated(self):
        with self.assertRaisesRegex(ValueError, "入口"):
            dispatch(
                self.controller,
                {"command": "approve", "plan_id": "4821"},
                role="planner",
            )
        with self.assertRaisesRegex(ValueError, "入口"):
            dispatch(
                self.controller,
                {
                    "command": "create_plan",
                    "media_sha256": "a" * 64,
                    "state_generation": 7,
                    "actions": ACTIONS,
                    "goal": "进入启动菜单",
                    "risk": "medium",
                },
                role="approver",
                approval_source="repairctl",
            )

        self.controller.approve.return_value = {"status": "approved"}
        result = dispatch(
            self.controller,
            {"command": "approve", "plan_id": "4821"},
            role="approver",
            approval_source="repairctl",
        )

        self.assertEqual(result, {"status": "approved"})
        self.controller.approve.assert_called_once_with("4821", "repairctl")
        with self.assertRaises(ValueError):
            dispatch(
                self.controller,
                {"command": "approve", "plan_id": "4821", "source": "feishu"},
                role="approver",
                approval_source="repairctl",
            )

    def test_planner_can_request_trusted_capture_context(self):
        self.controller.observe_context.return_value = {
            "kind": "still",
            "path": "/var/lib/pi3-kvm-capture/captures/a.png",
            "bytes": 123,
            "media_sha256": "a" * 64,
            "state_generation": 7,
        }

        result = dispatch(
            self.controller,
            {"command": "observe_context"},
            role="planner",
        )

        self.assertEqual(result["state_generation"], 7)
        self.controller.observe_context.assert_called_once_with()
        with self.assertRaisesRegex(ValueError, "入口"):
            dispatch(
                self.controller,
                {"command": "observe_context"},
                role="approver",
                approval_source="repairctl",
            )

    def test_emergency_entry_accepts_only_stop(self):
        self.controller.stop.return_value = {"rejected_plans": 2}

        result = dispatch(
            self.controller,
            {"command": "stop"},
            role="emergency",
        )

        self.assertEqual(result, {"rejected_plans": 2})
        self.controller.stop.assert_called_once_with()
        for request in (
            {"command": "status", "plan_id": "4821"},
            {"command": "approve", "plan_id": "4821"},
            {"command": "execute", "plan_id": "4821"},
        ):
            with self.subTest(request=request), self.assertRaisesRegex(
                ValueError, "入口"
            ):
                dispatch(self.controller, request, role="emergency")

class ControllerServiceTests(TestCase):
    def test_startup_rejects_stale_plans_before_zero_release(self):
        events = []
        store = Mock(spec=ApprovalStore)
        store.cleanup.side_effect = lambda: events.append("cleanup") or 4
        store.reject_all.side_effect = lambda source: events.append(
            ("reject", source)
        ) or 2
        zero = Mock(spec=ZeroClient)
        zero.emergency_release.side_effect = lambda: events.append("zero")

        rejected = recover_startup(store, zero)

        self.assertEqual(rejected, 2)
        self.assertEqual(
            events,
            ["cleanup", ("reject", "controller_restart"), "zero"],
        )

    def test_startup_continues_when_zero_is_offline(self):
        store = Mock(spec=ApprovalStore)
        store.reject_all.return_value = 1
        zero = Mock(spec=ZeroClient)
        zero.emergency_release.side_effect = ZeroClientError("offline")
        log = Mock()

        self.assertEqual(recover_startup(store, zero, log=log), 1)
        log.warning.assert_called_once()

    def test_saturated_connection_is_closed_without_thread(self):
        connection = Mock()
        server = Mock()
        server.accept.return_value = (connection, None)
        limiter = Mock()
        limiter.acquire.return_value = False
        thread_factory = Mock()

        accepted = _accept_connection(
            server,
            Mock(spec=Controller),
            "planner",
            None,
            limiter,
            thread_factory=thread_factory,
        )

        self.assertFalse(accepted)
        connection.close.assert_called_once_with()
        thread_factory.assert_not_called()

    def test_planner_saturation_does_not_consume_emergency_capacity(self):
        limiters = _connection_limiters()

        for _ in range(8):
            self.assertTrue(limiters["planner"].acquire(blocking=False))
        self.assertFalse(limiters["planner"].acquire(blocking=False))
        self.assertTrue(limiters["emergency"].acquire(blocking=False))


class ControllerAssetTests(TestCase):
    def test_repairctl_has_only_fixed_commands_and_socket(self):
        root = Path(__file__).resolve().parents[1]
        text = (root / "bin/repairctl").read_text(encoding="utf-8")
        for command in (
            "observe-context",
            "create-plan",
            "approve",
            "reject",
            "execute",
            "status",
            "stop",
        ):
            self.assertIn(command, text)
        self.assertIn('"/run/pi3-kvm-controller/control.sock"', text)
        self.assertIn('"/run/pi3-kvm-approval/approval.sock"', text)
        self.assertIn('"/run/pi3-kvm-emergency/stop.sock"', text)
        self.assertNotIn("--socket", text)
        self.assertNotIn("shell=True", text)

    def test_controller_unit_uses_fixed_identity_and_hardening(self):
        root = Path(__file__).resolve().parents[1]
        text = (root / "systemd/pi3-kvm-controller.service").read_text(
            encoding="utf-8"
        )
        self.assertIn("StateDirectory=pi3-kvm", text)
        self.assertIn(
            "RuntimeDirectory=pi3-kvm-controller pi3-kvm-approval pi3-kvm-emergency",
            text,
        )
        self.assertIn("Group=pi3-kvm-planner", text)
        self.assertIn(
            "SupplementaryGroups=pi3-kvm-approver pi3-kvm-media pi3-kvm-emergency",
            text,
        )
        source = (root / "src/pi3_kvm/controller_server.py").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            '(emergency_path, "pi3-kvm-emergency", "emergency", None)',
            source,
        )
        self.assertIn("Wants=network-online.target time-sync.target", text)
        self.assertIn("After=network-online.target time-sync.target", text)
        self.assertIn("NoNewPrivileges=yes", text)
        self.assertIn("ProtectHome=yes", text)
        self.assertIn("/var/lib/pi3-kvm/keys/zero_executor", text)

    def test_controller_accept_loop_dispatches_connections_concurrently(self):
        root = Path(__file__).resolve().parents[1]
        text = (root / "src/pi3_kvm/controller_server.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("threading.Thread", text)
        self.assertIn('"planner": threading.BoundedSemaphore(8)', text)
        self.assertIn('"approver": threading.BoundedSemaphore(8)', text)
        self.assertIn('"emergency": threading.BoundedSemaphore(2)', text)

class RepairctlArgumentTests(TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.module = runpy.run_path(str(root / "bin/repairctl"), run_name="repairctl_test")

    def test_create_plan_builds_typed_request(self):
        args = self.module["parser"]().parse_args(
            [
                "create-plan",
                "a" * 64,
                "7",
                "进入启动菜单",
                "medium",
                '[{"kind":"press","keys":["F2"]}]',
            ]
        )

        request = self.module["build_request"](args)

        self.assertEqual(request["command"], "create_plan")
        self.assertEqual(request["state_generation"], 7)
        self.assertEqual(request["actions"], ACTIONS)
        self.assertEqual(request["goal"], "进入启动菜单")
        self.assertEqual(request["risk"], "medium")

    def test_observe_context_uses_planner_socket_and_fixed_empty_request(self):
        args = self.module["parser"]().parse_args(["observe-context"])

        self.assertEqual(
            self.module["build_request"](args),
            {"command": "observe_context"},
        )
        self.assertEqual(
            self.module["socket_path"](args),
            "/run/pi3-kvm-controller/control.sock",
        )

    def test_invalid_source_and_socket_override_are_rejected_by_parser(self):
        parser = self.module["parser"]()
        for argv in (
            ["status", "4821", "--socket", "/tmp/evil.sock"],
        ):
            with self.subTest(argv=argv), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    parser.parse_args(argv)

    def test_approval_request_has_no_caller_supplied_source(self):
        parser = self.module["parser"]()
        args = parser.parse_args(["approve", "4821"])

        self.assertEqual(
            self.module["build_request"](args),
            {"command": "approve", "plan_id": "4821"},
        )
        self.assertEqual(
            self.module["socket_path"](args),
            "/run/pi3-kvm-approval/approval.sock",
        )
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                parser.parse_args(["approve", "4821", "feishu"])

    def test_stop_uses_reserved_emergency_socket(self):
        args = self.module["parser"]().parse_args(["stop"])

        self.assertEqual(
            self.module["socket_path"](args),
            "/run/pi3-kvm-emergency/stop.sock",
        )

    def test_invalid_actions_json_is_rejected_before_socket_access(self):
        args = self.module["parser"]().parse_args(
            ["create-plan", "a" * 64, "7", "进入启动菜单", "medium", "not-json"]
        )

        with self.assertRaisesRegex(ValueError, "actions_json"):
            self.module["build_request"](args)

    def test_execute_request_accepts_only_plan_id(self):
        parser = self.module["parser"]()
        args = parser.parse_args(["execute", "4821"])

        self.assertEqual(
            self.module["build_request"](args),
            {"command": "execute", "plan_id": "4821"},
        )

        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                parser.parse_args(["execute", "4821", "a" * 64, "7"])

    def test_client_timeout_exceeds_complete_failure_and_release_chain(self):
        worst_case = (
            2 * STATUS_TIMEOUT_SECONDS
            + CAPTURE_TIMEOUT_SECONDS
            + EXECUTE_TIMEOUT_SECONDS
            + EMERGENCY_TIMEOUT_SECONDS
        )

        self.assertGreater(self.module["CLIENT_TIMEOUT_SECONDS"], worst_case)
