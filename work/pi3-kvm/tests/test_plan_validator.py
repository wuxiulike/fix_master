from unittest import TestCase

from pi3_kvm.plan_validator import PlanError, validate_analysis


def analysis(**overrides):
    value = {
        "page_type": "bios",
        "visible_text": ["Setup Utility"],
        "focus": "Boot",
        "confidence": 0.9,
        "goal": "移动焦点",
        "expected_change": "焦点移到下一项",
        "risk": "low",
        "actions": [{"kind": "press", "keys": ["DOWN"]}],
    }
    value.update(overrides)
    return value


class PlanValidatorTests(TestCase):
    def test_low_confidence_drops_actions(self):
        result = validate_analysis(analysis(confidence=0.49))

        self.assertEqual(result["actions"], [])

    def test_black_and_unknown_pages_never_keep_actions(self):
        for page_type in ("black", "unknown"):
            with self.subTest(page_type=page_type):
                result = validate_analysis(analysis(page_type=page_type))

                self.assertEqual(result["actions"], [])

    def test_invalid_risk_is_rejected_instead_of_repaired(self):
        for risk in ("critical", 1, None):
            with self.subTest(risk=risk), self.assertRaisesRegex(
                PlanError, "risk"
            ):
                validate_analysis(analysis(risk=risk))

    def test_shell_is_rejected(self):
        with self.assertRaisesRegex(PlanError, "未知动作"):
            validate_analysis(analysis(actions=[{"kind": "shell"}]))

    def test_iso_and_network_are_never_low_risk(self):
        for action in (
            {"kind": "select_windows_iso"},
            {"kind": "select_ubuntu_iso"},
            {"kind": "activate_network", "target": "windows"},
        ):
            with self.subTest(action=action):
                result = validate_analysis(analysis(actions=[action]))
                self.assertEqual(result["risk"], "high")

    def test_unknown_top_level_or_action_fields_are_rejected(self):
        with self.assertRaisesRegex(PlanError, "顶层字段"):
            validate_analysis(analysis(shell="id"))
        with self.assertRaisesRegex(PlanError, "动作字段"):
            validate_analysis(
                analysis(actions=[{"kind": "press", "keys": ["F2"], "delay": 1}])
            )

    def test_confidence_and_text_types_are_strict(self):
        for value in (True, -0.1, 1.1, "0.9"):
            with self.subTest(confidence=value), self.assertRaises(PlanError):
                validate_analysis(analysis(confidence=value))
        with self.assertRaises(PlanError):
            validate_analysis(analysis(visible_text="Setup"))

    def test_action_limits_match_protocol_schema(self):
        invalid_actions = (
            [{"kind": "press", "keys": ["F1", "F2"]}],
            [{"kind": "combo", "keys": ["A"] * 7}],
            [{"kind": "type", "text": "中"}],
            [{"kind": "type", "text": "x" * 1025}],
            [{"kind": "mouse_move", "mode": "absolute", "x": 32768, "y": 0}],
            [{"kind": "mouse_click", "button": "side"}],
            [{"kind": "mouse_scroll", "amount": 128}],
            [{"kind": "activate_network", "target": "other"}],
            [{"kind": "release_all", "extra": True}],
        )
        for actions in invalid_actions:
            with self.subTest(actions=actions), self.assertRaises(PlanError):
                validate_analysis(analysis(actions=actions))
        with self.assertRaisesRegex(PlanError, "最多 32"):
            validate_analysis(
                analysis(actions=[{"kind": "release_all"} for _ in range(33)])
            )

    def test_confirmation_combos_and_bios_save_are_high_risk(self):
        cases = (
            analysis(actions=[{"kind": "press", "keys": ["ENTER"]}]),
            analysis(
                actions=[
                    {
                        "kind": "combo",
                        "keys": ["CTRL", "ALT", "DELETE"],
                    }
                ]
            ),
            analysis(goal="保存 BIOS 设置"),
        )
        for value in cases:
            with self.subTest(value=value):
                self.assertEqual(validate_analysis(value)["risk"], "high")

    def test_destructive_or_install_semantics_are_high_risk_even_for_clicks(self):
        for goal in (
            "确认安装 Windows",
            "格式化目标磁盘",
            "delete partition",
            "erase disk",
        ):
            with self.subTest(goal=goal):
                result = validate_analysis(
                    analysis(
                        page_type="installer",
                        goal=goal,
                        actions=[{"kind": "mouse_click", "button": "left"}],
                    )
                )

                self.assertEqual(result["risk"], "high")

    def test_any_installer_mouse_click_is_locally_promoted_to_high_risk(self):
        result = validate_analysis(
            analysis(
                page_type="installer",
                goal="移动鼠标",
                expected_change="按钮获得焦点",
                actions=[{"kind": "mouse_click", "button": "left"}],
            )
        )

        self.assertEqual(result["risk"], "high")

    def test_valid_actions_are_copied_without_mutating_model_output(self):
        source = analysis(
            actions=[
                {"kind": "mouse_move", "mode": "relative", "x": -10, "y": 20},
                {"kind": "mouse_click", "button": "left"},
                {"kind": "mouse_scroll", "amount": -1},
                {"kind": "activate_safe_keyboard"},
                {"kind": "release_all"},
            ]
        )

        result = validate_analysis(source)

        self.assertEqual(result["actions"], source["actions"])
        self.assertIsNot(result, source)
