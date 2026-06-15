from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, TypedDict
from uuid import uuid4


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class EmailInput:
    subject: str
    sender: str
    body: str
    received_at: str | None = None
    message_id: str | None = None
    source_system: str | None = None
    source_folder: str | None = None
    source_uid: str | None = None

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "EmailInput":
        return cls(
            subject=str(payload.get("subject", "")).strip(),
            sender=str(payload.get("sender", "")).strip(),
            body=str(payload.get("body", "")).strip(),
            received_at=payload.get("received_at") or utc_now(),
            message_id=payload.get("message_id"),
            source_system=payload.get("source_system"),
            source_folder=payload.get("source_folder"),
            source_uid=payload.get("source_uid"),
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class WorkflowState(TypedDict, total=False):
    run_id: str
    email_id: str
    email: Dict[str, Any]
    subject: str
    sender: str
    body: str
    received_at: str
    message_id: str
    source_system: str
    source_folder: str
    source_uid: str
    classification: str
    urgency: str
    confidence: float
    summary: str
    draft_reply: str
    ignore_reason: str
    review_required: bool
    review_decision: str
    review_notes: str
    final_action: str
    status: str
    topic: str
    action: str
    risk_flags: List[str]
    rationale: str
    suggested_followup: str
    checkpoints: List[Dict[str, Any]]
    trace: List[str]


@dataclass
class WorkflowRun:
    run_id: str
    email_id: str
    status: str
    classification: str
    urgency: str
    summary: str
    draft_reply: str
    ignore_reason: str
    review_required: bool
    review_decision: str
    review_notes: str
    final_action: str
    topic: str
    action: str
    risk_flags: List[str]
    rationale: str
    suggested_followup: str
    trace: List[str]
    created_at: str
    updated_at: str
    source_system: str
    source_folder: str
    source_uid: str
    message_id: str


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"
