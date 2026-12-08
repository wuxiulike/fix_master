from unittest import TestCase

from mouse import absolute_report, relative_report, release_reports


class MouseReportTests(TestCase):
    def test_relative_clamps_axes_and_encodes_wheel(self):
        self.assertEqual(relative_report(["left"], 200, -200, 1), bytes([1, 127, 129, 1]))

    def test_absolute_clamps_coordinates(self):
        self.assertEqual(
            absolute_report(["right"], -1, 40000, -2),
            bytes([2, 0, 0, 255, 127, 254]),
        )

    def test_release_clears_both_interfaces(self):
        self.assertEqual(release_reports(), (bytes(4), bytes(6)))
