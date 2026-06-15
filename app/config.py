from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os

try:
    from dotenv import load_dotenv
except Exception:  # pragma: no cover
    load_dotenv = None


if load_dotenv is not None:
    load_dotenv()


@dataclass(frozen=True)
class Settings:
    db_path: Path
    imap_host: str
    imap_port: int
    imap_folder: str
    provider: str


def get_settings() -> Settings:
    raw = os.getenv("MAIL_AGENT_DB_PATH", "./data/mail_agent.sqlite3")
    return Settings(
        db_path=Path(raw).resolve(),
        imap_host=os.getenv("QQ_MAIL_IMAP_HOST", "imap.qq.com"),
        imap_port=int(os.getenv("QQ_MAIL_IMAP_PORT", "993")),
        imap_folder=os.getenv("QQ_MAIL_FOLDER", "INBOX"),
        provider=os.getenv("MAIL_AGENT_PROVIDER", "rule"),
    )
