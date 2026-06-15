from __future__ import annotations

from dataclasses import asdict
from typing import Any, Callable, Optional

from .llm import AnalysisResult, EmailAnalyzer, build_email_analyzer
from .models import EmailInput, WorkflowState, new_id

try:
    from langgraph.graph import END, START, StateGraph

    HAS_LANGGRAPH = True
except Exception:  # pragma: no cover
    END = "__end__"
    START = "__start__"
    HAS_LANGGRAPH = False


CheckpointSink = Callable[[str, str, str, dict[str, Any]], None]


class WorkflowEngine:
    def __init__(
        self,
        analyzer: Optional[EmailAnalyzer] = None,
        checkpoint_sink: Optional[CheckpointSink] = None,
    ) -> None:
        self.analyzer = analyzer or build_email_analyzer()
        self.checkpoint_sink = checkpoint_sink
        self._compiled = self._build()

    def run(self, email: EmailInput, run_id: str | None = None) -> WorkflowState:
        state: WorkflowState = {
            "run_id": run_id or new_id("run"),
            "email_id": new_id("email"),
            "email": email.to_dict(),
            "subject": email.subject,
            "sender": email.sender,
            "body": email.body,
            "received_at": email.received_at or "",
            "message_id": email.message_id or "",
            "source_system": email.source_system or "",
            "source_folder": email.source_folder or "",
            "source_uid": email.source_uid or "",
            "trace": [],
            "checkpoints": [],
            "risk_flags": [],
        }
        result = self._compiled.invoke(state)
        result.setdefault("status", "completed")
        return result

    def _build(self):
        if HAS_LANGGRAPH:
            return self._build_langgraph()
        return self._build_fallback()

    def _build_langgraph(self):
        graph = StateGraph(WorkflowState)
        graph.add_node("classify", self._classify_node)
        graph.add_node("summarize", self._summarize_node)
        graph.add_node("draft_reply", self._draft_reply_node)
        graph.add_node("ignore", self._ignore_node)
        graph.add_node("review", self._review_node)

        graph.add_edge(START, "classify")
        graph.add_conditional_edges(
            "classify",
            self._route_after_classification,
            {
                "summary": "summarize",
                "reply": "summarize",
                "urgent": "summarize",
                "ignore": "ignore",
            },
        )
        graph.add_conditional_edges(
            "summarize",
            self._route_after_summary,
            {"reply": "draft_reply", "urgent": "draft_reply", "summary": "review"},
        )
        graph.add_edge("draft_reply", "review")
        graph.add_edge("ignore", END)
        graph.add_edge("review", END)
        return graph.compile()

    def _build_fallback(self):
        class _Fallback:
            def __init__(self, outer: "WorkflowEngine") -> None:
                self.outer = outer

            def invoke(self, state: WorkflowState) -> WorkflowState:
                state = self.outer._classify_node(state)
                route = self.outer._route_after_classification(state)
                if route == "ignore":
                    return self.outer._ignore_node(state)
                state = self.outer._summarize_node(state)
                if self.outer._route_after_summary(state) in {"reply", "urgent"}:
                    state = self.outer._draft_reply_node(state)
                state = self.outer._review_node(state)
                return state

        return _Fallback(self)

    def _append_trace(self, state: WorkflowState, message: str) -> None:
        state.setdefault("trace", []).append(message)

    def _checkpoint(self, node_name: str, message: str, state: WorkflowState) -> None:
        checkpoint = {
            "node": node_name,
            "message": message,
            "snapshot": {
                "classification": state.get("classification", ""),
                "urgency": state.get("urgency", ""),
                "status": state.get("status", ""),
                "action": state.get("action", ""),
                "review_required": state.get("review_required", False),
                "risk_flags": list(state.get("risk_flags", [])),
            },
        }
        state.setdefault("checkpoints", []).append(checkpoint)
        if self.checkpoint_sink:
            self.checkpoint_sink(state["run_id"], node_name, message, checkpoint["snapshot"])

    def _classify_node(self, state: WorkflowState) -> WorkflowState:
        email = EmailInput.from_dict(state["email"])
        result = self.analyzer.classify(email)
        state["classification"] = result.classification
        state["urgency"] = result.urgency
        state["confidence"] = result.confidence
        state["summary"] = result.summary
        state["draft_reply"] = result.draft_reply
        state["ignore_reason"] = result.ignore_reason
        state["review_required"] = result.review_required
        state["topic"] = result.topic
        state["action"] = result.action
        state["risk_flags"] = list(result.risk_flags)
        state["rationale"] = result.rationale
        state["suggested_followup"] = result.suggested_followup
        self._append_trace(
            state,
            f"classify -> {result.classification} (urgency={result.urgency}, confidence={result.confidence:.2f})",
        )
        self._checkpoint("classify", f"route={result.classification}", state)
        return state

    def _summarize_node(self, state: WorkflowState) -> WorkflowState:
        if not state.get("summary"):
            email = EmailInput.from_dict(state["email"])
            state["summary"] = self.analyzer.classify(email).summary
        self._append_trace(state, "summarize -> created email summary")
        self._checkpoint("summarize", "summary generated", state)
        return state

    def _draft_reply_node(self, state: WorkflowState) -> WorkflowState:
        if not state.get("draft_reply"):
            email = EmailInput.from_dict(state["email"])
            state["draft_reply"] = self.analyzer.classify(email).draft_reply
        self._append_trace(state, "draft_reply -> generated response draft")
        self._checkpoint("draft_reply", "draft response ready", state)
        return state

    def _ignore_node(self, state: WorkflowState) -> WorkflowState:
        state["final_action"] = "ignored"
        state["review_required"] = False
        state["status"] = "completed"
        self._append_trace(state, "ignore -> message marked as ignored")
        self._checkpoint("ignore", "archived without review", state)
        return state

    def _review_node(self, state: WorkflowState) -> WorkflowState:
        classification = state.get("classification", "summary")
        if classification in {"urgent", "reply"}:
            state["review_required"] = True
            state["status"] = "awaiting_review"
            state["final_action"] = "pending_review"
            self._append_trace(state, "review -> awaiting human approval")
            self._checkpoint("review", "awaiting human review", state)
            return state

        state["review_required"] = False
        state["status"] = "completed"
        state["final_action"] = "summarized"
        self._append_trace(state, "review -> no approval required")
        self._checkpoint("review", "completed automatically", state)
        return state

    def _route_after_classification(self, state: WorkflowState) -> str:
        if state.get("classification") == "ignore":
            return "ignore"
        return state.get("classification", "summary")

    def _route_after_summary(self, state: WorkflowState) -> str:
        return state.get("classification", "summary")
