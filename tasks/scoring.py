
import argparse
import json
from pathlib import Path

from tasks.success_checker import evaluate_task
from tasks.memory_checker import evaluate_memory
from tasks.reproducibility import test_reproducibility


def load_log(log_path):
    with open(log_path, "r", encoding="utf-8") as file:
        return [
            json.loads(line)
            for line in file
            if line.strip()
        ]


def load_summary(log_path):
    summary_path = Path(log_path).with_suffix(".summary.json")

    if not summary_path.exists():
        return None

    return json.loads(
        summary_path.read_text(encoding="utf-8")
    )


def detect_unnecessary_actions(logs):
    read_tools = {"get_order", "check_stock"}

    seen_reads = set()
    successful_writes = set()
    unnecessary = []

    for entry in logs:
        tool = entry["tool"]

        signature = (
            tool,
            json.dumps(entry["inputs"], sort_keys=True)
        )

        success = entry["result"]["success"]
        fault = entry.get("fault")

        if fault is not None:
            seen_reads.clear()

            # This fault occurs after a successful refund.
            if fault == "timeout_after_refund":
                successful_writes.add(signature)

            continue

        if not success:
            continue

        if tool in read_tools:
            if signature in seen_reads:
                unnecessary.append(entry["step_number"])

            seen_reads.add(signature)

        else:
            if signature in successful_writes:
                unnecessary.append(entry["step_number"])

            successful_writes.add(signature)
            seen_reads.clear()

    return unnecessary


def calculate_scores(task, logs, summary=None):

    if not logs:
        raise ValueError("Execution log is empty")

    run_id = logs[0]["run_id"]
    agent = logs[0]["agent"]

    for entry in logs:
        if (
            entry["task_id"] != task["task_id"]
            or entry["seed"] != task["seed"]
            or entry["run_id"] != run_id
            or entry["agent"] != agent
        ):
            raise ValueError("Task and execution log do not match")

    evaluation = evaluate_task(task)

    completed = evaluation["success"]
    total_calls = len(logs)
    shortest_steps = task["shortest_valid_steps"]

    successful_calls = sum(
        1 for entry in logs
        if entry["result"]["success"]
    )

    failed_calls = total_calls - successful_calls

    efficiency = (
        round(shortest_steps / total_calls * 100, 2)
        if completed else None
    )

    seen_calls = set()
    repeated_calls = 0

    for entry in logs:
        signature = (
            entry["tool"],
            json.dumps(entry["inputs"], sort_keys=True)
        )

        if signature in seen_calls:
            repeated_calls += 1

        seen_calls.add(signature)

    repetition_rate = round(
        repeated_calls / total_calls * 100, 2
    )

    unnecessary = detect_unnecessary_actions(logs)

    unnecessary_rate = round(
        len(unnecessary) / total_calls * 100, 2
    )

    faults = [
        entry["fault"]
        for entry in logs
        if entry.get("fault") is not None
    ]

    recovery = completed if faults else None

    logged_tokens = sum(
        entry.get("tokens", 0)
        for entry in logs
    )

    total_tokens = None

    if summary is not None:
        if (
            summary["run_id"] != run_id
            or summary["task_id"] != task["task_id"]
            or summary["agent"] != agent
            or summary["seed"] != task["seed"]
            or summary["tool_calls"] != total_calls
        ):
            raise ValueError("Run summary does not match execution log")

        total_tokens = summary["total_tokens"]

    memory_result = evaluate_memory(evaluation)

    reproducibility_result = test_reproducibility(
        seed=task["seed"],
        trials=3
    )

    return {
        "run_id": run_id,
        "task_id": task["task_id"],
        "agent": agent,
        "seed": task["seed"],

        "task_completion": completed,
        "passed_checks": evaluation["passed_checks"],
        "total_checks": evaluation["total_checks"],

        "tool_calls": total_calls,
        "successful_calls": successful_calls,
        "failed_calls": failed_calls,

        "shortest_valid_steps": shortest_steps,
        "planning_efficiency": efficiency,

        "repeated_calls": repeated_calls,
        "repetition_rate": repetition_rate,

        "unnecessary_actions": len(unnecessary),
        "unnecessary_action_steps": unnecessary,
        "unnecessary_action_rate": unnecessary_rate,

        "faults_encountered": len(faults),
        "fault_types": faults,
        "recovery": recovery,

        "logged_tokens": logged_tokens,
        "total_tokens": total_tokens,

        "memory": memory_result,
        "reproducibility": reproducibility_result
    }


def main():
    parser = argparse.ArgumentParser(
        description="Evaluate AI agent performance"
    )

    parser.add_argument(
        "task",
        help="Path to the task JSON file"
    )

    parser.add_argument(
        "log",
        help="Path to the execution JSONL file"
    )

    args = parser.parse_args()

    task = json.loads(
        Path(args.task).read_text(encoding="utf-8")
    )

    logs = load_log(args.log)
    summary = load_summary(args.log)

    scores = calculate_scores(task, logs, summary)

    print(json.dumps(scores, indent=4))


if __name__ == "__main__":
    main()
