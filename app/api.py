from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import FastAPI, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.service import MailWorkflowService


app = FastAPI(title="Mail Workflow Agent", version="2.0.0")
service = MailWorkflowService()


class EmailCreateRequest(BaseModel):
    subject: str = Field(default="")
    sender: str = Field(default="")
    body: str = Field(default="")
    received_at: Optional[str] = None


class ReviewRequest(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    reviewer: str = Field(default="human_reviewer")
    notes: str = Field(default="")


class SyncMailboxRequest(BaseModel):
    username: str
    password: str
    folder: str = "INBOX"
    host: str = "imap.qq.com"
    port: int = 993
    limit: int = 25
    unseen_only: bool = False
    mark_seen: bool = False


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/metrics")
def metrics() -> Dict[str, Any]:
    return service.get_metrics()


@app.post("/emails")
def create_email(payload: EmailCreateRequest) -> Dict[str, Any]:
    try:
        run = service.submit_email(payload.model_dump())
        return {"run": run.__dict__}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/imports/eml/text")
def import_eml_text(payload: Dict[str, str]) -> Dict[str, Any]:
    raw_text = payload.get("raw_text", "")
    if not raw_text.strip():
        raise HTTPException(status_code=400, detail="raw_text is required")
    run = service.submit_eml_text(raw_text)
    return {"run": run.__dict__}


@app.post("/imports/eml/file")
async def import_eml_file(file: UploadFile = File(...)) -> Dict[str, Any]:
    raw_bytes = await file.read()
    run = service.submit_eml_bytes(raw_bytes)
    return {"run": run.__dict__}


@app.get("/emails")
def list_emails() -> Dict[str, Any]:
    return {"items": service.list_emails()}


@app.get("/runs")
def list_runs() -> Dict[str, Any]:
    return {"items": service.list_runs()}


@app.get("/runs/{run_id}")
def get_run(run_id: str) -> Dict[str, Any]:
    record = service.get_run(run_id)
    if not record:
        raise HTTPException(status_code=404, detail="Run not found")
    return record


@app.get("/runs/{run_id}/events")
def list_run_events(run_id: str) -> Dict[str, Any]:
    return {"items": service.list_events(run_id)}


@app.post("/runs/{run_id}/review")
def review_run(run_id: str, payload: ReviewRequest) -> Dict[str, Any]:
    try:
        run = service.review_run(run_id, payload.decision, payload.reviewer, payload.notes)
        return {"run": run.__dict__}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/demo/seed")
def seed_demo() -> Dict[str, Any]:
    runs = service.seed_demo()
    return {"items": [run.__dict__ for run in runs]}


@app.post("/demo/benchmark")
def benchmark() -> Dict[str, Any]:
    return service.run_benchmark()


@app.post("/mailboxes/imap/sync")
def sync_mailbox(payload: SyncMailboxRequest) -> Dict[str, Any]:
    try:
        runs = service.sync_imap_mailbox(
            username=payload.username,
            password=payload.password,
            folder=payload.folder,
            host=payload.host,
            port=payload.port,
            limit=payload.limit,
            unseen_only=payload.unseen_only,
            mark_seen=payload.mark_seen,
        )
        return {"items": [run.__dict__ for run in runs], "count": len(runs)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run("app.api:app", host="127.0.0.1", port=8000, reload=False)
