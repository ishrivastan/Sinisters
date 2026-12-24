"""Saves one JSON line per tool call, plus a short summary of each run."""

import json
from datetime import datetime, timezone
from pathlib import Path

LOG_DIR = Path(__file__).parent.parent / "logs"


def log_step(*, run_id, task_id, agent, seed, step_number,
             tool, inputs, result, fault=None, tokens=0, log_dir=LOG_DIR):
    """Add one line to <log_dir>/<run_id>.jsonl and return it as a dict.

    `result` is what the agent saw. `fault` is what we broke on purpose:
    it is for the scorer and dashboard, so never send it to the agent.
    """
    line = {
        "run_id": run_id,
        "task_id": task_id,
        "agent": agent,
        "seed": seed,
        "step_number": step_number,
        "tool": tool,
        "inputs": inputs,
        "result": result,
        "fault": fault,
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tokens": tokens,
    }
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    with open(log_dir / f"{run_id}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    return line


def save_summary(summary, log_dir=LOG_DIR):
    """Write <log_dir>/<run_id>.summary.json, once at the end of a run.

    The step log has no line for the final answer, so its tokens are only here.
    """
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / f"{summary['run_id']}.summary.json"
    path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
