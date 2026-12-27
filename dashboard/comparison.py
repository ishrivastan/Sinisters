import json
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = ROOT / "logs"

HELD_OUT_FILE = ROOT / "tasks" / "held_out" / "evaluation" / "results_held_out.json"

AGENTS = ["simple", "planning"]


def load_results(filename):
    path = LOG_DIR / filename

    return read_results(path)


def read_results(path):
    path = Path(path)

    if not path.exists():
        return []

    return json.loads(path.read_text(encoding="utf-8"))


def load_held_out_results():
    return read_results(HELD_OUT_FILE)


def average(values):
    valid = [v for v in values if v is not None]

    if not valid:
        return None

    return round(sum(valid) / len(valid), 2)


def percentage(passed, total):
    if total == 0:
        return None

    return round(passed / total * 100, 2)


def format_value(value, suffix=""):
    if value is None:
        return "N/A"

    return f"{value:,.2f}{suffix}"


def summarize(results, agent):
    selected = [
        r for r in results
        if r["agent"] == agent
    ]

    valid = [
        r for r in selected
        if r["status"] == "scored" and r.get("scores")
    ]

    scores = [r["scores"] for r in valid]

    completed = sum(
        s.get("task_completion", False)
        for s in scores
    )

    passed_checks = sum(
        s.get("passed_checks", 0)
        for s in scores
    )

    total_checks = sum(
        s.get("total_checks", 0)
        for s in scores
    )

    memory = [
        s["memory"] for s in scores
        if s.get("memory")
    ]

    memory_passed = sum(
        m.get("passed_checks", 0)
        for m in memory
    )

    memory_total = sum(
        m.get("total_checks", 0)
        for m in memory
    )

    recovery = [
        s["recovery"] for s in scores
        if s.get("recovery") is not None
    ]

    tokens = [
        r["run"].get("total_tokens")
        for r in valid
    ]

    return {
        "runs": len(valid),
        "excluded_runs": len(selected) - len(valid),
        "completed": completed,
        "completion_rate": percentage(
            completed, len(valid)
        ),
        "passed_checks": passed_checks,
        "total_checks": total_checks,
        "check_rate": percentage(
            passed_checks, total_checks
        ),
        "memory_score": percentage(
            memory_passed, memory_total
        ),
        "memory_passed": memory_passed,
        "memory_total": memory_total,
        "planning_efficiency": average([
            s.get("planning_efficiency")
            for s in scores
        ]),
        "average_tool_calls": average([
            s.get("tool_calls")
            for s in scores
        ]),
        "average_tokens": average(tokens),
        "total_tokens": sum(
            t for t in tokens if t is not None
        ),
        "recovery_rate": percentage(
            sum(recovery), len(recovery)
        ),
        "recovery_passed": sum(recovery),
        "recovery_total": len(recovery),
        "unnecessary_actions": sum(
            s.get("unnecessary_actions", 0)
            for s in scores
        ),
        "average_unnecessary_rate": average([
            s.get("unnecessary_action_rate")
            for s in scores
        ]),
    }


def show_overview(results):
    st.header("Overall Performance")

    columns = st.columns(2)

    for column, agent in zip(columns, AGENTS):
        metrics = summarize(results, agent)

        with column.container(border=True):
            st.subheader(f"{agent.title()} Agent")

            st.metric(
                "Task Completion",
                format_value(
                    metrics["completion_rate"], "%"
                )
            )

            st.caption(
                f'{metrics["completed"]}/{metrics["runs"]}'
                " runs passed"
            )

            left, right = st.columns(2)

            left.metric(
                "Memory Score",
                format_value(
                    metrics["memory_score"], "%"
                )
            )

            right.metric(
                "Planning Efficiency",
                format_value(
                    metrics["planning_efficiency"], "%"
                )
            )

            left.metric(
                "Average Tool Calls",
                format_value(
                    metrics["average_tool_calls"]
                )
            )

            right.metric(
                "Average Tokens",
                format_value(
                    metrics["average_tokens"]
                )
            )

            left.metric(
                "Fault Recovery",
                format_value(
                    metrics["recovery_rate"], "%"
                )
            )

            right.metric(
                "Unnecessary Actions",
                metrics["unnecessary_actions"]
            )

            st.caption(
                f'Fault recovery: '
                f'{metrics["recovery_passed"]}/'
                f'{metrics["recovery_total"]}'
                " applicable runs"
            )

            st.caption(
                f'Excluded or unscored runs: '
                f'{metrics["excluded_runs"]}'
            )


