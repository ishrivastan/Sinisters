"""Mid-answer stop & restart benchmark page for Store World.

Run from the project root:
    python3 -m streamlit run dashboard/interruptions.py
"""

import html
import json
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
INTERRUPT_DIR = ROOT / "logs" / "interruptions"
RESULTS_PATH = INTERRUPT_DIR / "results.json"

UI_STYLE = """
<style>
.block-container { padding-top: 2rem; padding-bottom: 2.5rem; }
div[data-testid="stMetric"] {
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 0.75rem 0.9rem;
}
.sinisters-pills { display: flex; flex-wrap: wrap; gap: 0.45rem; margin: 0.35rem 0 0.85rem 0; }
.sinisters-pill {
    display: inline-block; padding: 0.2rem 0.65rem; border-radius: 999px;
    background-color: #EFF6FF; border: 1px solid #BFDBFE; color: #1D4ED8;
    font-size: 0.78rem; font-weight: 600;
}
.sinisters-pill-ok { background-color: #DCFCE7; border-color: #86EFAC; color: #166534; }
.sinisters-pill-bad { background-color: #FEE2E2; border-color: #FCA5A5; color: #991B1B; }
.sinisters-pill-warn { background-color: #FEF3C7; border-color: #FCD34D; color: #92400E; }
.sinisters-pill-muted { background-color: #F1F5F9; border-color: #CBD5E1; color: #334155; }
</style>
"""


def load_results(path=RESULTS_PATH):
    path = Path(path)
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def load_steps(run_id, log_dir=INTERRUPT_DIR):
    log_path = Path(log_dir) / f"{run_id}.jsonl"
    if not log_path.exists():
        return []
    return [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main():
    st.set_page_config(page_title="Mid-answer stop", page_icon="⚡", layout="wide")
    st.markdown(UI_STYLE, unsafe_allow_html=True)
    st.title("Mid-answer stop")
    st.caption("Cuts the streamed turn mid-flight, discards unfinished output, and restarts from disk-saved state.")

    results = load_results()
    if not results:
        st.info(
            "No mid-answer interruption results found yet. Run:\n\n"
            "`python3 -m agents.mid_answer_stop tasks/practice/p05_damaged_item_faults.json --agent both --trials 1`"
        )
        return

    task_ids = sorted({r["task_id"] for r in results})
    models = sorted({r.get("model", "unknown") for r in results})
    trials = len({r.get("trial", i + 1) for i, r in enumerate(results)}) // 1
    st.markdown(
        '<div class="sinisters-pills">'
        f'<span class="sinisters-pill">Tasks: {html.escape(", ".join(task_ids))}</span>'
        f'<span class="sinisters-pill sinisters-pill-muted">Model: {html.escape(", ".join(models))}</span>'
        f'<span class="sinisters-pill sinisters-pill-warn">Trials: {trials}</span>'
        f'<span class="sinisters-pill sinisters-pill-muted">Runs: {len(results)}</span>'
        '</div>',
        unsafe_allow_html=True,
    )

    # Side-by-side summary cards per agent
    cols = st.columns(2)
    for col, agent in zip(cols, ("simple", "planning")):
        subset = [r for r in results if r["agent"] == agent]
        if not subset:
            continue
        passed = sum(1 for r in subset if r["scores"]["completed_after_cut"])
        repeats = sum(r["scores"]["repeated_actions"] for r in subset)
        avg_steps = sum(r["tool_calls"] for r in subset) / len(subset)
        avg_extra = [r["extra_steps"] for r in subset if r.get("extra_steps") is not None]
        avg_tokens = sum(r["total_tokens"] for r in subset) / len(subset)
        extra_label = f"{sum(avg_extra) / len(avg_extra):+.2f}" if avg_extra else "N/A"
        with col.container(border=True):
            st.subheader(f"{agent.title()} Agent")
            a, b = st.columns(2)
            a.metric("Completed after cut", f"{passed}/{len(subset)}")
            b.metric("Repeated actions", repeats)
            a.metric("Avg steps", f"{avg_steps:.2f}", delta=f"{extra_label} vs shortest", delta_color="inverse")
            b.metric("Avg total tokens", f"{avg_tokens:,.0f}")

    # Comparison table
    st.header("Run Comparison")
    rows = []
    for r in results:
        s = r["scores"]
        cut_info = r.get("cut_info") or {}
        rows.append({
            "Trial": r.get("trial", 1),
            "Task": r["task_id"],
            "Agent": r["agent"].title(),
            "Result": "PASS" if s["completed_after_cut"] else "FAIL",
            "DB Checks": f"{s['checks_passed']}/{s['checks_total']}",
            "Repeats": s["repeated_actions"],
            "Cut Step": r.get("cut_at_step"),
            "Cut Mode": cut_info.get("cut_mode", "-"),
            "Steps": r["tool_calls"],
            "Extra Steps": r.get("extra_steps"),
            "Pre-cut Tokens": r.get("pre_cut_tokens", 0),
            "Cut Tokens": r.get("cut_tokens_reported") if r.get("cut_tokens_reported") is not None else "partial",
            "Post-cut Tokens": r.get("post_cut_tokens", 0),
            "Total Tokens": r.get("total_tokens", 0),
        })
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

    # Token breakdown chart
    st.header("Token Breakdown by Run")
    chart_df = pd.DataFrame({
        f"{r['agent'].title()} (T{r.get('trial', 1)})": {
            "Pre-cut": r.get("pre_cut_tokens", 0),
            "Discarded cut turn": r.get("cut_tokens_reported") or 0,
            "Post-cut": r.get("post_cut_tokens", 0),
        }
        for r in results
    }).T
    st.bar_chart(chart_df)

    # Detailed per-run traces
    st.header("Restart Traces")
    for r in results:
        s = r["scores"]
        cut_info = r.get("cut_info") or {}
        badge = "✅ PASS" if s["completed_after_cut"] else "❌ FAIL"
        title = (
            f"Trial {r.get('trial', 1)} · {r['agent'].title()} · {badge} · "
            f"{s['checks_passed']}/{s['checks_total']} DB · {r['tool_calls']} steps · {r['total_tokens']:,} tokens"
        )
        with st.expander(title):
            st.markdown(
                f"**Trigger:** `{r.get('trigger_tool')}` (#{r.get('trigger_occurrence')}) "
                f"→ cut at step **{r.get('cut_at_step')}** (`{cut_info.get('cut_mode', 'unknown')}`, "
                f"{cut_info.get('chars_received', 0)} chars discarded)"
            )
            if cut_info.get("partial_preview"):
                st.caption("Discarded partial output preview:")
                st.code(cut_info["partial_preview"])

            state_file = r.get("saved_state_file")
            state_path = INTERRUPT_DIR / state_file if state_file else None
            if state_path and state_path.exists():
                st.caption("State reloaded from disk after restart:")
                st.json(json.loads(state_path.read_text(encoding="utf-8")))
            else:
                st.caption("Saved-state snapshot file is not present locally.")

            steps = load_steps(r["run_id"])
            if steps:
                st.caption("Executed tool steps:")
                for step in steps:
                    phase = "before cut" if step["step_number"] <= (r.get("cut_at_step") or 0) else "after restart"
                    ok = "✅" if step["result"]["success"] else "❌"
                    fault = f" · ⚡ `{step['fault']}`" if step.get("fault") else ""
                    st.markdown(
                        f"- **Step {step['step_number']}** ({phase}) — `{step['tool']}` {ok}{fault}"
                    )


if __name__ == "__main__":
    main()
