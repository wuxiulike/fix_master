import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import mouse_service
from mouse_service import MouseState, build_reports, write_target_reports


class MouseServiceTests(TestCase):
    def test_move_relative_always_releases(self):
        target, reports = build_reports({"command": "move", "mode": "relative", "x": 5, "y": -3})
        self.assertEqual(target, "relative")
        self.assertEqual(reports, [bytes([0, 5, 253, 0]), bytes(4)])

    def test_move_absolute_always_releases(self):
        target, reports = build_reports({"command": "move", "mode": "absolute", "x": 10, "y": 20})
        self.assertEqual(target, "absolute")
        self.assertEqual(reports, [bytes([0, 10, 0, 20, 0, 0])] * 2)

    def test_release_all_preserves_last_absolute_position(self):
        state = MouseState()
        target, move_reports = build_reports(
            {"command": "move", "mode": "absolute", "x": 10, "y": 20},
            state,
        )
        self.assertEqual(state.absolute_release, bytes(6))
        mouse_service.update_state_after_write(state, target, move_reports)
        target, reports = build_reports({"command": "release_all"}, state)
        self.assertEqual(target, "both")
        self.assertEqual(reports, [bytes(4), bytes([0, 10, 0, 20, 0, 0])])

    def test_click_always_releases(self):
        target, reports = build_reports({"command": "click", "button": "left"})
        self.assertEqual(target, "relative")
        self.assertEqual(reports, [bytes([1, 0, 0, 0]), bytes(4)])

    def test_release_all_targets_both_interfaces(self):
        target, reports = build_reports({"command": "release_all"})
        self.assertEqual(target, "both")
        self.assertEqual(reports, [bytes(4), bytes(6)])

    def test_unknown_field_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "不允许的字段"):
            build_reports({"command": "move", "mode": "relative", "x": 1, "y": 1, "path": "/tmp/x"})

    def test_boolean_coordinate_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "move 需要"):
            build_reports({"command": "move", "mode": "relative", "x": True, "y": 1})

    def test_unhashable_command_is_rejected_without_crashing(self):
        with self.assertRaisesRegex(ValueError, "未知命令"):
            build_reports({"command": ["move"]})

    def test_unhashable_button_is_rejected_without_crashing(self):
        with self.assertRaisesRegex(ValueError, "button 无效"):
            build_reports({"command": "click", "button": ["left"]})

    def test_writer_uses_only_fixed_target_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            relative = Path(directory) / "hidg1"
            absolute = Path(directory) / "hidg2"
            relative.touch()
            absolute.touch()
            write_target_reports("relative", [bytes([1, 0, 0, 0]), bytes(4)], str(relative), str(absolute))
            self.assertEqual(relative.read_bytes(), bytes([1, 0, 0, 0]) + bytes(4))
            self.assertEqual(absolute.read_bytes(), b"")

    def test_both_attempts_absolute_after_relative_failure(self):
        with patch.object(mouse_service, "_write_path", side_effect=[OSError("relative failed"), None]) as write:
            with self.assertRaisesRegex(OSError, "relative failed"):
                write_target_reports("both", [bytes(4), bytes(6)], "/dev/hidg1", "/dev/hidg2")
        self.assertEqual(write.call_count, 2)

    def test_absolute_failure_recovery_preserves_target_position(self):
        position = bytes([0, 10, 0, 20, 0, 0])
        reports = [position, position]
        with patch.object(mouse_service, "_write_path", side_effect=OSError("write failed")) as write:
            with self.assertRaisesRegex(OSError, "write failed"):
                write_target_reports("absolute", reports, "/dev/hidg1", "/dev/hidg2")
        write.assert_called_once_with("/dev/hidg2", reports, position)

    def test_relative_only_mouse_profile_skips_absolute_release(self):
        with patch.object(mouse_service, "_write_path") as write:
            write_target_reports("both", [bytes(4), bytes(6)], "/dev/hidg1", None)
        write.assert_called_once_with("/dev/hidg1", [bytes(4)], bytes(4))

    def test_absolute_move_is_rejected_when_interface_is_absent(self):
        with self.assertRaisesRegex(RuntimeError, "绝对鼠标接口不可用"):
            write_target_reports("absolute", [bytes(6)], "/dev/hidg1", None)

    def test_shutdown_release_preserves_last_absolute_position(self):
        position = bytes([0, 10, 0, 20, 0, 0])
        with patch.object(mouse_service, "write_target_reports") as write:
            mouse_service._release_on_shutdown("/dev/hidg1", "/dev/hidg2", position)
        write.assert_called_once_with("both", [bytes(4), position], "/dev/hidg1", "/dev/hidg2")
