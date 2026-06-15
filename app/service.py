from __future__ import annotations

from dataclasses import asdict
from email import policy
from email.parser import BytesParser, Parser
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import get_settings
from .db import SQLiteStore
from .mailbox import ImapMailboxClient, build_mailbox_config
from .models import EmailInput, WorkflowRun, WorkflowState, new_id, utc_now
from .workflow import WorkflowEngine


class MailWorkflowService:
    def __init__(self, db_path: Path | None = None) -> None:
        self.settings = get_settings()
        self.store = SQLiteStore(db_path or self.settings.db_path)
        self.engine = WorkflowEngine(checkpoint_sink=self.store.append_event)

    def submit_email(self, payload: Dict[str, Any]) -> WorkflowRun:
        email = EmailInput.from_dict(payload)
        if not email.subject and not email.body:
            raise ValueError("Email subject or body is required.")

        run_id = new_id("run")
        state = self.engine.run(email, run_id=run_id)

        run = self._state_to_run(state)
        self._persist_email_and_run(email, run, state)
        return run

    def submit_eml_bytes(self, raw_bytes: bytes) -> WorkflowRun:
        message = BytesParser(policy=policy.default).parsebytes(raw_bytes)
        payload = {
            "subject": message.get("subject", "") or "",
            "sender": message.get("from", "") or "",
            "body": _extract_email_body(message),
            "message_id": message.get("message-id", "") or "",
        }
        return self.submit_email(payload)

    def submit_eml_text(self, raw_text: str) -> WorkflowRun:
        message = Parser(policy=policy.default).parsestr(raw_text)
        payload = {
            "subject": message.get("subject", "") or "",
            "sender": message.get("from", "") or "",
            "body": _extract_email_body(message),
            "message_id": message.get("message-id", "") or "",
        }
        return self.submit_email(payload)

    def sync_imap_mailbox(
        self,
        username: str,
        password: str,
        folder: str | None = None,
        host: str | None = None,
        port: int | None = None,
        limit: int = 25,
        unseen_only: bool = False,
        mark_seen: bool = False,
    ) -> List[WorkflowRun]:
        mailbox = ImapMailboxClient(
            build_mailbox_config(
                username=username,
                password=password,
                host=host or self.settings.imap_host,
                port=port or self.settings.imap_port,
                folder=folder or self.settings.imap_folder,
            )
        )
        items = mailbox.list_messages(limit=limit, unseen_only=unseen_only)
        runs: List[WorkflowRun] = []
        for item in items:
            if self._is_duplicate_imap_message(item.email.source_uid or "", item.email.message_id or ""):
                continue
            run = self.submit_email(item.email.to_dict())
            runs.append(run)
            if mark_seen and item.uid:
                mailbox.mark_seen(item.uid)
        return runs

    def review_run(self, run_id: str, decision: str, reviewer: str, notes: str) -> WorkflowRun:
        record = self.store.get_run(run_id)
        if not record:
            raise KeyError(f"Run not found: {run_id}")

        state = record["state"]
        state["review_decision"] = decision
        state["review_notes"] = notes
        state["status"] = "approved" if decision == "approve" else "rejected"
        state["final_action"] = "approved" if decision == "approve" else "rejected"
        state["action"] = "send_reply" if decision == "approve" and state.get("classification") == "reply" else state.get("action", "")
        state.setdefault("trace", []).append(f"review -> {decision} by {reviewer}")
        state.setdefault("checkpoints", []).append(
            {
                "node": "human_review",
                "message": decision,
                "snapshot": {
                    "status": state["status"],
                    "final_action": state["final_action"],
                    "reviewer": reviewer,
                },
            }
        )

        run = self._state_to_run(state, created_at=record["created_at"], updated_at=utc_now())
        self.store.add_review(run_id, decision, reviewer, notes)
        self.store.save_run(run, state)
        return run

    def list_emails(self) -> List[Dict[str, Any]]:
        return self.store.list_emails()

    def list_runs(self) -> List[Dict[str, Any]]:
        return self.store.list_runs()

    def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        return self.store.get_run(run_id)

    def list_events(self, run_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.store.list_events(run_id)

    def get_metrics(self) -> Dict[str, Any]:
        return self.store.get_metrics()

    def seed_demo(self) -> List[WorkflowRun]:
        sample_emails = [
            {
                "subject": "Server outage impacting checkout",
                "sender": "ops@external-vendor.com",
                "body": "The checkout service is down and we need help ASAP. Please investigate immediately.",
            },
            {
                "subject": "Project status check-in",
                "sender": "manager@example.com",
                "body": "Could you send me the latest status and confirm the delivery date?",
            },
            {
                "subject": "Monthly newsletter",
                "sender": "marketing@newsletter.example",
                "body": "This is our monthly newsletter with product updates and highlights.",
            },
            {
                "subject": "Invoice clarification",
                "sender": "finance@partner.com",
                "body": "Please review the attached invoice and reply with the payment schedule.",
            },
        ]
        runs = [self.submit_email(email) for email in sample_emails]
        return runs

    def run_benchmark(self) -> Dict[str, Any]:
        benchmark_cases = _benchmark_cases()
        evaluator = WorkflowEngine(analyzer=self.engine.analyzer)
        results = []
        correct = 0
        review_required_correct = 0
        urgent_recall_hits = 0
        urgent_total = 0

        for case in benchmark_cases:
            state = evaluator.run(EmailInput.from_dict(case["email"]))
            run = self._state_to_run(state)
            predicted = run.classification
            expected = case["expected_classification"]
            results.append(
                {
                    "subject": case["email"]["subject"],
                    "predicted": predicted,
                    "expected": expected,
                    "review_required": run.review_required,
                    "run_id": run.run_id,
                }
            )
            if predicted == expected:
                correct += 1
            if run.review_required == case["expected_review_required"]:
                review_required_correct += 1
            if expected == "urgent":
                urgent_total += 1
                if predicted == "urgent":
                    urgent_recall_hits += 1

        total = len(benchmark_cases)
        accuracy = round(correct / total, 3) if total else 0.0
        review_accuracy = round(review_required_correct / total, 3) if total else 0.0
        urgent_recall = round(urgent_recall_hits / urgent_total, 3) if urgent_total else 0.0

        return {
            "total": total,
            "accuracy": accuracy,
            "review_accuracy": review_accuracy,
            "urgent_recall": urgent_recall,
            "results": results,
        }

    def _state_to_run(
        self,
        state: WorkflowState,
        created_at: str | None = None,
        updated_at: str | None = None,
    ) -> WorkflowRun:
        now = utc_now()
        return WorkflowRun(
            run_id=state["run_id"],
            email_id=state["email_id"],
            status=state.get("status", "completed"),
            classification=state.get("classification", "summary"),
            urgency=state.get("urgency", "low"),
            summary=state.get("summary", ""),
            draft_reply=state.get("draft_reply", ""),
            ignore_reason=state.get("ignore_reason", ""),
            review_required=bool(state.get("review_required", False)),
            review_decision=state.get("review_decision", "pending"),
            review_notes=state.get("review_notes", ""),
            final_action=state.get("final_action", ""),
            topic=state.get("topic", "general"),
            action=state.get("action", ""),
            risk_flags=list(state.get("risk_flags", [])),
            rationale=state.get("rationale", ""),
            suggested_followup=state.get("suggested_followup", ""),
            trace=list(state.get("trace", [])),
            created_at=created_at or now,
            updated_at=updated_at or now,
            source_system=state.get("source_system", ""),
            source_folder=state.get("source_folder", ""),
            source_uid=state.get("source_uid", ""),
            message_id=state.get("message_id", ""),
        )

    def _persist_email_and_run(self, email: EmailInput, run: WorkflowRun, state: WorkflowState) -> None:
        self.store.save_email(
            run.email_id,
            email.subject,
            email.sender,
            email.body,
            email.received_at or utc_now(),
            message_id=email.message_id or "",
            source_system=email.source_system or "",
            source_folder=email.source_folder or "",
            source_uid=email.source_uid or "",
        )
        self.store.save_run(run, state)

    def _is_duplicate_imap_message(self, source_uid: str, message_id: str) -> bool:
        if not source_uid and not message_id:
            return False
        runs = self.store.list_runs()
        for row in runs:
            record = self.store.get_run(row["run_id"])
            if not record:
                continue
            state = record.get("state", {})
            if source_uid and state.get("source_uid") == source_uid:
                return True
            if message_id and state.get("message_id") == message_id:
                return True
        return False


def _extract_email_body(message: Any) -> str:
    if message.is_multipart():
        parts = []
        for part in message.walk():
            content_type = part.get_content_type()
            if content_type == "text/plain" and not part.get_filename():
                payload = part.get_content()
                if payload:
                    parts.append(str(payload))
        if parts:
            return "\n\n".join(parts).strip()
    payload = message.get_content()
    return str(payload).strip() if payload is not None else ""


def _benchmark_cases() -> List[Dict[str, Any]]:
    return [
        {
            "email": {
                "subject": "Server outage impacting checkout",
                "sender": "ops@external-vendor.com",
                "body": "The checkout service is down and we need help ASAP. Please investigate immediately.",
            },
            "expected_classification": "urgent",
            "expected_review_required": True,
        },
        {
            "email": {
                "subject": "Project status check-in",
                "sender": "manager@example.com",
                "body": "Could you send me the latest status and confirm the delivery date?",
            },
            "expected_classification": "reply",
            "expected_review_required": True,
        },
        {
            "email": {
                "subject": "Monthly newsletter",
                "sender": "newsletter@brand.example",
                "body": "This is our monthly newsletter with product updates and highlights.",
            },
            "expected_classification": "summary",
            "expected_review_required": False,
        },
        {
            "email": {
                "subject": "Free money offer",
                "sender": "promo@shady.example",
                "body": "Click here to claim free money and a lottery prize now.",
            },
            "expected_classification": "ignore",
            "expected_review_required": False,
        },
    ]
