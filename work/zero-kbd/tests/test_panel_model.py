import inspect
from unittest import TestCase

from panel_model import MENU, PROFILE_ACTIONS, PanelModel, action_for_menu


class PanelModelTests(TestCase):
    def test_local_menu_exposes_all_profiles_without_remote_approval(self):
        self.assertEqual(
            MENU,
            (
                "SAFE",
                "WIN BOOT",
                "UBU BOOT",
                "RUNTIME",
                "NET DRIVER",
                "NET WIN",
                "NET LINUX",
                "STATUS",
                "POWER",
            ),
        )
        source = inspect.getsource(PanelModel.handle)
        self.assertNotIn("approve:", source)
        self.assertNotIn("pending_plan", source)
        self.assertNotIn("os_link", source)

    def test_profile_actions_are_exactly_the_seven_fixed_actions(self):
        self.assertEqual(
            PROFILE_ACTIONS,
            {
                "SAFE": "safe",
                "WIN BOOT": "boot-windows",
                "UBU BOOT": "boot-ubuntu",
                "RUNTIME": "runtime",
                "NET DRIVER": "net-driver",
                "NET WIN": "net-windows",
                "NET LINUX": "net-linux",
            },
        )
        for label, action in PROFILE_ACTIONS.items():
            with self.subTest(label=label):
                self.assertEqual(action_for_menu(label), action)

    def test_menu_wraps(self):
        model = PanelModel()
        model.handle("up", 0)
        self.assertEqual(model.selected, "POWER")

    def test_short_key3_cancels_menu(self):
        model = PanelModel(page="menu")
        self.assertEqual(model.handle("key3", 100), "cancel")
        self.assertEqual(model.page, "status")

    def test_long_key3_is_emergency_stop(self):
        model = PanelModel(page="confirm", pending_action="boot-windows")
        self.assertEqual(model.handle("key3", 1600), "emergency_stop")
        self.assertEqual(model.page, "status")
        self.assertIsNone(model.pending_action)

    def test_press_selects_current_menu_item(self):
        model = PanelModel(page="menu", index=1)
        self.assertIsNone(model.handle("press"))
        self.assertEqual((model.page, model.pending_action), ("confirm", "boot-windows"))

    def test_safe_executes_without_risky_confirmation(self):
        model = PanelModel(page="menu", index=0)
        self.assertEqual(model.handle("press"), "execute:safe")
        self.assertEqual(model.page, "status")

    def test_every_non_safe_profile_requires_local_long_key2_confirmation(self):
        for index, action in enumerate(tuple(PROFILE_ACTIONS.values())[1:], start=1):
            with self.subTest(action=action):
                model = PanelModel(page="menu", index=index)
                self.assertIsNone(model.handle("press"))
                self.assertEqual((model.page, model.pending_action), ("confirm", action))
                self.assertIsNone(model.handle("key2", 100))
                self.assertEqual(model.handle("key2", 1600), f"execute:{action}")
                self.assertIsNone(model.pending_action)
