from __future__ import annotations

import json
import re
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any


class ApprovalError(RuntimeError):
    pass


VISUAL_FINGERPRINT_MAX_HAMMING_DISTANCE = 1


def _visual_context_matches(expected: object, current: object) -> bool:
    if (
        not isinstance(expected, str)
        or not isinstance(current, str)
        or re.fullmatch(r"[0-9a-f]{64}", expected) is None
        or re.fullmatch(r"[0-9a-f]{64}", current) is None
    ):
        return False
    return (
        int(expected, 16) ^ int(current, 16)
    ).bit_count() <= VISUAL_FINGERPRINT_MAX_HAMMING_DISTANCE


class ApprovalStore:
    def __init__(self, path: Path, now: Callable[[], int] | None = None):
        self.path = path
        self.now = now or (lambda: int(time.time()))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS plan (
                  plan_id TEXT PRIMARY KEY,
                  media_sha256 TEXT NOT NULL,
                  state_generation INTEGER NOT NULL,
                  actions_json TEXT NOT NULL,
                  created_at INTEGER NOT NULL,
                  expires_at INTEGER NOT NULL,
                  status TEXT NOT NULL CHECK(status IN (
                    'pending','approved','executing','executed','rejected','failed'
                  )),
                  approved_by TEXT,
                  approved_at INTEGER,
                  finished_at INTEGER,
                  result_json TEXT
                )
                """
            )
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(plan)")
            }
            if "finished_at" not in columns:
                connection.execute(
                    "ALTER TABLE plan ADD COLUMN finished_at INTEGER"
                )
            connection.execute(
                """
                UPDATE plan SET finished_at=?
                WHERE finished_at IS NULL
                  AND status IN ('executed','rejected','failed')
                """,
                (self.now(),),
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS plan_archive (
                  archive_id INTEGER PRIMARY KEY AUTOINCREMENT,
                  plan_id TEXT NOT NULL,
                  media_sha256 TEXT NOT NULL,
                  state_generation INTEGER NOT NULL,
                  actions_json TEXT NOT NULL,
                  created_at INTEGER NOT NULL,
                  expires_at INTEGER NOT NULL,
                  status TEXT NOT NULL,
                  approved_by TEXT,
                  approved_at INTEGER,
                  finished_at INTEGER NOT NULL,
                  result_json TEXT,
                  archived_at INTEGER NOT NULL
                )
                """
            )
            connection.commit()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    @staticmethod
    def _validate_source(source: object) -> str:
        if not isinstance(source, str) or not source or len(source) > 64:
            raise ApprovalError("审批来源无效")
        return source

    @staticmethod
    def _row_to_plan(row: sqlite3.Row) -> dict[str, object]:
        return {
            "version": 1,
            "plan_id": row["plan_id"],
            "media_sha256": row["media_sha256"],
            "state_generation": row["state_generation"],
            "actions": json.loads(row["actions_json"]),
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            "status": row["status"],
            "approved_by": row["approved_by"],
            "approved_at": row["approved_at"],
            "finished_at": row["finished_at"],
            "result": json.loads(row["result_json"])
            if row["result_json"] is not None
            else None,
        }

    @staticmethod
    def _fetch(connection: sqlite3.Connection, plan_id: str) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM plan WHERE plan_id = ?", (plan_id,)
        ).fetchone()
        if row is None:
            raise ApprovalError("计划不存在")
        return row

    def create(
        self,
        plan_id: str,
        media_sha256: str,
        state_generation: int,
        actions: list[dict[str, object]],
        expires_at: int,
    ) -> dict[str, object]:
        if not isinstance(plan_id, str) or re.fullmatch(r"[0-9]{4}", plan_id) is None:
            raise ApprovalError("plan_id 无效")
        if (
            not isinstance(media_sha256, str)
            or re.fullmatch(r"[0-9a-f]{64}", media_sha256) is None
        ):
            raise ApprovalError("media_sha256 无效")
        if (
            not isinstance(state_generation, int)
            or isinstance(state_generation, bool)
            or state_generation < 1
        ):
            raise ApprovalError("state_generation 无效")
        if (
            not isinstance(actions, list)
            or not 1 <= len(actions) <= 32
            or not all(isinstance(action, dict) for action in actions)
        ):
            raise ApprovalError("actions 无效")
        if (
            not isinstance(expires_at, int)
            or isinstance(expires_at, bool)
            or expires_at < 0
        ):
            raise ApprovalError("expires_at 无效")

        created_at = self.now()
        actions_json = json.dumps(
            actions, ensure_ascii=False, separators=(",", ":"), sort_keys=True
        )
        try:
            with closing(self._connect()) as connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    """
                    INSERT INTO plan(
                      plan_id, media_sha256, state_generation, actions_json,
                      created_at, expires_at, status
                    ) VALUES (?, ?, ?, ?, ?, ?, 'pending')
                    """,
                    (
                        plan_id,
                        media_sha256,
                        state_generation,
                        actions_json,
                        created_at,
                        expires_at,
                    ),
                )
                connection.commit()
        except sqlite3.IntegrityError:
            raise ApprovalError("计划编号已存在") from None
        return self.get(plan_id)

    def get(self, plan_id: str) -> dict[str, object]:
        with closing(self._connect()) as connection:
            return self._row_to_plan(self._fetch(connection, plan_id))

    def exists(self, plan_id: str) -> bool:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT 1 FROM plan WHERE plan_id = ?", (plan_id,)
            ).fetchone()
        return row is not None

    def approve(self, plan_id: str, source: str) -> dict[str, object]:
        approved_by = self._validate_source(source)
        now = self.now()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = self._fetch(connection, plan_id)
            if row["status"] != "pending":
                raise ApprovalError("计划不是等待状态")
            if row["expires_at"] <= now:
                connection.execute(
                    """
                    UPDATE plan SET status='rejected', finished_at=?
                    WHERE plan_id=? AND status='pending'
                    """,
                    (now, plan_id),
                )
                connection.commit()
                raise ApprovalError("计划已过期")
            changed = connection.execute(
                """
                UPDATE plan
                SET status='approved', approved_by=?, approved_at=?
                WHERE plan_id=? AND status='pending'
                """,
                (approved_by, now, plan_id),
            ).rowcount
            if changed != 1:
                raise ApprovalError("计划不是等待状态")
            connection.commit()
        return self.get(plan_id)

    def claim_for_execution(
        self, plan_id: str, media_sha256: str, state_generation: int
    ) -> dict[str, object]:
        now = self.now()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = self._fetch(connection, plan_id)
            if row["status"] == "pending":
                raise ApprovalError("计划未批准")
            if row["status"] != "approved":
                raise ApprovalError("计划不是已批准状态")
            if row["expires_at"] <= now:
                connection.execute(
                    """
                    UPDATE plan SET status='rejected', finished_at=?
                    WHERE plan_id=? AND status='approved'
                    """,
                    (now, plan_id),
                )
                connection.commit()
                raise ApprovalError("计划已过期")
            if (
                not _visual_context_matches(row["media_sha256"], media_sha256)
                or row["state_generation"] != state_generation
            ):
                connection.execute(
                    """
                    UPDATE plan SET status='rejected', finished_at=?
                    WHERE plan_id=? AND status='approved'
                    """,
                    (now, plan_id),
                )
                connection.commit()
                raise ApprovalError("计划上下文已变化")
            changed = connection.execute(
                "UPDATE plan SET status='executing' WHERE plan_id=? AND status='approved'",
                (plan_id,),
            ).rowcount
            if changed != 1:
                raise ApprovalError("计划不是已批准状态")
            connection.commit()
        return self.get(plan_id)

    def finish(
        self, plan_id: str, success: bool, result: dict[str, object]
    ) -> dict[str, object]:
        if not isinstance(success, bool) or not isinstance(result, dict):
            raise ApprovalError("执行结果无效")
        status = "executed" if success else "failed"
        result_json = json.dumps(
            result, ensure_ascii=False, separators=(",", ":"), sort_keys=True
        )
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            changed = connection.execute(
                """
                UPDATE plan SET status=?, result_json=?, finished_at=?
                WHERE plan_id=? AND status='executing'
                """,
                (status, result_json, self.now(), plan_id),
            ).rowcount
            if changed != 1:
                raise ApprovalError("计划不是执行中状态")
            connection.commit()
        return self.get(plan_id)

    def reject(self, plan_id: str, source: str) -> dict[str, object]:
        rejected_by = self._validate_source(source)
        result_json = json.dumps(
            {"rejected_by": rejected_by}, separators=(",", ":"), sort_keys=True
        )
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            changed = connection.execute(
                """
                UPDATE plan SET status='rejected', result_json=?, finished_at=?
                WHERE plan_id=? AND status IN ('pending','approved')
                """,
                (result_json, self.now(), plan_id),
            ).rowcount
            if changed != 1:
                raise ApprovalError("计划不能拒绝")
            connection.commit()
        return self.get(plan_id)

    def reject_all(self, source: str) -> int:
        rejected_by = self._validate_source(source)
        now = self.now()
        result_json = json.dumps(
            {"rejected_by": rejected_by}, separators=(",", ":"), sort_keys=True
        )
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            changed = connection.execute(
                """
                UPDATE plan SET status='rejected', result_json=?, finished_at=?
                WHERE status IN ('pending','approved','executing')
                """,
                (result_json, now),
            ).rowcount
            connection.commit()
        return changed

    def cleanup(self, retention_seconds: int = 30 * 24 * 60 * 60) -> int:
        if (
            not isinstance(retention_seconds, int)
            or isinstance(retention_seconds, bool)
            or retention_seconds < 1
        ):
            raise ApprovalError("归档保留时间无效")
        now = self.now()
        cutoff = now - retention_seconds
        terminal = "('executed','rejected','failed')"
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            archived = connection.execute(
                f"""
                INSERT INTO plan_archive(
                  plan_id, media_sha256, state_generation, actions_json,
                  created_at, expires_at, status, approved_by, approved_at,
                  finished_at, result_json, archived_at
                )
                SELECT
                  plan_id, media_sha256, state_generation, actions_json,
                  created_at, expires_at, status, approved_by, approved_at,
                  finished_at, result_json, ?
                FROM plan
                WHERE status IN {terminal}
                  AND finished_at IS NOT NULL
                  AND finished_at < ?
                """,
                (now, cutoff),
            ).rowcount
            connection.execute(
                f"""
                DELETE FROM plan
                WHERE status IN {terminal}
                  AND finished_at IS NOT NULL
                  AND finished_at < ?
                """,
                (cutoff,),
            )
            connection.commit()
        return archived
