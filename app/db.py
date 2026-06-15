from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .models import WorkflowRun, utc_now


class SQLiteStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    @contextmanager
    def _transaction(self):
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._transaction() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS emails (
                    id TEXT PRIMARY KEY,
                    subject TEXT NOT NULL,
                    sender TEXT NOT NULL,
                    body TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    message_id TEXT NOT NULL DEFAULT '',
                    source_system TEXT NOT NULL DEFAULT '',
                    source_folder TEXT NOT NULL DEFAULT '',
                    source_uid TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS workflow_runs (
                    run_id TEXT PRIMARY KEY,
                    email_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    classification TEXT NOT NULL,
                    urgency TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    draft_reply TEXT NOT NULL,
                    ignore_reason TEXT NOT NULL,
                    review_required INTEGER NOT NULL,
                    review_decision TEXT NOT NULL,
                    review_notes TEXT NOT NULL,
                    final_action TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    action TEXT NOT NULL,
                    risk_flags_json TEXT NOT NULL,
                    rationale TEXT NOT NULL,
                    suggested_followup TEXT NOT NULL,
                    trace_json TEXT NOT NULL,
                    state_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS reviews (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    reviewer TEXT NOT NULL,
                    notes TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS workflow_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    node_name TEXT NOT NULL,
                    message TEXT NOT NULL,
                    state_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._ensure_column(conn, "workflow_runs", "topic", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "workflow_runs", "action", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "workflow_runs", "risk_flags_json", "TEXT NOT NULL DEFAULT '[]'")
            self._ensure_column(conn, "workflow_runs", "rationale", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "workflow_runs", "suggested_followup", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "workflow_runs", "source_system", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "workflow_runs", "source_folder", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "workflow_runs", "source_uid", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "workflow_runs", "message_id", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "emails", "message_id", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "emails", "source_system", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "emails", "source_folder", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "emails", "source_uid", "TEXT NOT NULL DEFAULT ''")

    def _ensure_column(self, conn: sqlite3.Connection, table: str, column: str, column_type: str) -> None:
        existing = {
            row["name"]
            for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {column_type}")

    def save_email(
        self,
        email_id: str,
        subject: str,
        sender: str,
        body: str,
        received_at: str,
        message_id: str = "",
        source_system: str = "",
        source_folder: str = "",
        source_uid: str = "",
    ) -> None:
        with self._transaction() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO emails (
                    id, subject, sender, body, received_at, message_id,
                    source_system, source_folder, source_uid, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (email_id, subject, sender, body, received_at, message_id, source_system, source_folder, source_uid, utc_now()),
            )

    def list_emails(self) -> List[Dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT * FROM emails ORDER BY created_at DESC").fetchall()
            return [dict(row) for row in rows]

    def get_email(self, email_id: str) -> Optional[Dict[str, Any]]:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM emails WHERE id = ?", (email_id,)).fetchone()
            return dict(row) if row else None

    def save_run(self, run: WorkflowRun, state: Dict[str, Any]) -> None:
        payload = (
            run.run_id,
            run.email_id,
            run.status,
            run.classification,
            run.urgency,
            run.summary,
            run.draft_reply,
            run.ignore_reason,
            int(run.review_required),
            run.review_decision,
            run.review_notes,
            run.final_action,
            run.topic,
            run.action,
            json.dumps(run.risk_flags, ensure_ascii=False),
            run.rationale,
            run.suggested_followup,
            run.source_system,
            run.source_folder,
            run.source_uid,
            run.message_id,
            json.dumps(run.trace, ensure_ascii=False),
            json.dumps(state, ensure_ascii=False),
            run.created_at,
            run.updated_at,
        )
        with self._transaction() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO workflow_runs (
                    run_id, email_id, status, classification, urgency, summary, draft_reply,
                    ignore_reason, review_required, review_decision, review_notes, final_action,
                    topic, action, risk_flags_json, rationale, suggested_followup,
                    source_system, source_folder, source_uid, message_id,
                    trace_json, state_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                payload,
            )

    def list_runs(self) -> List[Dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT run_id, email_id, status, classification, urgency, final_action, created_at, updated_at FROM workflow_runs ORDER BY updated_at DESC"
            ).fetchall()
            return [dict(row) for row in rows]

    def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM workflow_runs WHERE run_id = ?", (run_id,)).fetchone()
            if not row:
                return None
            result = dict(row)
            result["risk_flags"] = json.loads(result.pop("risk_flags_json") or "[]")
            result["trace"] = json.loads(result.pop("trace_json") or "[]")
            result["state"] = json.loads(result.pop("state_json") or "{}")
            return result

    def add_review(self, run_id: str, decision: str, reviewer: str, notes: str) -> None:
        with self._transaction() as conn:
            conn.execute(
                """
                INSERT INTO reviews (run_id, decision, reviewer, notes, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (run_id, decision, reviewer, notes, utc_now()),
            )

    def list_reviews(self, run_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with closing(self._connect()) as conn:
            if run_id:
                rows = conn.execute("SELECT * FROM reviews WHERE run_id = ? ORDER BY created_at DESC", (run_id,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM reviews ORDER BY created_at DESC").fetchall()
            return [dict(row) for row in rows]

    def append_event(self, run_id: str, node_name: str, message: str, state: Dict[str, Any]) -> None:
        with self._transaction() as conn:
            conn.execute(
                """
                INSERT INTO workflow_events (run_id, node_name, message, state_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (run_id, node_name, message, json.dumps(state, ensure_ascii=False), utc_now()),
            )

    def list_events(self, run_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with closing(self._connect()) as conn:
            if run_id:
                rows = conn.execute(
                    "SELECT * FROM workflow_events WHERE run_id = ? ORDER BY id ASC",
                    (run_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM workflow_events ORDER BY id DESC").fetchall()
            return [dict(row) for row in rows]

    def get_metrics(self) -> Dict[str, Any]:
        with closing(self._connect()) as conn:
            total_runs = conn.execute("SELECT COUNT(*) AS c FROM workflow_runs").fetchone()["c"]
            awaiting_review = conn.execute(
                "SELECT COUNT(*) AS c FROM workflow_runs WHERE status = 'awaiting_review'"
            ).fetchone()["c"]
            approved = conn.execute(
                "SELECT COUNT(*) AS c FROM workflow_runs WHERE status = 'approved'"
            ).fetchone()["c"]
            rejected = conn.execute(
                "SELECT COUNT(*) AS c FROM workflow_runs WHERE status = 'rejected'"
            ).fetchone()["c"]
            ignored = conn.execute(
                "SELECT COUNT(*) AS c FROM workflow_runs WHERE final_action = 'ignored'"
            ).fetchone()["c"]
            reply = conn.execute(
                "SELECT COUNT(*) AS c FROM workflow_runs WHERE classification = 'reply'"
            ).fetchone()["c"]
            urgent = conn.execute(
                "SELECT COUNT(*) AS c FROM workflow_runs WHERE classification = 'urgent'"
            ).fetchone()["c"]
            summary = conn.execute(
                "SELECT COUNT(*) AS c FROM workflow_runs WHERE classification = 'summary'"
            ).fetchone()["c"]
            risk_rows = conn.execute(
                "SELECT risk_flags_json FROM workflow_runs WHERE risk_flags_json != '[]'"
            ).fetchall()

        risk_flag_counts: Dict[str, int] = {}
        for row in risk_rows:
            for flag in json.loads(row["risk_flags_json"]):
                risk_flag_counts[flag] = risk_flag_counts.get(flag, 0) + 1

        return {
            "total_runs": total_runs,
            "awaiting_review": awaiting_review,
            "approved": approved,
            "rejected": rejected,
            "ignored": ignored,
            "classification_counts": {
                "summary": summary,
                "reply": reply,
                "urgent": urgent,
            },
            "risk_flag_counts": risk_flag_counts,
        }
