
"""Runs both agents on every task in a folder, then compares them.

Run from the project root:
    python -m agents.run_all tasks/practice
    python -m agents.run_all tasks/practice --trials 3

It shows the estimated number of Gemini calls and asks before starting.
If Gemini's limit stops it, run the same command again: finished runs are skipped.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

from agents.planning_agent import make_planning_brain
from agents.run_logger import LOG_DIR
from agents.simple_agent import (
    MAX_TOOL_CALLS,
    ROOT,
    make_client,
    make_gemini_brain,
    run_agent,
)
from tasks.scoring import calculate_scores, load_log
from tasks.success_checker import evaluate_task

RESULTS_FILE = LOG_DIR / "results.json"
AGENTS = ("simple", "planning")


# ---------- Saving and resuming ----------

def get_version(task):
    """Generate a version based on task and evaluation code."""
    text = json.dumps(task, sort_keys=True)

    for folder in ("agents", "tasks", "store"):
        for path in sorted((ROOT / folder).glob("*.py")):
            if path.name.startswith("test_"):
                continue

            text += str(path.relative_to(ROOT))
            text += path.read_text(encoding="utf-8")

    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def load_results(path):
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def save_results(results, path):
    """Write to a second file, then swap, so a crash cannot leave half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(
        json.dumps(results, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )
    temp.replace(path)


def list_jobs(tasks, trials):
    """Every (task, agent, trial) to run."""
    return [
        (task, agent, trial)
        for trial in range(1, trials + 1)
        for task in tasks
        for agent in AGENTS
    ]


def find_result(results, task, agent, trial):
    """Return the saved result of a job, or None if it is missing or outdated."""
    wanted = (task["task_id"], agent, trial, get_version(task))

    for r in results:
        if (r["task_id"], r["agent"], r["trial"], r["version"]) == wanted:
            return r

    return None


def is_finished(result):
    # A run that Gemini broke is not finished, so it is tried again.
    return result is not None and result["status"] == "scored"


# ---------- Running ----------

def run_one(task, agent, trial, brain, log_dir):
    """Run and score one job."""
    ended = run_agent(brain, task, agent=agent, log_dir=log_dir)

    result = {
        "task_id": task["task_id"],
        "agent": agent,
        "trial": trial,
        "version": get_version(task),
        "status": "scored",
        "run": ended,
        "scores": None,
    }

    if ended["stop_reason"] == "brain_error":
        # The model call failed, so this says nothing about the agent.
        result["status"] = "gemini_error"
        return result

    # Score now, because the next run resets the database.
    log_file = Path(log_dir) / f"{ended['run_id']}.jsonl"

    if log_file.exists():
        result["scores"] = calculate_scores(
            task,
            load_log(log_file),
            summary=ended
        )
    else:
        # No log means the agent used no tools.
        check = evaluate_task(task)

        result["scores"] = {
            "task_completion": check["success"],
            "passed_checks": check["passed_checks"],
            "total_checks": check["total_checks"],
            "tool_calls": 0,
        }

    return result


def run_jobs(jobs, brains, results_file=RESULTS_FILE, log_dir=LOG_DIR):
    """Run every unfinished job. Return False if Gemini's limit stopped it.

    `brains` maps an agent name to a function that makes a new brain.
    """
    results = load_results(results_file)

    for task, agent, trial in jobs:
        old = find_result(results, task, agent, trial)
        name = f"{task['task_id']} / {agent} / trial {trial}"

        if is_finished(old):
            print(f"skip {name}: already done")
            continue

        print(f"run {name}")

        new = run_one(task, agent, trial, brains[agent](), log_dir)

        # Replace any older result for this job, then save straight away.
        key = (task["task_id"], agent, trial)

        results = [
            r for r in results
            if (r["task_id"], r["agent"], r["trial"]) != key
        ]

        results.append(new)
        save_results(results, results_file)

        if new["status"] == "gemini_error":
            print(f"  Gemini error: {new['run']['error']}")

            if "rate limited or overloaded" in new["run"]["error"]:
                return False
        else:
            print(
                f"  {'PASS' if new['scores']['task_completion'] else 'FAIL'}"
            )

    return True


# ---------- Estimate and report ----------

def estimate_calls(jobs):
    """Return (likely, most) Gemini calls. Waiting and retrying adds more."""
    likely = most = 0

    for task, agent, _ in jobs:
        plan = 1 if agent == "planning" else 0

        # Each later customer message means one more plan, and at most one
        # more early answer.
        later = len(task.get("follow_ups", []))

        likely += task["shortest_valid_steps"] + 1 + plan * (1 + later)
        most += MAX_TOOL_CALLS + later + plan * (1 + later)

    return likely, most


def average(numbers):
    return f"{sum(numbers) / len(numbers):.1f}" if numbers else "-"


def print_report(jobs, results):
    """Print one row per task and agent, then totals, then Gemini errors."""
    found = [find_result(results, *job) for job in jobs]

    scored = [r for r in found if is_finished(r)]

    errors = [
        r for r in found
        if r and r["status"] == "gemini_error"
    ]

    def row(name, agent, runs):
        passed = sum(r["scores"]["task_completion"] for r in runs)
        checks = sum(r["scores"]["passed_checks"] for r in runs)
        total = sum(r["scores"]["total_checks"] for r in runs)

        calls = average([r["run"]["tool_calls"] for r in runs])
        tokens = average([r["run"]["total_tokens"] for r in runs])

        print(
            f"{name:<26}{agent:<10}{f'{passed}/{len(runs)}':<8}"
            f"{f'{checks}/{total}':<9}{calls:<11}{tokens}"
        )

    print(
        f"\n{'task':<26}{'agent':<10}{'passed':<8}"
        f"{'checks':<9}{'avg calls':<11}avg tokens"
    )

    for task_id in dict.fromkeys(task["task_id"] for task, _, _ in jobs):
        for agent in AGENTS:
            row(
                task_id,
                agent,
                [
                    r for r in scored
                    if (r["task_id"], r["agent"]) == (task_id, agent)
                ]
            )

    for agent in AGENTS:
        row(
            "ALL",
            agent,
            [r for r in scored if r["agent"] == agent]
        )

    print(f"\nGemini errors (not counted above): {len(errors)}")

    for r in errors:
        print(
            f"  {r['task_id']} / {r['agent']} / "
            f"trial {r['trial']}: {r['run']['error']}"
        )

    print(f"Not run yet: {found.count(None)}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        description="Compare both agents on a folder."
    )

    parser.add_argument("folder", type=Path)
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument(
        "--yes",
        action="store_true",
        help="start without asking"
    )

    args = parser.parse_args()

    files = sorted(args.folder.glob("*.json"))

    if not files or args.trials < 1:
        raise SystemExit(
            "Need a folder with task files, and at least 1 trial."
        )

    tasks = [
        json.loads(f.read_text(encoding="utf-8"))
        for f in files
    ]

    jobs = list_jobs(tasks, args.trials)
    results = load_results(RESULTS_FILE)

    todo = [
        job for job in jobs
        if not is_finished(find_result(results, *job))
    ]

    likely, most = estimate_calls(todo)

    print(f"{len(todo)} of {len(jobs)} runs to do.")
    print(
        f"Gemini calls: about {likely}, at most {most} "
        "(more if Gemini is busy)."
    )

    if todo:
        if not args.yes and input("Start? [y/N] ").strip().lower() != "y":
            raise SystemExit("Not started.")

        client = make_client()

        brains = {
            "simple": lambda: make_gemini_brain(client),
            "planning": lambda: make_planning_brain(client),
        }

        if not run_jobs(jobs, brains):
            print(
                "\nStopped by Gemini's limit. "
                "Run the same command later to resume."
            )

    print_report(jobs, load_results(RESULTS_FILE))


if __name__ == "__main__":
    main()
