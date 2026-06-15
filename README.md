# Mail Workflow Agent

An email triage workflow agent inspired by the resume project.

## What it does

- classifies incoming email into `summary`, `reply`, `urgent`, or `ignore`
- scores urgency and risk flags
- routes work through a LangGraph-style workflow
- generates an email summary and a reply draft
- pauses for human approval on risky actions
- stores runs, reviews, checkpoints, and events in SQLite
- exposes FastAPI endpoints and a Streamlit dashboard
- imports raw `.eml` messages
- syncs directly from an IMAP mailbox such as QQ Mail
- includes a benchmark/evaluation mode for demoing quality

## Why it scores better

- structured workflow instead of a single prompt
- audit trail for every node transition
- optional OpenAI-compatible analyzer hook
- benchmark results that can be shown during interviews
- tests that protect the core flow

## Run locally

```bash
pip install -r requirements.txt
```

Start the API:

```bash
uvicorn app.api:app --reload
```

Start the UI in another terminal:

```bash
streamlit run app/ui.py
```

## QQ Mail setup

To sync a QQ mailbox, enable IMAP/SMTP access in QQ Mail settings and use the mailbox authorization code, not your normal login password, if QQ Mail requires it.

In the app sidebar, enter:

- your QQ email address
- authorization code / mailbox password
- folder name, usually `INBOX`
- whether to fetch only unread mail
- whether to mark messages as seen after sync

## Useful endpoints

- `GET /health`
- `GET /metrics`
- `POST /emails`
- `POST /imports/eml/text`
- `POST /imports/eml/file`
- `POST /mailboxes/imap/sync`
- `GET /runs`
- `GET /runs/{run_id}`
- `GET /runs/{run_id}/events`
- `POST /runs/{run_id}/review`
- `POST /demo/seed`
- `POST /demo/benchmark`

## Environment variables

Copy `.env.example` to `.env` to configure the database path or the optional LLM provider.

## Project layout

- `app/llm.py` - rule-based and optional OpenAI-compatible analyzers
- `app/workflow.py` - workflow state machine, checkpoints, and routing
- `app/service.py` - application service layer and benchmark runner
- `app/db.py` - SQLite persistence and simple migrations
- `app/api.py` - FastAPI app
- `app/ui.py` - Streamlit dashboard
- `tests/test_service.py` - regression tests for the core flow
