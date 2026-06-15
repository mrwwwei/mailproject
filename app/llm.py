from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
import re
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Protocol

from .models import EmailInput


EMAIL_CLASSIFICATIONS = ("summary", "reply", "urgent", "ignore")

SPAM_PATTERNS = [
    r"\bfree money\b",
    r"\blottery\b",
    r"\bcrypto\b",
    r"\bunsubscribe\b",
    r"\bclick here\b",
    r"\bdeal\b",
]

URGENT_PATTERNS = [
    r"\burgent\b",
    r"\basap\b",
    r"\bimmediately\b",
    r"\bdeadline\b",
    r"\btoday\b",
    r"\bserver down\b",
    r"\bproduction issue\b",
    r"\boverdue\b",
    r"\bincident\b",
]

REPLY_PATTERNS = [
    r"\bplease reply\b",
    r"\bcan you\b",
    r"\bcould you\b",
    r"\bwould you\b",
    r"\bneed your help\b",
    r"\bconfirm\b",
    r"\bquestion\b",
    r"\bplease advise\b",
    r"\?\s*$",
]

SUMMARY_PATTERNS = [
    r"\bmeeting\b",
    r"\bupdate\b",
    r"\bnewsletter\b",
    r"\breport\b",
    r"\brecap\b",
]


@dataclass
class AnalysisResult:
    classification: str
    urgency: str
    confidence: float
    summary: str
    draft_reply: str
    ignore_reason: str
    review_required: bool
    topic: str = ""
    action: str = ""
    risk_flags: List[str] = field(default_factory=list)
    rationale: str = ""
    suggested_followup: str = ""


class EmailAnalyzer(Protocol):
    def classify(self, email: EmailInput) -> AnalysisResult: ...


class RuleBasedEmailAnalyzer:
    """Deterministic fallback analyzer that behaves like a small policy engine."""

    def classify(self, email: EmailInput) -> AnalysisResult:
        text = f"{email.subject}\n{email.body}".lower()
        spam_score = _score(text, SPAM_PATTERNS)
        urgent_score = _score(text, URGENT_PATTERNS)
        reply_score = _score(text, REPLY_PATTERNS)
        summary_score = _score(text, SUMMARY_PATTERNS)
        risk_flags = _risk_flags(text, email.sender)

        if spam_score >= 2:
            return AnalysisResult(
                classification="ignore",
                urgency="low",
                confidence=0.96,
                summary=_summarize(email),
                draft_reply="",
                ignore_reason="Detected likely promotional or spam content.",
                review_required=False,
                topic=_infer_topic(text),
                action="archive",
                risk_flags=risk_flags + ["spam_like"],
                rationale="Spam keywords dominate the message.",
                suggested_followup="Move the message to archive or spam folder.",
            )

        if urgent_score >= 2:
            classification = "urgent"
            urgency = "high"
            confidence = 0.93
            action = "escalate"
            review_required = True
        elif reply_score >= 1:
            classification = "reply"
            urgency = "medium"
            confidence = 0.87
            action = "draft_reply"
            review_required = True
        elif summary_score >= 1:
            classification = "summary"
            urgency = "low"
            confidence = 0.82
            action = "summarize"
            review_required = False
        else:
            classification = "summary"
            urgency = "low"
            confidence = 0.74
            action = "summarize"
            review_required = False

        summary = _summarize(email)
        draft_reply = _draft_reply(email, classification) if classification in {"reply", "urgent"} else ""
        ignore_reason = ""
        topic = _infer_topic(text)
        rationale = _build_rationale(classification, spam_score, urgent_score, reply_score, risk_flags)
        suggested_followup = _suggest_followup(classification, topic, risk_flags)

        if "external_sender" in risk_flags and classification in {"reply", "urgent"}:
            review_required = True
            confidence = min(confidence, 0.79)

        return AnalysisResult(
            classification=classification,
            urgency=urgency,
            confidence=confidence,
            summary=summary,
            draft_reply=draft_reply,
            ignore_reason=ignore_reason,
            review_required=review_required,
            topic=topic,
            action=action,
            risk_flags=risk_flags,
            rationale=rationale,
            suggested_followup=suggested_followup,
        )


class OpenAICompatibleEmailAnalyzer:
    """
    Optional OpenAI-compatible REST analyzer.

    Works with OpenAI-compatible endpoints such as the official API or local
    gateways. If the request fails or the response cannot be parsed, callers
    should fall back to the rule-based analyzer.
    """

    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4o-mini",
        base_url: str = "https://api.openai.com/v1",
        timeout: int = 30,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def classify(self, email: EmailInput) -> AnalysisResult:
        payload = {
            "model": self.model,
            "temperature": 0.1,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are an email triage assistant. "
                        "Return only valid JSON with keys: classification, urgency, confidence, summary, "
                        "draft_reply, ignore_reason, review_required, topic, action, risk_flags, rationale, "
                        "suggested_followup. "
                        "classification must be one of summary, reply, urgent, ignore."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "subject": email.subject,
                            "sender": email.sender,
                            "body": email.body,
                            "received_at": email.received_at,
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"LLM request failed: {exc}") from exc

        content = _extract_message_content(data)
        parsed = _parse_json_object(content)
        return AnalysisResult(
            classification=_safe_classification(parsed.get("classification", "summary")),
            urgency=str(parsed.get("urgency", "low")),
            confidence=float(parsed.get("confidence", 0.75)),
            summary=str(parsed.get("summary", "")),
            draft_reply=str(parsed.get("draft_reply", "")),
            ignore_reason=str(parsed.get("ignore_reason", "")),
            review_required=bool(parsed.get("review_required", False)),
            topic=str(parsed.get("topic", "")),
            action=str(parsed.get("action", "")),
            risk_flags=list(parsed.get("risk_flags") or []),
            rationale=str(parsed.get("rationale", "")),
            suggested_followup=str(parsed.get("suggested_followup", "")),
        )


