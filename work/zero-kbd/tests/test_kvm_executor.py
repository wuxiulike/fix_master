from __future__ import annotations

import json
import kvm_executor
import subprocess
import tempfile
import socket
import sqlite3
import threading
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import Mock, call, patch

from kvm_executor import (
    ExecutedPlanStore,
    ExecutionError,
    Executor,
    _remove_server_socket,
    _remove_stale_socket,
    announce_plan,
    consume_local_approval,
    dispatch,
    handle_line,
    update_peer_status,
)


VALID = {
    "version": 1,
    "plan_id": "4821",
    "created_at": 1000,
    "expires_at": 1120,
    "media_sha256": "a" * 64,
    "state_generation": 7,
    "actions": [{"kind": "press", "keys": ["F2"]}],
}

SUMMARY = {
    "plan_id": "4821",
    "expires_at": 1220,
    "goal": "进入启动菜单",
    "risk": "medium",
}


class LocalApprovalSyncTests(TestCase):
    def test_announce_is_bounded_atomic_and_rejects_expired_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pending = root / "pending-plan.json"
            approval = root / "local-approval.json"

            result = announce_plan(
                SUMMARY,
                pending_path=pending,
                approval_path=approval,
                now=lambda: 1100,
            )

            self.assertEqual(result, SUMMARY)
            self.assertEqual(json.loads(pending.read_text(encoding="utf-8")), SUMMARY)
            self.assertEqual(list(root.glob(".pending-plan.json.*")), [])
            with self.assertRaisesRegex(ValueError, "过期"):
                announce_plan(
                    {**SUMMARY, "expires_at": 1100},
                    pending_path=pending,
                    approval_path=approval,
                    now=lambda: 1100,
                )

    def test_new_plan_invalidates_old_unconsumed_approval(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pending = root / "pending-plan.json"
            approval = root / "local-approval.json"
            approval.write_text(
                json.dumps({"plan_id": "4821", "approved_at": 1101}),
                encoding="utf-8",
            )

            announce_plan(
                {**SUMMARY, "plan_id": "4822"},
                pending_path=pending,
                approval_path=approval,
                now=lambda: 1100,
            )

            self.assertFalse(approval.exists())

    def test_local_approval_is_consumed_exactly_once(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pending = root / "pending-plan.json"
            approval = root / "local-approval.json"
            consumed = root / "consumed-local-approval.json"
            pending.write_text(json.dumps(SUMMARY), encoding="utf-8")
            approval.write_text(
                json.dumps({"plan_id": "4821", "approved_at": 1101}),
                encoding="utf-8",
            )

            first = consume_local_approval(approval, consumed, pending)
            second = consume_local_approval(approval, consumed, pending)

            self.assertEqual(first, {"plan_id": "4821", "approved_at": 1101})
            self.assertIsNone(second)
            self.assertFalse(pending.exists())
            self.assertTrue(consumed.exists())

    def test_local_approval_for_replaced_plan_is_discarded(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pending = root / "pending-plan.json"
            approval = root / "local-approval.json"
            consumed = root / "consumed-local-approval.json"
            pending.write_text(
                json.dumps({**SUMMARY, "plan_id": "4822"}), encoding="utf-8"
            )
            approval.write_text(
                json.dumps({"plan_id": "4821", "approved_at": 1101}),
                encoding="utf-8",
            )

            result = consume_local_approval(approval, consumed, pending)

            self.assertIsNone(result)
            self.assertTrue(pending.exists())
            self.assertTrue(consumed.exists())

    def test_announce_waits_while_poll_claims_current_approval(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pending = root / "pending-plan.json"
            approval = root / "local-approval.json"
            consumed = root / "consumed-local-approval.json"
            pending.write_text(json.dumps(SUMMARY), encoding="utf-8")
            approval.write_text(
                json.dumps({"plan_id": "4821", "approved_at": 1101}),
                encoding="utf-8",
            )
            approval_read = threading.Event()
            release_poll = threading.Event()
            announce_done = threading.Event()
            results = []
            original_read = __import__("kvm_executor")._read_local_record

            class TrackingLock:
                def __init__(self):
                    self.lock = threading.Lock()
                    self.count_lock = threading.Lock()
                    self.attempts = 0
                    self.second_attempt = threading.Event()

                def __enter__(self):
                    with self.count_lock:
                        self.attempts += 1
                        if self.attempts == 2:
                            self.second_attempt.set()
                    self.lock.acquire()

                def __exit__(self, *_args):
                    self.lock.release()

            sync_lock = TrackingLock()

            def blocked_read(path):
                result = original_read(path)
                if path == approval:
                    approval_read.set()
                    self.assertTrue(release_poll.wait(1.0))
                return result

            with (
                patch("kvm_executor.LOCAL_SYNC_LOCK", sync_lock),
                patch("kvm_executor._read_local_record", side_effect=blocked_read),
            ):
                poller = threading.Thread(
                    target=lambda: results.append(
                        consume_local_approval(approval, consumed, pending)
                    )
                )
                announcer = threading.Thread(
                    target=lambda: (
                        announce_plan(
                            {**SUMMARY, "plan_id": "4822"},
                            pending_path=pending,
                            approval_path=approval,
                            now=lambda: 1100,
                        ),
                        announce_done.set(),
                    )
                )
                poller.start()
                self.assertTrue(approval_read.wait(1.0))
                announcer.start()
                self.assertTrue(sync_lock.second_attempt.wait(1.0))
                self.assertFalse(announce_done.is_set())
                release_poll.set()
                poller.join(1.0)
                announcer.join(1.0)

            self.assertFalse(poller.is_alive())
            self.assertFalse(announcer.is_alive())
            self.assertEqual(results, [{"plan_id": "4821", "approved_at": 1101}])
            self.assertEqual(
                json.loads(pending.read_text(encoding="utf-8"))["plan_id"], "4822"
            )

    def test_peer_status_accepts_only_three_booleans_and_timestamp(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "peer-status.json"
            result = update_peer_status(True, False, True, 1100, path)
            self.assertEqual(
                result,
                {"pi3": True, "hermes": False, "internet": True, "timestamp": 1100},
            )
            with self.assertRaises(ValueError):
                update_peer_status(1, False, True, 1100, path)

    def test_peer_status_rejects_late_update_without_rolling_back(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "peer-status.json"
            current = update_peer_status(True, True, True, 1200, path)
            result = update_peer_status(False, False, False, 1199, path)

            self.assertEqual(result, current)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), current)


class ExecutorTests(TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.temporary.cleanup()

    def make_executor(
        self,
        run: Mock | None = None,
        generation: int = 7,
        used: bool = False,
        now: int = 1100,
        mark_used: Mock | None = None,
        stopped_at: int = 0,
        mark_stopped: Mock | None = None,
        profile: str = "runtime",
        switching_path: Path | None = None,
    ) -> tuple[Executor, Mock, Mock]:
        runner = run or Mock(return_value=Mock(returncode=0, stderr=""))
        marker = mark_used or Mock()
        return (
            Executor(
                runner,
                generation=lambda: generation,
                was_used=lambda _: used,
                mark_used=marker,
                now=lambda: now,
                stopped_at=lambda: stopped_at,
                mark_stopped=mark_stopped or Mock(),
                profile_status=lambda: {"profile": profile},
                switching_path=switching_path
                or Path(self.temporary.name) / "switching",
            ),
            runner,
            marker,
        )

    def test_unexpired_matching_plan_executes_fixed_argv(self):
        executor, run, mark_used = self.make_executor()

        executor.execute(VALID)

        mark_used.assert_called_once_with("4821")
        run.assert_called_once_with(
            ["/usr/local/bin/kbdctl", "press", "F2"],
            timeout=10,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_expired_plan_is_rejected_without_action_or_marker(self):
        executor, run, mark_used = self.make_executor(now=1121)

        with self.assertRaisesRegex(ExecutionError, "过期"):
            executor.execute(VALID)

        run.assert_not_called()
        mark_used.assert_not_called()

    def test_generation_mismatch_is_rejected(self):
        executor, run, mark_used = self.make_executor(generation=8)

        with self.assertRaisesRegex(ExecutionError, "状态已变化"):
            executor.execute(VALID)

        run.assert_not_called()
        mark_used.assert_not_called()

    def test_plan_expires_at_exact_current_second(self):
        executor, run, mark_used = self.make_executor(now=1200)
        plan = {**VALID, "expires_at": 1200}

        with self.assertRaisesRegex(ExecutionError, "过期"):
            executor.execute(plan)

        run.assert_not_called()
        mark_used.assert_not_called()

    def test_replay_is_rejected(self):
        executor, run, mark_used = self.make_executor(used=True)

        with self.assertRaisesRegex(ExecutionError, "已执行"):
            executor.execute(VALID)

        run.assert_not_called()
        mark_used.assert_not_called()

    def test_shell_action_is_rejected(self):
        executor, run, mark_used = self.make_executor()
        plan = {**VALID, "actions": [{"kind": "shell", "text": "id"}]}

        with self.assertRaisesRegex(ExecutionError, "未知动作"):
            executor.execute(plan)

        run.assert_not_called()
        mark_used.assert_not_called()

    def test_action_with_unrelated_field_is_rejected(self):
        executor, run, mark_used = self.make_executor()
        plan = {
            **VALID,
            "actions": [{"kind": "press", "keys": ["F2"], "text": "ignored"}],
        }

        with self.assertRaisesRegex(ExecutionError, "动作字段"):
            executor.execute(plan)

        run.assert_not_called()
        mark_used.assert_not_called()

    def test_plan_rejects_boolean_integer_fields(self):
        for field in ("created_at", "expires_at", "state_generation"):
            with self.subTest(field=field):
                executor, run, mark_used = self.make_executor()
                plan = {**VALID, field: True}
                with self.assertRaises(ExecutionError):
                    executor.execute(plan)
                run.assert_not_called()
                mark_used.assert_not_called()

    def test_every_action_is_validated_before_plan_is_consumed(self):
        executor, run, mark_used = self.make_executor()
        plan = {
            **VALID,
            "actions": [
                {"kind": "press", "keys": ["F2"]},
                {"kind": "shell", "text": "id"},
            ],
        }

        with self.assertRaisesRegex(ExecutionError, "未知动作"):
            executor.execute(plan)

        run.assert_not_called()
        mark_used.assert_not_called()

    def test_action_structure_is_validated_before_profile_capabilities(self):
        switching_path = Path(self.temporary.name) / "switching"
        switching_path.touch()
        executor, run, mark_used = self.make_executor(
            switching_path=switching_path
        )
        plan = {
            **VALID,
            "actions": [
                {"kind": "mouse_move", "mode": "absolute", "x": "bad", "y": 10}
            ],
        }

        with self.assertRaisesRegex(ExecutionError, "mouse_move 参数无效"):
            executor.execute(plan)

        run.assert_not_called()
        mark_used.assert_not_called()

    def test_action_must_be_an_object(self):
        executor, run, mark_used = self.make_executor()
        plan = {**VALID, "actions": ["F2"]}

        with self.assertRaisesRegex(ExecutionError, "动作必须是对象"):
            executor.execute(plan)

        run.assert_not_called()
        mark_used.assert_not_called()

    def test_key_actions_enforce_count_and_length_limits(self):
        invalid_actions = [
            {"kind": "press", "keys": []},
            {"kind": "press", "keys": ["F2", "F3"]},
            {"kind": "press", "keys": ["x" * 25]},
            {"kind": "combo", "keys": []},
            {"kind": "combo", "keys": ["A"] * 7},
            {"kind": "combo", "keys": ["x" * 25]},
        ]
        for action in invalid_actions:
            with self.subTest(action=action):
                executor, run, mark_used = self.make_executor()
                with self.assertRaisesRegex(ExecutionError, "参数无效"):
                    executor.execute({**VALID, "actions": [action]})
                run.assert_not_called()
                mark_used.assert_not_called()

    def test_maximum_type_timeout_fits_inside_remote_request_timeout(self):
        executor, run, _ = self.make_executor()
        text = "x" * 1024

        executor.execute({**VALID, "actions": [{"kind": "type", "text": text}]})

        run.assert_called_once_with(
            ["/usr/local/bin/kbdctl", "type", text],
            timeout=100,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_plan_timeout_budget_is_bounded_before_claim(self):
        executor, run, mark_used = self.make_executor()
        plan = {
            **VALID,
            "actions": [
                {"kind": "type", "text": "x"},
                {"kind": "type", "text": "y"},
            ],
        }

        with self.assertRaisesRegex(ExecutionError, "预算"):
            executor.execute(plan)

        run.assert_not_called()
        mark_used.assert_not_called()

    def test_plan_created_before_sticky_stop_is_rejected(self):
        executor, run, mark_used = self.make_executor(stopped_at=1000)

        with self.assertRaisesRegex(ExecutionError, "停止"):
            executor.execute(VALID)

        run.assert_not_called()
        mark_used.assert_not_called()

    def test_cancel_event_is_set_even_if_stop_persistence_fails(self):
        stopped = Mock(side_effect=sqlite3.OperationalError("disk full"))
        executor, _, _ = self.make_executor(mark_stopped=stopped)

        with self.assertRaisesRegex(sqlite3.OperationalError, "disk full"):
            executor.cancel()

        self.assertTrue(executor.cancelled.is_set())

    def test_cancel_stops_remaining_actions_and_releases(self):
        run = Mock()
        stopped = Mock()
        executor, _, mark_used = self.make_executor(
            run=run,
            mark_stopped=stopped,
        )

        def execute_action(argv, **_kwargs):
            if argv[-1] == "F2":
                executor.cancel()
            return Mock(returncode=0, stderr="")

        run.side_effect = execute_action
        plan = {
            **VALID,
            "actions": [
                {"kind": "press", "keys": ["F2"]},
                {"kind": "press", "keys": ["F3"]},
            ],
        }

        with self.assertRaisesRegex(ExecutionError, "取消"):
            executor.execute(plan)

        mark_used.assert_called_once_with("4821")
        stopped.assert_called_once_with(1100)
        self.assertEqual(
            [item.args[0] for item in run.call_args_list],
            [
                ["/usr/local/bin/kbdctl", "press", "F2"],
                ["/usr/local/sbin/kvm-release-all"],
            ],
        )

    def test_second_execute_is_rejected_instead_of_queued(self):
        started = threading.Event()
        finish = threading.Event()

        def run(_argv, **_kwargs):
            started.set()
            self.assertTrue(finish.wait(1))
            return Mock(returncode=0, stderr="")

        executor, _, _ = self.make_executor(run=Mock(side_effect=run))
        first_error = []

        def first():
            try:
                executor.execute(VALID)
            except Exception as error:  # pragma: no cover - assertion reports value
                first_error.append(error)

        worker = threading.Thread(target=first)
        worker.start()
        self.assertTrue(started.wait(1))
        second = {**VALID, "plan_id": "4822"}
        try:
            with self.assertRaisesRegex(ExecutionError, "已有计划"):
                executor.execute(second)
        finally:
            finish.set()
            worker.join(1)

        self.assertFalse(worker.is_alive())
        self.assertEqual(first_error, [])

    def test_os_and_value_errors_release_and_stop_remaining_actions(self):
        for failure in (OSError("device gone"), ValueError("embedded null")):
            with self.subTest(failure=type(failure).__name__):
                run = Mock(
                    side_effect=[failure, Mock(returncode=0, stderr="")]
                )
                executor, _, _ = self.make_executor(run=run)
                with self.assertRaisesRegex(ExecutionError, str(failure)):
                    executor.execute(VALID)
                self.assertEqual(
                    run.call_args_list[-1].args[0],
                    ["/usr/local/sbin/kvm-release-all"],
                )

    def test_mouse_numbers_reject_booleans_and_out_of_range_values(self):
        invalid_actions = [
            {"kind": "mouse_move", "mode": "relative", "x": True, "y": 0},
            {"kind": "mouse_move", "mode": "absolute", "x": 32768, "y": 0},
            {"kind": "mouse_scroll", "amount": False},
            {"kind": "mouse_scroll", "amount": 128},
        ]
        for action in invalid_actions:
            with self.subTest(action=action):
                executor, run, mark_used = self.make_executor()
                with self.assertRaisesRegex(ExecutionError, "参数无效"):
                    executor.execute({**VALID, "actions": [action]})
                run.assert_not_called()
                mark_used.assert_not_called()

    def test_mouse_is_rejected_in_safe_profile(self):
        executor, _runner, _marker = self.make_executor(profile="safe")
        with self.assertRaisesRegex(ExecutionError, "当前 USB Profile 不支持鼠标"):
            executor.validate_capabilities(
                [{"kind": "mouse_click", "button": "left"}]
            )

    def test_mouse_is_rejected_in_boot_profiles(self):
        for profile in ("boot_windows", "boot_ubuntu"):
            with self.subTest(profile=profile):
                executor, _runner, _marker = self.make_executor(profile=profile)
                with self.assertRaisesRegex(
                    ExecutionError, "当前 USB Profile 不支持鼠标"
                ):
                    executor.validate_capabilities(
                        [{"kind": "mouse_scroll", "amount": 1}]
                    )

    def test_absolute_mouse_is_rejected_outside_runtime(self):
        for profile in ("net_driver", "net_windows", "net_linux"):
            with self.subTest(profile=profile):
                executor, _runner, _marker = self.make_executor(profile=profile)
                with self.assertRaisesRegex(ExecutionError, "绝对鼠标"):
                    executor.validate_capabilities(
                        [
                            {
                                "kind": "mouse_move",
                                "mode": "absolute",
                                "x": 10,
                                "y": 10,
                            }
                        ]
                    )

    def test_runtime_absolute_and_network_relative_mouse_are_allowed(self):
        runtime, _runner, _marker = self.make_executor(profile="runtime")
        runtime.validate_capabilities(
            [{"kind": "mouse_move", "mode": "absolute", "x": 10, "y": 10}]
        )
        for profile in ("net_driver", "net_windows", "net_linux"):
            with self.subTest(profile=profile):
                network, _runner, _marker = self.make_executor(profile=profile)
                network.validate_capabilities(
                    [
                        {
                            "kind": "mouse_move",
                            "mode": "relative",
                            "x": 10,
                            "y": 10,
                        }
                    ]
                )

    def test_actions_are_rejected_while_profile_switches(self):
        switching_path = Path(self.temporary.name) / "switching"
        switching_path.touch()
        executor, _runner, _marker = self.make_executor(
            switching_path=switching_path
        )
        with self.assertRaisesRegex(ExecutionError, "USB Profile 正在切换"):
            executor.validate_capabilities([{"kind": "press", "keys": ["F2"]}])

    def test_profile_switch_must_be_its_own_plan(self):
        executor, _runner, _marker = self.make_executor()
        with self.assertRaisesRegex(ExecutionError, "Profile 切换必须单独执行"):
            executor.validate_capabilities(
                [
                    {"kind": "activate_runtime"},
                    {"kind": "mouse_click", "button": "left"},
                ]
            )

    def test_profile_capability_is_checked_before_budget_and_claim(self):
        executor, run, mark_used = self.make_executor()
        plan = {
            **VALID,
            "actions": [
                {"kind": "activate_runtime"},
                {"kind": "type", "text": "x"},
            ],
        }

        with self.assertRaisesRegex(ExecutionError, "Profile 切换必须单独执行"):
            executor.execute(plan)

        run.assert_not_called()
        mark_used.assert_not_called()

    def test_profile_actions_use_fixed_argv_and_profile_timeout(self):
        cases = [
            ({"kind": "select_windows_iso"}, ["/usr/local/bin/profilectl", "boot-windows"]),
            ({"kind": "select_ubuntu_iso"}, ["/usr/local/bin/profilectl", "boot-ubuntu"]),
            ({"kind": "activate_runtime"}, ["/usr/local/bin/profilectl", "runtime"]),
            ({"kind": "select_network_driver"}, ["/usr/local/bin/profilectl", "net-driver"]),
            ({"kind": "activate_windows_network"}, ["/usr/local/bin/profilectl", "net-windows"]),
            ({"kind": "activate_linux_network"}, ["/usr/local/bin/profilectl", "net-linux"]),
            ({"kind": "activate_safe_keyboard"}, ["/usr/local/bin/profilectl", "safe"]),
        ]
        for action, argv in cases:
            with self.subTest(action=action):
                executor, run, _ = self.make_executor()
                executor.execute({**VALID, "actions": [action]})
                run.assert_called_once_with(
                    argv,
                    timeout=80,
                    capture_output=True,
                    text=True,
                    check=False,
                )

    def test_caller_supplied_network_target_is_rejected(self):
        for action, message in (
            ({"kind": "activate_network", "target": "windows"}, "未知动作"),
            (
                {"kind": "activate_windows_network", "target": "linux"},
                "动作字段",
            ),
        ):
            with self.subTest(action=action):
                executor, run, mark_used = self.make_executor()
                with self.assertRaisesRegex(ExecutionError, message):
                    executor.execute({**VALID, "actions": [action]})
                run.assert_not_called()
                mark_used.assert_not_called()

    def test_failed_action_attempts_release_and_stops_remaining_actions(self):
        run = Mock(
            side_effect=[
                Mock(returncode=1, stderr="device failed"),
                Mock(returncode=0, stderr=""),
            ]
        )
        executor, _, mark_used = self.make_executor(run=run)
        plan = {
            **VALID,
            "actions": [
                {"kind": "press", "keys": ["F2"]},
                {"kind": "press", "keys": ["F3"]},
            ],
        }

        with self.assertRaisesRegex(ExecutionError, "device failed"):
            executor.execute(plan)

        mark_used.assert_called_once_with("4821")
        self.assertEqual(
            run.call_args_list,
            [
                call(
                    ["/usr/local/bin/kbdctl", "press", "F2"],
                    timeout=10,
                    capture_output=True,
                    text=True,
                    check=False,
                ),
                call(
                    ["/usr/local/sbin/kvm-release-all"],
                    timeout=10,
                    capture_output=True,
                    text=True,
                    check=False,
                ),
            ],
        )

    def test_action_timeout_attempts_release_and_becomes_execution_error(self):
        run = Mock(
            side_effect=[
                subprocess.TimeoutExpired(["kbdctl"], 10),
                Mock(returncode=0, stderr=""),
            ]
        )
        executor, _, mark_used = self.make_executor(run=run)

        with self.assertRaisesRegex(ExecutionError, "超时"):
            executor.execute(VALID)

        mark_used.assert_called_once_with("4821")
        self.assertEqual(run.call_args_list[-1].args[0], ["/usr/local/sbin/kvm-release-all"])

    def test_release_failure_does_not_hide_original_action_error(self):
        run = Mock(
            side_effect=[
                Mock(returncode=1, stderr="device failed"),
                subprocess.TimeoutExpired(["kvm-release-all"], 10),
            ]
        )
        executor, _, _ = self.make_executor(run=run)

        with self.assertRaisesRegex(ExecutionError, "device failed"):
            executor.execute(VALID)

        self.assertEqual(run.call_count, 2)

    def test_main_explicitly_injects_profile_status_reader(self):
        with (
            patch("sys.argv", ["kvm_executor.py", "--serve"]),
            patch("kvm_executor.ExecutedPlanStore"),
            patch("kvm_executor.Executor") as executor_class,
            patch("kvm_executor.serve"),
        ):
            kvm_executor.main()

        arguments = executor_class.call_args.kwargs
        self.assertIn("profile_status", arguments)
        self.assertIs(arguments["profile_status"], kvm_executor.read_status)


class ExecutedPlanStoreTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "executed.sqlite3"

    def tearDown(self):
        self.temp.cleanup()

    def test_claim_is_persistent_and_replay_is_rejected(self):
        store = ExecutedPlanStore(self.path, now=lambda: 1100)
        self.assertFalse(store.was_used("4821"))

        store.claim("4821")

        self.assertTrue(ExecutedPlanStore(self.path, now=lambda: 1101).was_used("4821"))
        with self.assertRaisesRegex(ExecutionError, "已执行"):
            store.claim("4821")

    def test_startup_cleanup_removes_only_records_older_than_30_days(self):
        now = 3_000_000
        store = ExecutedPlanStore(self.path, now=lambda: now)
        store.claim("0001", executed_at=now - 30 * 24 * 60 * 60 - 1)
        store.claim("0002", executed_at=now - 30 * 24 * 60 * 60)

        store.cleanup()

        self.assertFalse(store.was_used("0001"))
        self.assertTrue(store.was_used("0002"))

    def test_stop_epoch_is_persistent_and_never_moves_backwards(self):
        store = ExecutedPlanStore(self.path, now=lambda: 1100)

        store.mark_stopped(1100)
        store.mark_stopped(1099)

        self.assertEqual(
            ExecutedPlanStore(self.path, now=lambda: 1200).stopped_at(),
            1100,
        )


class ExecutorProtocolTests(TestCase):
    def make_executor(self, run: Mock | None = None) -> Executor:
        return Executor(
            run or Mock(return_value=Mock(returncode=0, stderr="")),
            generation=lambda: 7,
            was_used=lambda _: False,
            mark_used=Mock(),
            now=lambda: 1100,
            profile_status=lambda: {"profile": "runtime"},
        )

    def test_execute_request_rejects_extra_top_level_fields(self):
        executor = self.make_executor()

        with self.assertRaisesRegex(ValueError, "请求字段"):
            dispatch(
                executor,
                {"operation": "execute", "plan": VALID, "command": "id"},
                status_reader=lambda: {},
                run=Mock(),
            )

    def test_execute_request_runs_valid_plan(self):
        executor = Mock(spec=Executor)

        result = dispatch(
            executor,
            {"operation": "execute", "plan": VALID},
            status_reader=lambda: {},
            run=Mock(),
        )

        executor.execute.assert_called_once_with(VALID)
        self.assertEqual(result, {"executed": True, "plan_id": "4821"})

    def test_status_request_is_read_only_and_rejects_extra_fields(self):
        executor = Mock(spec=Executor)
        status = {"profile": "safe", "generation": 7}

        self.assertEqual(
            dispatch(
                executor,
                {"operation": "status"},
                status_reader=lambda: status,
                run=Mock(),
            ),
            status,
        )
        with self.assertRaisesRegex(ValueError, "请求字段"):
            dispatch(
                executor,
                {"operation": "status", "path": "/etc/shadow"},
                status_reader=lambda: status,
                run=Mock(),
            )
        executor.execute.assert_not_called()

    def test_announce_poll_and_peer_status_have_exact_field_contracts(self):
        executor = Mock(spec=Executor)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = {
                "pending_plan_path": root / "pending-plan.json",
                "local_approval_path": root / "local-approval.json",
                "consumed_approval_path": root / "consumed.json",
                "peer_status_path": root / "peer-status.json",
            }
            announced = dispatch(
                executor,
                {"operation": "announce", "summary": SUMMARY},
                status_reader=lambda: {},
                run=Mock(),
                now=lambda: 1100,
                **paths,
            )
            self.assertEqual(announced, {"announced": SUMMARY})

            (root / "local-approval.json").write_text(
                json.dumps({"plan_id": "4821", "approved_at": 1101}),
                encoding="utf-8",
            )
            polled = dispatch(
                executor,
                {"operation": "poll_local_approval"},
                status_reader=lambda: {},
                run=Mock(),
                now=lambda: 1101,
                **paths,
            )
            self.assertEqual(
                polled,
                {"approval": {"plan_id": "4821", "approved_at": 1101}},
            )

            peer = dispatch(
                executor,
                {
                    "operation": "update_peer_status",
                    "pi3": True,
                    "hermes": False,
                    "internet": True,
                    "timestamp": 1101,
                },
                status_reader=lambda: {},
                run=Mock(),
                now=lambda: 1101,
                **paths,
            )
            self.assertTrue(peer["updated"])

            with self.assertRaisesRegex(ValueError, "请求字段"):
                dispatch(
                    executor,
                    {"operation": "poll_local_approval", "plan_id": "4821"},
                    status_reader=lambda: {},
                    run=Mock(),
                    now=lambda: 1101,
                    **paths,
                )

    def test_emergency_release_attempts_safe_even_when_release_fails(self):
        executor = Mock(spec=Executor)

        def run(argv, **_kwargs):
            self.assertTrue(executor.cancel.called)
            if argv == ["/usr/local/sbin/kvm-release-all"]:
                return Mock(returncode=1, stderr="release failed")
            return Mock(returncode=0, stderr="")

        runner = Mock(side_effect=run)

        with self.assertRaisesRegex(ExecutionError, "release failed"):
            dispatch(
                executor,
                {"operation": "emergency_release"},
                status_reader=lambda: {},
                run=runner,
            )

        executor.cancel.assert_called_once_with()
        self.assertEqual(
            [item.args[0] for item in runner.call_args_list],
            [
                ["/usr/local/sbin/kvm-release-all"],
                ["/usr/local/bin/profilectl", "safe"],
            ],
        )

    def test_emergency_release_runs_fallback_when_stop_persistence_fails(self):
        executor = Mock(spec=Executor)
        executor.cancel.side_effect = sqlite3.OperationalError("disk full")
        runner = Mock(return_value=Mock(returncode=0, stderr=""))

        with self.assertRaisesRegex(ExecutionError, "disk full"):
            dispatch(
                executor,
                {"operation": "emergency_release"},
                status_reader=lambda: {},
                run=runner,
            )

        self.assertEqual(
            [item.args[0] for item in runner.call_args_list],
            [
                ["/usr/local/sbin/kvm-release-all"],
                ["/usr/local/bin/profilectl", "safe"],
            ],
        )

    def test_request_line_is_bounded_and_returns_one_json_line(self):
        executor = Mock(spec=Executor)
        response = handle_line(
            b'{"operation":"status"}\n',
            executor,
            status_reader=lambda: {"profile": "safe", "generation": 7},
            run=Mock(),
        )
        self.assertTrue(response.endswith(b"\n"))
        self.assertEqual(response.count(b"\n"), 1)
        self.assertIn(b'"ok":true', response)

        for raw in (b"{}", b"[]\n", b"x" * 65536 + b"\n"):
            with self.subTest(length=len(raw)):
                rejected = handle_line(
                    raw,
                    executor,
                    status_reader=lambda: {},
                    run=Mock(),
                )
                self.assertIn(b'"ok":false', rejected)

    def test_database_failure_returns_structured_error_without_action(self):
        run = Mock()
        executor = Executor(
            run,
            generation=lambda: 7,
            was_used=lambda _: False,
            mark_used=Mock(side_effect=sqlite3.OperationalError("disk full")),
            now=lambda: 1100,
            profile_status=lambda: {"profile": "runtime"},
        )

        response = handle_line(
            (json.dumps({"operation": "execute", "plan": VALID}) + "\n").encode(),
            executor,
            status_reader=lambda: {},
            run=run,
        )

        self.assertIn(b'"ok":false', response)
        self.assertIn(b"disk full", response)
        run.assert_not_called()


@skipUnless(hasattr(socket, "AF_UNIX"), "AF_UNIX unavailable")
class ExecutorSocketTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "executor.sock"

    def tearDown(self):
        self.temp.cleanup()

    def test_regular_file_at_socket_path_is_not_deleted(self):
        self.path.write_text("keep", encoding="utf-8")

        with self.assertRaisesRegex(FileExistsError, "不是 Unix 套接字"):
            _remove_stale_socket(self.path)

        self.assertEqual(self.path.read_text(encoding="utf-8"), "keep")

    def test_active_socket_is_not_deleted(self):
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(self.path))
        server.listen(1)
        try:
            with self.assertRaisesRegex(FileExistsError, "正在使用"):
                _remove_stale_socket(self.path)
            self.assertTrue(self.path.exists())
        finally:
            server.close()
            self.path.unlink(missing_ok=True)

    def test_stale_socket_is_removed(self):
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(self.path))
        server.close()

        _remove_stale_socket(self.path)

        self.assertFalse(self.path.exists())

    def test_cleanup_does_not_delete_replaced_path(self):
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(self.path))
        identity = (self.path.lstat().st_dev, self.path.lstat().st_ino)
        server.close()
        self.path.unlink()
        self.path.write_text("replacement", encoding="utf-8")

        _remove_server_socket(self.path, identity)

        self.assertEqual(self.path.read_text(encoding="utf-8"), "replacement")
