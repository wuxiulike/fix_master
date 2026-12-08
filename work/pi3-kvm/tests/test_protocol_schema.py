from __future__ import annotations

import json
from pathlib import Path
from unittest import TestCase, skipUnless

try:
    from jsonschema import Draft202012Validator
except ImportError:  # pragma: no cover - optional verification dependency
    Draft202012Validator = None


WORK = Path(__file__).resolve().parents[2]
SCHEMA_PATH = WORK / "shared/protocol/kvm-plan.schema.json"
VECTORS = WORK / "shared/test-vectors"


class ProtocolSchemaTests(TestCase):
    def setUp(self):
        self.schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))

    def test_each_action_kind_has_one_exact_object_contract(self):
        expected = {
            "press": {"kind", "keys"},
            "combo": {"kind", "keys"},
            "type": {"kind", "text"},
            "mouse_move": {"kind", "mode", "x", "y"},
            "mouse_click": {"kind", "button"},
            "mouse_scroll": {"kind", "amount"},
            "select_windows_iso": {"kind"},
            "select_ubuntu_iso": {"kind"},
            "activate_network": {"kind", "target"},
            "activate_safe_keyboard": {"kind"},
            "release_all": {"kind"},
        }
        items = self.schema["properties"]["actions"]["items"]
        self.assertEqual(set(items), {"oneOf"})
        branches = items["oneOf"]
        self.assertEqual(len(branches), len(expected))

        actual = {}
        for branch in branches:
            self.assertEqual(branch["type"], "object")
            self.assertIs(branch["additionalProperties"], False)
            properties = branch["properties"]
            kind = properties["kind"]["const"]
            self.assertEqual(set(branch["required"]), set(properties))
            actual[kind] = set(properties)
        self.assertEqual(actual, expected)

    @skipUnless(Draft202012Validator is not None, "jsonschema 未安装")
    def test_checked_vectors_match_schema_expectations(self):
        validator = Draft202012Validator(self.schema)
        valid = json.loads(
            (VECTORS / "plan-valid.json").read_text(encoding="utf-8")
        )
        invalid_names = (
            "plan-invalid-action.json",
            "plan-invalid-extra-field.json",
        )

        self.assertEqual(list(validator.iter_errors(valid)), [])
        for name in invalid_names:
            with self.subTest(name=name):
                invalid = json.loads((VECTORS / name).read_text(encoding="utf-8"))
                self.assertNotEqual(list(validator.iter_errors(invalid)), [])
