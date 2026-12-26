"""The timeline: shows step by step what an agent did in one run.

Run from the project root:
    python -m streamlit run dashboard/timeline.py

Pick a second run to compare two agents side by side.
"""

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
    """Return {run_id: scores} for runs made by run_all, before and after tuning."""
    results = []
    for name in ("results_before.json", "results.json"):
        results += read_json(Path(log_dir) / name, [])
    return {r["run"]["run_id"]: r["scores"] for r in results if r["scores"]}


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


def show_step(step, seconds):
    with st.container(border=True):
        ok = step["result"]["success"]
        # An icon and a word, so the meaning never depends on colour alone.
        status = "✅ worked" if ok else "❌ failed"
        st.markdown(f"**{step['step_number']}. `{step['tool']}`** {status}")
        st.caption(f"+{seconds}s · {step['tokens']:,} tokens")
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
    st.caption(f"Task {first['task_id']} · seed {first['seed']}")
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
    st.title("Agent timeline")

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

    left, right = st.columns(2)
    first = left.selectbox("Run", logs, format_func=label)
    second = right.selectbox("Compare with", [None] + logs, format_func=label)

    if second is None:
        show_run(first, scores)
    else:
        with left:
            show_run(first, scores)
        with right:
            show_run(second, scores)


if __name__ == "__main__":
    main()
