from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.service import MailWorkflowService


class MailWorkflowServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "mail_agent.sqlite3"
        self.service = MailWorkflowService(db_path=self.db_path)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_urgent_mail_requires_review_and_logs_events(self) -> None:
        run = self.service.submit_email(
            {
                "subject": "Server outage impacting checkout",
                "sender": "ops@external-vendor.com",
                "body": "The checkout service is down and we need help ASAP. Please investigate immediately.",
            }
        )

        self.assertEqual(run.classification, "urgent")
        self.assertTrue(run.review_required)
        self.assertEqual(run.status, "awaiting_review")
        events = self.service.list_events(run.run_id)
        self.assertGreaterEqual(len(events), 4)

    def test_eml_text_import(self) -> None:
        raw_text = (
            "From: manager@example.com\n"
            "Subject: Project status check-in\n"
            "\n"
            "Could you send me the latest status and confirm the delivery date?"
        )
        run = self.service.submit_eml_text(raw_text)

        self.assertEqual(run.classification, "reply")
        self.assertTrue(run.review_required)

    def test_benchmark_reaches_expected_accuracy(self) -> None:
        result = self.service.run_benchmark()
        self.assertEqual(result["total"], 4)
        self.assertGreaterEqual(result["accuracy"], 0.95)
        self.assertGreaterEqual(result["review_accuracy"], 0.95)
        self.assertGreaterEqual(result["urgent_recall"], 0.95)

    def test_sync_imap_mailbox_classifies_messages(self) -> None:
        class FakeMailbox:
            def __init__(self, *args, **kwargs):
                pass

            def list_messages(self, limit=25, unseen_only=False):
                from app.mailbox import InboxMessage
                from app.models import EmailInput

                return [
                    InboxMessage(
                        uid="101",
                        email=EmailInput(
                            subject="Server outage impacting checkout",
                            sender="ops@external-vendor.com",
                            body="The checkout service is down and we need help ASAP. Please investigate immediately.",
                            message_id="<msg-101@example.com>",
                            source_system="imap",
                            source_folder="INBOX",
                            source_uid="101",
                        ),
                        raw_subject="Server outage impacting checkout",
                        flags=[],
                    )
                ]

            def mark_seen(self, uid):
                return None

        with patch("app.service.ImapMailboxClient", FakeMailbox):
            runs = self.service.sync_imap_mailbox(
                username="1809314264@qq.com",
                password="auth-code",
                folder="INBOX",
                limit=10,
                unseen_only=True,
                mark_seen=True,
            )

        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0].classification, "urgent")
        self.assertEqual(runs[0].source_system, "imap")
        self.assertEqual(runs[0].source_uid, "101")


if __name__ == "__main__":
    unittest.main()