def show_comparison(results):
    st.header("Performance Comparison")

    simple = summarize(results, "simple")
    planning = summarize(results, "planning")

    metrics = [
        ("Completion Rate", "completion_rate", "%"),
        ("Check Pass Rate", "check_rate", "%"),
        ("Memory Score", "memory_score", "%"),
        ("Planning Efficiency", "planning_efficiency", "%"),
        ("Fault Recovery", "recovery_rate", "%"),
        ("Average Tool Calls", "average_tool_calls", ""),
        ("Average Tokens", "average_tokens", ""),
        ("Total Tokens", "total_tokens", ""),
        ("Unnecessary Actions", "unnecessary_actions", ""),
        (
            "Average Unnecessary Action Rate",
            "average_unnecessary_rate",
            "%"
        ),
    ]

    rows = []

    for label, key, suffix in metrics:
        rows.append({
            "Metric": label,
            "Simple Agent": format_value(
                simple[key], suffix
            ),
            "Planning Agent": format_value(
                planning[key], suffix
            ),
        })

    st.dataframe(
        pd.DataFrame(rows),
        hide_index=True,
        width="stretch"
    )


def show_charts(results):
    st.header("Performance Charts")

    summary = {
        agent: summarize(results, agent)
        for agent in AGENTS
    }

    def draw_chart(title, key):
        st.subheader(title)

        data = pd.DataFrame({
            "Agent": [
                agent.title() for agent in AGENTS
            ],
            "Value": [
                summary[agent][key]
                for agent in AGENTS
            ],
        }).dropna(subset=["Value"])

        if data.empty:
            st.info("No applicable results.")
            return

        st.bar_chart(
            data,
            x="Agent",
            y="Value",
            color="Agent"
        )

    left, right = st.columns(2)

    with left:
        draw_chart(
            "Task Completion (%)",
            "completion_rate"
        )

        draw_chart(
            "Average Tool Calls",
            "average_tool_calls"
        )

        draw_chart(
            "Memory Score (%)",
            "memory_score"
        )

    with right:
        draw_chart(
            "Average Tokens",
            "average_tokens"
        )

        draw_chart(
            "Planning Efficiency (%)",
            "planning_efficiency"
        )

        draw_chart(
            "Fault Recovery (%)",
            "recovery_rate"
        )


def show_task_results(results, private=False):
    st.header("Individual Task Results")

    rows = []

    for result in results:
        scores = result.get("scores") or {}
        run = result.get("run") or {}
        memory = scores.get("memory") or {}

        if result["status"] != "scored":
            status = result["status"]
        elif scores.get("task_completion"):
            status = "PASS"
        else:
            status = "FAIL"

        recovery = scores.get("recovery")

        if recovery is None:
            recovery_text = "N/A"
        elif recovery:
            recovery_text = "Recovered"
        else:
            recovery_text = "Failed"

        rows.append({
            "Task": result["task_id"],
            "Agent": result["agent"].title(),
            "Trial": result.get("trial"),
            "Result": status,
            "Checks": (
                f'{scores.get("passed_checks", "-")}/'
                f'{scores.get("total_checks", "-")}'
            ),
            "Tool Calls": scores.get("tool_calls"),
            "Tokens": run.get("total_tokens"),
            "Memory (%)": memory.get("score"),
            "Efficiency (%)": scores.get(
                "planning_efficiency"
            ),
            "Recovery": recovery_text,
            "Unnecessary Actions": scores.get(
                "unnecessary_actions"
            ),
        })

    if not rows:
        st.info("No task results available.")
        return

    df = pd.DataFrame(rows)

    st.dataframe(
        df,
        hide_index=True,
        width="stretch"
    )

    if private:
        st.warning("Private evaluation data: do not commit or share this CSV.")

    st.download_button(
        "Download Results as CSV",
        data=df.to_csv(index=False),
        file_name=("private_held_out_comparison.csv" if private else "agent_comparison.csv"),
        mime="text/csv"
    )