class CompositeEmailAnalyzer:
    """Try the primary analyzer, then fall back to a deterministic policy."""

    def __init__(self, primary: Optional[EmailAnalyzer] = None, fallback: Optional[EmailAnalyzer] = None) -> None:
        self.primary = primary
        self.fallback = fallback or RuleBasedEmailAnalyzer()

    def classify(self, email: EmailInput) -> AnalysisResult:
        if self.primary is None:
            return self.fallback.classify(email)
        try:
            return self.primary.classify(email)
        except Exception:
            return self.fallback.classify(email)


def build_email_analyzer() -> EmailAnalyzer:
    provider = os.getenv("MAIL_AGENT_PROVIDER", "rule").lower().strip()
    fallback = RuleBasedEmailAnalyzer()

    if provider in {"openai", "openai_compatible"}:
        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        if api_key:
            return CompositeEmailAnalyzer(
                primary=OpenAICompatibleEmailAnalyzer(
                    api_key=api_key,
                    model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                    base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
                ),
                fallback=fallback,
            )

    return fallback


def _score(text: str, patterns: List[str]) -> int:
    return sum(1 for pattern in patterns if re.search(pattern, text, re.I | re.M))


def _summarize(email: EmailInput) -> str:
    subject = email.subject.strip() or "No subject"
    body = " ".join(email.body.split())
    if len(body) > 220:
        body = body[:217].rstrip() + "..."
    sender = email.sender.strip() or "unknown sender"
    return f"From {sender}. Subject: {subject}. Body: {body}"


def _draft_reply(email: EmailInput, classification: str) -> str:
    subject = email.subject.strip() or "your request"
    if classification == "urgent":
        tone = "I have prioritized this message"
        next_step = "I am escalating the issue and will update you as soon as possible."
    elif classification == "reply":
        tone = "Thanks for reaching out"
        next_step = "I will review the details and get back to you shortly."
    else:
        tone = "Thanks for the update"
        next_step = "I will keep this on file and follow up if needed."

    return f"{tone}. I have reviewed your message about '{subject}'. {next_step}"


def _infer_topic(text: str) -> str:
    topic_map = {
        "billing": ["invoice", "payment", "refund", "receipt", "charge"],
        "meeting": ["meeting", "calendar", "schedule", "call", "zoom"],
        "incident": ["incident", "outage", "down", "broken", "production"],
        "sales": ["pricing", "quote", "proposal", "demo", "purchase"],
        "support": ["help", "issue", "bug", "error", "problem"],
    }
    for topic, keywords in topic_map.items():
        if any(keyword in text for keyword in keywords):
            return topic
    return "general"


def _risk_flags(text: str, sender: str) -> List[str]:
    flags: List[str] = []
    if _score(text, URGENT_PATTERNS) >= 2:
        flags.append("urgent_language")
    if "@" in sender and not sender.lower().endswith(("@example.com", "@company.com", "@mail.com")):
        flags.append("external_sender")
    if _score(text, SPAM_PATTERNS) >= 1:
        flags.append("promo_or_spam")
    if "attachment" in text or "attached" in text:
        flags.append("attachment_mentioned")
    return flags


def _build_rationale(
    classification: str,
    spam_score: int,
    urgent_score: int,
    reply_score: int,
    risk_flags: List[str],
) -> str:
    details = [
        f"classification={classification}",
        f"spam_score={spam_score}",
        f"urgent_score={urgent_score}",
        f"reply_score={reply_score}",
    ]
    if risk_flags:
        details.append(f"risk_flags={','.join(risk_flags)}")
    return "; ".join(details)


def _suggest_followup(classification: str, topic: str, risk_flags: List[str]) -> str:
    if classification == "urgent":
        return "Escalate to the owner and request human approval before sending."
    if classification == "reply":
        if "external_sender" in risk_flags:
            return "Draft a reply and ask for manual approval before sending externally."
        return "Review the draft reply and send if the user approves."
    if topic == "billing":
        return "Create a concise summary and attach the invoice or refund context."
    return "Archive the message after capturing the key information."


def _extract_message_content(data: Dict[str, Any]) -> str:
    choices = data.get("choices") or []
    if not choices:
        raise ValueError("Missing choices in LLM response")
    message = choices[0].get("message") or {}
    content = message.get("content")
    if not isinstance(content, str):
        raise ValueError("Missing message content in LLM response")
    return content


def _parse_json_object(text: str) -> Dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.replace("json\n", "", 1)
    return json.loads(text)


def _safe_classification(value: str) -> str:
    value = value.strip().lower()
    return value if value in EMAIL_CLASSIFICATIONS else "summary"
