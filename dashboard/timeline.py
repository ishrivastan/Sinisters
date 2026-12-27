"""The timeline: shows step by step what an agent did in one run.

Run from the project root:
    python -m streamlit run dashboard/timeline.py

Pick a second run to compare two agents side by side.
"""

import html
import json
from datetime import datetime
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = ROOT / "logs"
SAMPLE_LOG = ROOT / "dashboard" / "sample_log.jsonl"


# ---------- Reading the files ----------

def read_json(path, default):
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def load_run(log_path):
    """Return (steps, summary) of one run. Old runs may have no summary."""
    log_path = Path(log_path)
    text = log_path.read_text(encoding="utf-8")
    steps = [json.loads(line) for line in text.splitlines() if line.strip()]
    return steps, read_json(log_path.with_suffix(".summary.json"), {})


def load_scores(log_dir):
    """Return {run_id: scores} for runs made by run_all, including surprise runs."""
    results = []
    for name in ("results_before.json", "results.json", "results_surprises.json"):
        results += read_json(Path(log_dir) / name, [])
    return {
        r["run"]["run_id"]: r["scores"]
        for r in results
        if r.get("scores") and isinstance(r.get("run"), dict) and "run_id" in r["run"]
    }


# ---------- Building the timeline ----------

def build_timeline(steps, summary):
    """Merge customer messages, tool calls and the final answer, in order."""
    messages = summary.get("customer_messages", [])

    def said_after(number):
        return [
            {"kind": "customer", "text": m["text"], "changed": number > 0 or i > 0}
            for i, m in enumerate(messages) if m["after_step"] == number
        ]

    start = datetime.fromisoformat(steps[0]["time"]) if steps else None
    events = said_after(0)
    for step in steps:
        seconds = (datetime.fromisoformat(step["time"]) - start).total_seconds()
        events.append({"kind": "tool", "seconds": int(seconds), "step": step})
        events += said_after(step["step_number"])

    if summary.get("final"):
        events.append({"kind": "final", "text": summary["final"]})
    elif summary and summary["stop_reason"] != "final_answer":
        reason = summary["error"] or summary["stop_reason"]
        events.append({"kind": "stopped", "text": reason})
    return events


# ---------- Drawing it ----------

def show_event(event):
    """Draw one event. st.text shows the text as it is, with no formatting."""
    if event["kind"] == "customer":
        with st.chat_message("user"):
            st.caption("Customer wrote again" if event["changed"] else "Customer")
            st.text(event["text"])
    elif event["kind"] == "final":
        with st.chat_message("assistant"):
            st.caption("Final answer")
            st.text(event["text"])
    elif event["kind"] == "stopped":
        st.error(f"Run stopped: {event['text']}", icon="🛑")
    else:
        show_step(event["step"], event["seconds"])


UI_STYLE = """
<style>
.block-container {
    padding-top: 2rem;
    padding-bottom: 2.5rem;
}
div[data-testid="stMetric"] {
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 0.75rem 0.9rem;
}
div[data-testid="stMetricLabel"] p {
    font-size: 0.8rem;
    font-weight: 600;
    color: #475569;
}
div[data-testid="stMetricValue"] {
    font-size: 1.55rem;
    font-weight: 700;
    color: #0F172A;
}
button[data-baseweb="tab"] p {
    font-weight: 600;
    font-size: 0.95rem;
}
.sinisters-pills {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
    margin: 0.35rem 0 1rem 0;
}
.sinisters-pill {
    display: inline-block;
    padding: 0.2rem 0.65rem;
    border-radius: 999px;
    background-color: #EFF6FF;
    border: 1px solid #BFDBFE;
    color: #1D4ED8;
    font-size: 0.78rem;
    font-weight: 600;
}
.sinisters-pill-warn {
    background-color: #FEF3C7;
    border-color: #FCD34D;
    color: #92400E;
}
.sinisters-pill-ok {
    background-color: #DCFCE7;
    border-color: #86EFAC;
    color: #166534;
}
.sinisters-pill-bad {
    background-color: #FEE2E2;
    border-color: #FCA5A5;
    color: #991B1B;
}
.sinisters-pill-muted {
    background-color: #F1F5F9;
    border-color: #CBD5E1;
    color: #334155;
}
</style>
"""


