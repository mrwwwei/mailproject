from __future__ import annotations

from dataclasses import dataclass
from email import policy
from email.message import Message
from email.parser import BytesParser
import imaplib
from pathlib import Path
from typing import Iterable, List, Optional

from .models import EmailInput


@dataclass(frozen=True)
class MailboxConfig:
    host: str
    port: int
    username: str
    password: str
    folder: str = "INBOX"
    ssl: bool = True


@dataclass
class InboxMessage:
    uid: str
    email: EmailInput
    raw_subject: str
    flags: List[str]


class ImapMailboxClient:
    def __init__(self, config: MailboxConfig) -> None:
        self.config = config

    def list_messages(
        self,
        limit: int = 25,
        unseen_only: bool = False,
    ) -> List[InboxMessage]:
        with self._connect() as conn:
            self._select_folder(conn)
            criteria = "UNSEEN" if unseen_only else "ALL"
            status, data = conn.uid("search", None, criteria)
            _ensure_ok(status, "search")
            raw_uids = data[0].split() if data and data[0] else []
            uids = [uid.decode("utf-8") for uid in raw_uids][-limit:]
            messages: List[InboxMessage] = []
            for uid in reversed(uids):
                messages.append(self._fetch_message(conn, uid))
            return messages

    def mark_seen(self, uid: str) -> None:
        with self._connect() as conn:
            self._select_folder(conn)
            status, _ = conn.uid("store", uid, "+FLAGS", r"(\Seen)")
            _ensure_ok(status, "store")

    def _connect(self):
        if self.config.ssl:
            conn = imaplib.IMAP4_SSL(self.config.host, self.config.port)
        else:
            conn = imaplib.IMAP4(self.config.host, self.config.port)
        conn.login(self.config.username, self.config.password)
        return _ImapSession(conn)

    def _select_folder(self, conn: imaplib.IMAP4) -> None:
        status, _ = conn.select(self.config.folder)
        _ensure_ok(status, "select")

    def _fetch_message(self, conn: imaplib.IMAP4, uid: str) -> InboxMessage:
        status, data = conn.uid("fetch", uid, "(RFC822 FLAGS)")
        _ensure_ok(status, "fetch")
        if not data or not data[0]:
            raise RuntimeError(f"Empty fetch response for UID {uid}")

        payload = data[0][1] if isinstance(data[0], tuple) else data[0]
        raw_bytes = payload if isinstance(payload, bytes) else bytes(payload)
        parsed = BytesParser(policy=policy.default).parsebytes(raw_bytes)
        email_input = EmailInput(
            subject=_safe_header(parsed.get("subject", "")),
            sender=_safe_header(parsed.get("from", "")),
            body=_extract_body(parsed),
            received_at=_safe_header(parsed.get("date", "")) or None,
            message_id=_safe_header(parsed.get("message-id", "")) or None,
            source_system="imap",
            source_folder=self.config.folder,
            source_uid=uid,
        )
        flags = _extract_flags(data[0])
        return InboxMessage(uid=uid, email=email_input, raw_subject=email_input.subject, flags=flags)


class _ImapSession:
    def __init__(self, conn: imaplib.IMAP4) -> None:
        self.conn = conn

    def __enter__(self):
        return self.conn

    def __exit__(self, exc_type, exc, tb):
        try:
            self.conn.logout()
        finally:
            return False


def build_mailbox_config(
    username: str,
    password: str,
    host: str = "imap.qq.com",
    port: int = 993,
    folder: str = "INBOX",
    ssl: bool = True,
) -> MailboxConfig:
    return MailboxConfig(host=host, port=port, username=username, password=password, folder=folder, ssl=ssl)


def _ensure_ok(status: str, action: str) -> None:
    if status != "OK":
        raise RuntimeError(f"IMAP {action} failed with status {status}")


def _safe_header(value: object) -> str:
    return str(value or "").strip()


def _extract_body(message: Message) -> str:
    if message.is_multipart():
        chunks: List[str] = []
        for part in message.walk():
            if part.get_content_type() != "text/plain":
                continue
            if part.get_filename():
                continue
            text = part.get_content()
            if text:
                chunks.append(str(text))
        if chunks:
            return "\n\n".join(chunks).strip()
    content = message.get_content()
    return str(content).strip() if content is not None else ""


def _extract_flags(fetch_result) -> List[str]:
    if isinstance(fetch_result, tuple) and len(fetch_result) > 0:
        meta = fetch_result[0]
        if isinstance(meta, bytes):
            text = meta.decode("utf-8", errors="ignore")
            if "FLAGS" in text:
                start = text.find("(")
                end = text.find(")", start + 1)
                if start != -1 and end != -1:
                    return text[start + 1 : end].split()
    return []
