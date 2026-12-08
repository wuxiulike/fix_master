from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path
from unittest import TestCase

from pi3_kvm.approval import ApprovalError, ApprovalStore


ACTIONS = [{"kind": "press", "keys": ["F2"]}]


class ApprovalStoreTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "approval.sqlite3"
        self.store = ApprovalStore(self.path, now=lambda: 1100)

    def tearDown(self):
        self.temp.cleanup()

    def create(self, plan_id: str = "4821") -> dict[str, object]:
        return self.store.create(
            plan_id,
            "a" * 64,
            7,
            ACTIONS,
            expires_at=1120,
        )

    def test_create_persists_complete_pending_audit_record(self):
        created = self.create()

        self.assertEqual(
            created,
            {
                "version": 1,
                "plan_id": "4821",
                "media_sha256": "a" * 64,
                "state_generation": 7,
                "actions": ACTIONS,
                "created_at": 1100,
                "expires_at": 1120,
                "status": "pending",
                "approved_by": None,
                "approved_at": None,
                "finished_at": None,
                "result": None,
            },
        )
        self.assertEqual(ApprovalStore(self.path, now=lambda: 1101).get("4821"), created)

    def test_duplicate_plan_id_is_rejected(self):
        self.create()

        with self.assertRaisesRegex(ApprovalError, "已存在"):
            self.create()

    def test_exists_is_read_only(self):
        self.assertFalse(self.store.exists("4821"))
        self.create()
        self.assertTrue(self.store.exists("4821"))

    def test_plan_can_be_approved_once(self):
        self.create()

        plan = self.store.approve("4821", "feishu")

        self.assertEqual(plan["status"], "approved")
        self.assertEqual(plan["approved_by"], "feishu")
        self.assertEqual(plan["approved_at"], 1100)
        with self.assertRaisesRegex(ApprovalError, "不是等待状态"):
            self.store.approve("4821", "weixin")

    def test_expired_plan_cannot_be_approved_and_is_rejected(self):
        self.store.create("4821", "a" * 64, 7, ACTIONS, expires_at=1099)

        with self.assertRaisesRegex(ApprovalError, "过期"):
            self.store.approve("4821", "feishu")

        self.assertEqual(self.store.get("4821")["status"], "rejected")

    def test_plan_expires_at_exact_current_second(self):
        self.store.create("4821", "a" * 64, 7, ACTIONS, expires_at=1100)

        with self.assertRaisesRegex(ApprovalError, "过期"):
            self.store.approve("4821", "feishu")

        self.assertEqual(self.store.get("4821")["finished_at"], 1100)

    def test_approved_plan_cannot_be_claimed_at_exact_expiry(self):
        clock = [1100]
        store = ApprovalStore(self.path, now=lambda: clock[0])
        store.create("4821", "a" * 64, 7, ACTIONS, expires_at=1101)
        store.approve("4821", "feishu")
        clock[0] = 1101

        with self.assertRaisesRegex(ApprovalError, "过期"):
            store.claim_for_execution("4821", "a" * 64, 7)

        rejected = store.get("4821")
        self.assertEqual(rejected["status"], "rejected")
        self.assertEqual(rejected["finished_at"], 1101)

    def test_unapproved_plan_cannot_be_claimed(self):
        self.create()

        with self.assertRaisesRegex(ApprovalError, "未批准"):
            self.store.claim_for_execution("4821", "a" * 64, 7)

    def test_media_or_generation_change_invalidates_plan(self):
        for media, generation in (("b" * 64, 7), ("a" * 64, 8)):
            with self.subTest(media=media[:1], generation=generation):
                plan_id = "4821" if generation == 7 else "4822"
                self.store.create(plan_id, "a" * 64, 7, ACTIONS, expires_at=1120)
                self.store.approve(plan_id, "feishu")

                with self.assertRaisesRegex(ApprovalError, "上下文已变化"):
                    self.store.claim_for_execution(plan_id, media, generation)

                self.assertEqual(self.store.get(plan_id)["status"], "rejected")

    def test_one_bit_visual_fingerprint_jitter_is_accepted(self):
        self.store.create("4821", "0" * 64, 7, ACTIONS, expires_at=1120)
        self.store.approve("4821", "local_key2")

        plan = self.store.claim_for_execution("4821", "0" * 63 + "1", 7)

        self.assertEqual(plan["status"], "executing")

    def test_two_bit_visual_fingerprint_change_is_rejected(self):
        self.store.create("4821", "0" * 64, 7, ACTIONS, expires_at=1120)
        self.store.approve("4821", "local_key2")

        with self.assertRaisesRegex(ApprovalError, "上下文已变化"):
            self.store.claim_for_execution("4821", "0" * 63 + "3", 7)

        self.assertEqual(self.store.get("4821")["status"], "rejected")

    def test_approved_plan_is_claimed_once_with_protocol_fields(self):
        self.create()
        self.store.approve("4821", "weixin")

        plan = self.store.claim_for_execution("4821", "a" * 64, 7)

        self.assertEqual(plan["status"], "executing")
        self.assertEqual(plan["version"], 1)
        self.assertEqual(plan["actions"], ACTIONS)
        with self.assertRaisesRegex(ApprovalError, "不是已批准状态"):
            self.store.claim_for_execution("4821", "a" * 64, 7)

    def test_execution_result_can_be_recorded_once(self):
        self.create()
        self.store.approve("4821", "feishu")
        self.store.claim_for_execution("4821", "a" * 64, 7)

        finished = self.store.finish("4821", True, {"ok": True})

        self.assertEqual(finished["status"], "executed")
        self.assertEqual(finished["result"], {"ok": True})
        self.assertEqual(finished["finished_at"], 1100)
        with self.assertRaisesRegex(ApprovalError, "不是执行中状态"):
            self.store.finish("4821", False, {"error": "retry"})

    def test_failed_execution_is_persisted(self):
        self.create()
        self.store.approve("4821", "feishu")
        self.store.claim_for_execution("4821", "a" * 64, 7)

        finished = self.store.finish("4821", False, {"error": "Zero offline"})

        self.assertEqual(finished["status"], "failed")
        self.assertEqual(finished["result"], {"error": "Zero offline"})
        self.assertEqual(finished["finished_at"], 1100)

    def test_reject_only_transitions_pending_or_approved(self):
        self.create()

        rejected = self.store.reject("4821", "repairctl")

        self.assertEqual(rejected["status"], "rejected")
        self.assertEqual(rejected["result"], {"rejected_by": "repairctl"})
        self.assertEqual(rejected["finished_at"], 1100)
        with self.assertRaisesRegex(ApprovalError, "不能拒绝"):
            self.store.reject("4821", "weixin")

    def test_reject_all_pending_approved_and_executing_is_atomic(self):
        self.create("4821")
        self.create("4822")
        self.create("4823")
        self.store.approve("4822", "feishu")
        self.store.approve("4823", "feishu")
        self.store.claim_for_execution("4823", "a" * 64, 7)

        count = self.store.reject_all("stop")

        self.assertEqual(count, 3)
        self.assertEqual(self.store.get("4821")["status"], "rejected")
        self.assertEqual(self.store.get("4822")["status"], "rejected")
        self.assertEqual(self.store.get("4823")["status"], "rejected")
        self.assertEqual(self.store.get("4823")["finished_at"], 1100)
        with self.assertRaisesRegex(ApprovalError, "不是执行中状态"):
            self.store.finish("4823", True, {"ok": True})
        self.assertEqual(self.store.get("4823")["status"], "rejected")

    def test_cleanup_archives_old_terminal_records_and_releases_id(self):
        clock = [100]
        store = ApprovalStore(self.path, now=lambda: clock[0])
        store.create("4821", "a" * 64, 7, ACTIONS, expires_at=200)
        store.approve("4821", "feishu")
        store.reject("4821", "repairctl")
        store.create("4822", "a" * 64, 7, ACTIONS, expires_at=200)

        clock[0] = 100 + 30 * 24 * 60 * 60 + 1
        self.assertEqual(store.cleanup(), 1)
        self.assertFalse(store.exists("4821"))
        self.assertTrue(store.exists("4822"))

        recreated = store.create(
            "4821", "b" * 64, 8, [{"kind": "release_all"}], expires_at=clock[0] + 120
        )
        self.assertEqual(recreated["plan_id"], "4821")

        connection = sqlite3.connect(self.path)
        try:
            connection.row_factory = sqlite3.Row
            archived = connection.execute(
                "SELECT * FROM plan_archive WHERE plan_id='4821'"
            ).fetchone()
        finally:
            connection.close()
        self.assertIsNotNone(archived)
        self.assertEqual(archived["media_sha256"], "a" * 64)
        self.assertEqual(archived["actions_json"], '[{"keys":["F2"],"kind":"press"}]')
        self.assertEqual(archived["approved_by"], "feishu")
        self.assertEqual(archived["result_json"], '{"rejected_by":"repairctl"}')
        self.assertEqual(archived["finished_at"], 100)
        self.assertEqual(archived["archived_at"], clock[0])

    def test_cleanup_keeps_terminal_record_at_exactly_thirty_days(self):
        clock = [100]
        store = ApprovalStore(self.path, now=lambda: clock[0])
        store.create("4821", "a" * 64, 7, ACTIONS, expires_at=200)
        store.reject("4821", "repairctl")
        clock[0] = 100 + 30 * 24 * 60 * 60

        self.assertEqual(store.cleanup(), 0)
        self.assertTrue(store.exists("4821"))

    def test_existing_database_is_migrated_without_losing_plans(self):
        legacy_path = Path(self.temp.name) / "legacy.sqlite3"
        clock = [1100]
        connection = sqlite3.connect(legacy_path)
        try:
            connection.execute(
                """
                CREATE TABLE plan (
                  plan_id TEXT PRIMARY KEY,
                  media_sha256 TEXT NOT NULL,
                  state_generation INTEGER NOT NULL,
                  actions_json TEXT NOT NULL,
                  created_at INTEGER NOT NULL,
                  expires_at INTEGER NOT NULL,
                  status TEXT NOT NULL,
                  approved_by TEXT,
                  approved_at INTEGER,
                  result_json TEXT
                )
                """
            )
            connection.execute(
                """
                INSERT INTO plan VALUES (
                  '4821', ?, 7, ?, 1000, 1200, 'pending', NULL, NULL, NULL
                )
                """,
                ("a" * 64, '[{"kind":"release_all"}]'),
            )
            for plan_id, status in (
                ("4822", "executed"),
                ("4823", "rejected"),
                ("4824", "failed"),
            ):
                connection.execute(
                    """
                    INSERT INTO plan VALUES (
                      ?, ?, 7, ?, 1000, 1200, ?, 'legacy', 1050, '{}'
                    )
                    """,
                    (plan_id, "a" * 64, '[{"kind":"release_all"}]', status),
                )
            connection.commit()
        finally:
            connection.close()

        migrated = ApprovalStore(legacy_path, now=lambda: clock[0])

        self.assertEqual(migrated.get("4821")["status"], "pending")
        self.assertIsNone(migrated.get("4821")["finished_at"])
        for plan_id in ("4822", "4823", "4824"):
            self.assertEqual(migrated.get(plan_id)["finished_at"], 1100)

        clock[0] += 30 * 24 * 60 * 60 + 1
        self.assertEqual(migrated.cleanup(), 3)
        self.assertTrue(migrated.exists("4821"))
        for plan_id in ("4822", "4823", "4824"):
            self.assertFalse(migrated.exists(plan_id))
        connection = sqlite3.connect(legacy_path)
        try:
            columns = {
                row[1]
                for row in connection.execute("PRAGMA table_info(plan_archive)")
            }
        finally:
            connection.close()
        self.assertIn("archived_at", columns)

    def test_invalid_identifiers_and_audit_values_are_rejected(self):
        cases = [
            ("x", "a" * 64, 7, ACTIONS, 1120),
            (None, "a" * 64, 7, ACTIONS, 1120),
            ("4821", "A" * 64, 7, ACTIONS, 1120),
            ("4821", None, 7, ACTIONS, 1120),
            ("4821", "a" * 64, True, ACTIONS, 1120),
            ("4821", "a" * 64, 7, [], 1120),
            ("4821", "a" * 64, 7, [set()], 1120),
            ("4821", "a" * 64, 7, ACTIONS, True),
        ]
        for args in cases:
            with self.subTest(args=args[:3]):
                with self.assertRaises(ApprovalError):
                    self.store.create(*args[:-1], expires_at=args[-1])
