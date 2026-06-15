from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.service import MailWorkflowService


st.set_page_config(page_title="Mail Workflow Agent", layout="wide")
service = MailWorkflowService()
settings = service.settings


st.markdown(
    """
    <style>
    .metric-card {
        padding: 1rem;
        border-radius: 16px;
        background: linear-gradient(135deg, rgba(20,20,35,.92), rgba(45,55,72,.88));
        color: white;
        border: 1px solid rgba(255,255,255,.08);
    }
    </style>
    """,
    unsafe_allow_html=True,
)


st.title("Mail Workflow Agent")
st.caption("AI email triage with classification, routing, human review, checkpoints, and benchmark evaluation.")

with st.sidebar:
    st.header("Actions")
    if st.button("Seed demo emails"):
        service.seed_demo()
        st.success("Demo emails created.")

    if st.button("Run benchmark"):
        st.session_state["benchmark_result"] = service.run_benchmark()
        st.success("Benchmark completed.")

    st.divider()
    st.subheader("Sync QQ mailbox")
    with st.form("sync_mailbox_form", clear_on_submit=False):
        qq_username = st.text_input("QQ email", value=st.session_state.get("qq_username", "1809314264@qq.com"))
        qq_password = st.text_input("Authorization code / password", type="password")
        qq_folder = st.text_input("Folder", value=settings.imap_folder)
        qq_host = st.text_input("IMAP host", value=settings.imap_host)
        qq_port = st.number_input("IMAP port", min_value=1, max_value=65535, value=settings.imap_port, step=1)
        qq_limit = st.number_input("Limit", min_value=1, max_value=200, value=25, step=1)
        qq_unseen = st.checkbox("Only unread", value=True)
        qq_mark_seen = st.checkbox("Mark as seen after sync", value=False)
        sync_submit = st.form_submit_button("Sync inbox")
        if sync_submit:
            try:
                st.session_state["qq_username"] = qq_username
                runs = service.sync_imap_mailbox(
                    username=qq_username,
                    password=qq_password,
                    folder=qq_folder,
                    host=qq_host,
                    port=int(qq_port),
                    limit=int(qq_limit),
                    unseen_only=qq_unseen,
                    mark_seen=qq_mark_seen,
                )
                st.success(f"Synced {len(runs)} messages.")
            except Exception as exc:
                st.error(str(exc))

    st.divider()
    st.subheader("Import .eml")
    uploaded = st.file_uploader("Upload email file", type=["eml"], accept_multiple_files=False)
    if uploaded is not None and st.button("Import uploaded email"):
        run = service.submit_eml_bytes(uploaded.getvalue())
        st.success(f"Imported as {run.run_id}")

    st.divider()
    st.subheader("New email")
    with st.form("new_email_form", clear_on_submit=True):
        subject = st.text_input("Subject")
        sender = st.text_input("Sender")
        body = st.text_area("Body", height=180)
        submitted = st.form_submit_button("Run workflow")
        if submitted:
            try:
                run = service.submit_email({"subject": subject, "sender": sender, "body": body})
                st.success(f"Workflow completed: {run.run_id}")
            except Exception as exc:
                st.error(str(exc))


metrics = service.get_metrics()
cols = st.columns(4)
cols[0].metric("Runs", metrics.get("total_runs", 0))
cols[1].metric("Awaiting review", metrics.get("awaiting_review", 0))
cols[2].metric("Approved", metrics.get("approved", 0))
cols[3].metric("Rejected", metrics.get("rejected", 0))

if "benchmark_result" in st.session_state:
    bench = st.session_state["benchmark_result"]
    st.info(
        f"Benchmark accuracy {bench['accuracy']:.3f} | review accuracy {bench['review_accuracy']:.3f} | urgent recall {bench['urgent_recall']:.3f}"
    )

tabs = st.tabs(["Workflow Runs", "Emails", "Reviews", "Events", "Benchmark"])

with tabs[0]:
    runs = service.list_runs()
    st.subheader("Workflow runs")
    st.dataframe(runs, use_container_width=True, hide_index=True)
    if runs:
        selected_run_id = st.selectbox("Inspect run", [row["run_id"] for row in runs], key="run_select")
        run = service.get_run(selected_run_id)
        if run:
            left, right = st.columns(2)
            with left:
                st.write("### Analysis")
                st.write(f"**Classification:** {run['classification']}")
                st.write(f"**Urgency:** {run['urgency']}")
                st.write(f"**Topic:** {run.get('topic', 'general')}")
                st.write(f"**Action:** {run.get('action', '')}")
                st.write(f"**Source:** {run.get('source_system', '') or 'manual'}")
                if run.get('source_folder') or run.get('source_uid') or run.get('message_id'):
                    st.write(f"**Folder:** {run.get('source_folder', '')}")
                    st.write(f"**UID:** {run.get('source_uid', '')}")
                    st.write(f"**Message-ID:** {run.get('message_id', '')}")
                st.write(f"**Risk flags:** {', '.join(run.get('risk_flags', [])) or '(none)'}")
                st.write(run["summary"])
                if run["draft_reply"]:
                    st.write("### Draft reply")
                    st.write(run["draft_reply"])
                if run.get("suggested_followup"):
                    st.write("### Suggested follow-up")
                    st.write(run["suggested_followup"])
            with right:
                st.write("### State")
                st.json(run["state"])
                st.write("### Trace")
                st.code("\n".join(run["trace"]))
                st.write("### Checkpoints")
                st.json(run["state"].get("checkpoints", []))

            if run["status"] == "awaiting_review":
                st.divider()
                st.write("### Human review")
                decision = st.radio("Decision", ["approve", "reject"], horizontal=True)
                reviewer = st.text_input("Reviewer", value="human_reviewer")
                notes = st.text_area("Notes")
                if st.button("Submit review"):
                    updated = service.review_run(selected_run_id, decision, reviewer, notes)
                    st.success(f"Run {updated.run_id} updated.")
                    st.rerun()

with tabs[1]:
    st.subheader("Emails")
    st.dataframe(service.list_emails(), use_container_width=True, hide_index=True)

with tabs[2]:
    st.subheader("Reviews")
    st.dataframe(service.store.list_reviews(), use_container_width=True, hide_index=True)

with tabs[3]:
    st.subheader("Workflow events")
    event_run_id = st.selectbox("Select run for event timeline", [row["run_id"] for row in service.list_runs()] or [""])
    if event_run_id:
        st.dataframe(service.list_events(event_run_id), use_container_width=True, hide_index=True)

with tabs[4]:
    st.subheader("Benchmark")
    if st.button("Run evaluation now"):
        st.session_state["benchmark_result"] = service.run_benchmark()
        st.rerun()
    if "benchmark_result" in st.session_state:
        bench = st.session_state["benchmark_result"]
        c1, c2, c3 = st.columns(3)
        c1.metric("Accuracy", f"{bench['accuracy']:.3f}")
        c2.metric("Review accuracy", f"{bench['review_accuracy']:.3f}")
        c3.metric("Urgent recall", f"{bench['urgent_recall']:.3f}")
        st.dataframe(bench["results"], use_container_width=True, hide_index=True)
    else:
        st.info("Run the benchmark from the sidebar or this tab to see evaluation results.")