def show_tuning_comparison(before, after):
    st.header("Before and After Tuning")

    if not before or not after:
        st.info("Both result files are required.")
        return

    rows = []

    for agent in AGENTS:
        for label, results in [
            ("Before", before),
            ("After", after)
        ]:
            metrics = summarize(results, agent)

            rows.append({
                "Agent": agent.title(),
                "Stage": label,
                "Tasks Passed": (
                    f'{metrics["completed"]}/'
                    f'{metrics["runs"]}'
                ),
                "Completion (%)": metrics[
                    "completion_rate"
                ],
                "Checks Passed": (
                    f'{metrics["passed_checks"]}/'
                    f'{metrics["total_checks"]}'
                ),
                "Average Calls": metrics[
                    "average_tool_calls"
                ],
                "Average Tokens": metrics[
                    "average_tokens"
                ],
            })

    df = pd.DataFrame(rows)

    st.dataframe(
        df,
        hide_index=True,
        width="stretch"
    )

    chart_data = df.pivot(
        index="Agent",
        columns="Stage",
        values="Average Tokens"
    )

    st.subheader("Token Consumption Before and After")

    st.bar_chart(chart_data)

    st.caption(
        "These practice tasks were used for tuning. "
        "One trial per task is insufficient to "
        "establish which agent is generally better."
    )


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


def main():
    st.set_page_config(
        page_title="Store World - Agent Evaluation",
        page_icon="📊",
        layout="wide"
    )

    st.markdown(UI_STYLE, unsafe_allow_html=True)
    st.title("Store World")
    st.caption(
        "AI Agent Evaluation Dashboard · Simulation-Based Evaluation of Long-Running AI Agents"
    )
    st.markdown(
        '<div class="sinisters-pills">'
        '<span class="sinisters-pill">PS04 Benchmark</span>'
        '<span class="sinisters-pill">SQLite State Grading</span>'
        '<span class="sinisters-pill">Simple vs. Planning</span>'
        '<span class="sinisters-pill">Seed Replay</span>'
        '</div>',
        unsafe_allow_html=True,
    )

    try:
        after = load_results("results.json")
        before = load_results("results_before.json")
    except (OSError, ValueError) as error:
        st.error(f"Unable to load results: {error}")
        return

    dataset = st.sidebar.selectbox(
        "Evaluation Dataset",
        ["After Tuning", "Before Tuning", "Held-out — Final evaluation"]
    )

    private = dataset == "Held-out — Final evaluation"
    if private:
        try:
            results = load_held_out_results()
        except (OSError, ValueError) as error:
            st.error(f"Unable to load private results: {error}")
            return
        st.info("Private local evaluation. Do not share task-level results.")
    else:
        results = after if dataset == "After Tuning" else before

    if not results:
        st.warning("No local held-out results found." if private else "No evaluation results found.")
        return

    task_ids = sorted({
        r["task_id"] for r in results
    })

    selected_tasks = st.sidebar.multiselect(
        "Select Tasks",
        task_ids,
        default=task_ids,
        key=f"tasks_{dataset}"
    )

    filtered = [
        r for r in results
        if r["task_id"] in selected_tasks
    ]

    st.sidebar.metric(
        "Selected Tasks",
        len(selected_tasks)
    )

    st.sidebar.metric(
        "Evaluation Runs",
        len(filtered)
    )

    if not filtered:
        st.warning("Select at least one task.")
        return

    overview, charts, tasks, tuning = st.tabs([
        "Overview",
        "Charts",
        "Task Results",
        "Before vs After"
    ])

    with overview:
        show_overview(filtered)
        show_comparison(filtered)

    with charts:
        show_charts(filtered)

    with tasks:
        show_task_results(filtered, private=private)

    with tuning:
        if private:
            st.info("Tuning comparisons use practice data only, not held-out tasks.")
            show_tuning_comparison(before, after)
        else:
            show_tuning_comparison(
                [r for r in before if r["task_id"] in selected_tasks],
                [r for r in after if r["task_id"] in selected_tasks]
            )

    with st.expander("Evaluation Methodology"):
        st.markdown("""
- Task completion is based on database state checks.
- Memory measures correctness of task-specific details.
- Planning efficiency compares tool calls with the
  configured shortest valid path.
- Fault recovery includes only runs with recorded faults.
- Total tokens come from the complete run summary.
- API errors and unscored runs are excluded from averages.
- N/A means that a metric is unavailable or not applicable.
- Planning efficiency can exceed 100% if the configured
  shortest path is longer than the actual valid path.
- Memory scores do not establish persistence across restarts.
- Customer follow-up handling is reflected in task completion,
  not necessarily in fault recovery.
        """)


if __name__ == "__main__":
    main()