def show_step(step, seconds):
    with st.container(border=True):
        ok = step["result"]["success"]
        # Keep both icon and label so meaning never relies on colour alone.
        badge_cls = "sinisters-pill-ok" if ok else "sinisters-pill-bad"
        status_label = "✅ Worked" if ok else "❌ Failed"
        tool_name = html.escape(str(step["tool"]))
        st.markdown(
            f'<div style="display:flex;justify-content:space-between;align-items:center;'
            f'flex-wrap:wrap;gap:0.4rem;margin-bottom:0.35rem;">'
            f'<span style="font-weight:700;font-size:0.98rem;">'
            f'{step["step_number"]}. <code>{tool_name}</code></span>'
            f'<span class="sinisters-pills" style="margin:0;">'
            f'<span class="sinisters-pill {badge_cls}">{status_label}</span>'
            f'<span class="sinisters-pill sinisters-pill-muted">+{seconds}s · {step["tokens"]:,} tokens</span>'
            f'</span></div>',
            unsafe_allow_html=True,
        )
        if not ok:
            st.text(f"Error: {step['result']['error']}")
        if step["fault"]:
            st.warning(f"Injected fault: {step['fault']} (hidden from the agent)", icon="⚡")
        with st.expander("Inputs and result"):
            st.json(step["inputs"])
            st.json(step["result"])


def show_run(log_path, scores):
    steps, summary = load_run(log_path)
    if not steps:
        st.info("This log is empty.")
        return
    first = steps[0]
    score = scores.get(first["run_id"])

    st.subheader(f"{first['agent'].title()} agent")
    fault_count = sum(1 for step in steps if step.get("fault"))
    fault_cls = "sinisters-pill-warn" if fault_count else "sinisters-pill-ok"
    fault_text = (
        f"⚡ {fault_count} fault{'s' if fault_count != 1 else ''} injected"
        if fault_count else "✓ No faults injected"
    )
    stop_reason = summary.get("stop_reason")
    stop_pill = (
        f'<span class="sinisters-pill sinisters-pill-muted">'
        f'Stop: {html.escape(str(stop_reason))}</span>'
        if stop_reason else ""
    )
    st.markdown(
        f'<div class="sinisters-pills">'
        f'<span class="sinisters-pill">{html.escape(str(first["task_id"]))}</span>'
        f'<span class="sinisters-pill sinisters-pill-muted">seed {html.escape(str(first["seed"]))}</span>'
        f'<span class="sinisters-pill {fault_cls}">{fault_text}</span>'
        f'{stop_pill}</div>',
        unsafe_allow_html=True,
    )
    # Without a summary we only have the logged tokens, so the total is a minimum.
    logged = sum(step["tokens"] for step in steps)
    tokens = f"{summary['total_tokens']:,}" if summary else f"{logged:,}+"
    left, middle, right = st.columns(3)
    if score:
        left.metric("Result", "✅ Pass" if score["task_completion"] else "❌ Fail")
    else:
        left.metric("Result", "Not scored")
    middle.metric("Tool calls", len(steps))
    right.metric("Tokens", tokens)

    for event in build_timeline(steps, summary):
        show_event(event)


def main():
    st.set_page_config(page_title="Agent timeline", page_icon="🕒", layout="wide")
    st.markdown(UI_STYLE, unsafe_allow_html=True)
    st.title("Agent timeline")
    st.caption("Step-by-step trace of tool calls, injected faults, and customer follow-ups")

    # Newest first, with the sample last so the page works without any runs.
    logs = sorted(LOG_DIR.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    logs.append(SAMPLE_LOG)
    scores = load_scores(LOG_DIR)

    def label(path):
        if path is None:
            return "None"
        steps, _ = load_run(path)
        if not steps:
            return path.stem
        score = scores.get(steps[0]["run_id"])
        result = "not scored" if not score else "pass" if score["task_completion"] else "fail"
        return f"{steps[0]['task_id']} · {steps[0]['agent']} · {result} · {path.stem[-13:]}"

    with st.container(border=True):
        sel_left, sel_right = st.columns(2)
        first = sel_left.selectbox("Run", logs, format_func=label)
        second = sel_right.selectbox("Compare with", [None] + logs, format_func=label)

    if second is None:
        with st.container(border=True):
            show_run(first, scores)
    else:
        left, right = st.columns(2)
        with left.container(border=True):
            show_run(first, scores)
        with right.container(border=True):
            show_run(second, scores)


if __name__ == "__main__":
    main()
