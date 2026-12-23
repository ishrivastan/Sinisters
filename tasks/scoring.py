
import argparse
import json
from pathlib import Path

from tasks.success_checker import evaluate_task
from tasks.memory_checker import evaluate_memory
from tasks.reproducibility import test_reproducibility


# Load execution logs
def load_log(log_path):
    with open(log_path, "r", encoding="utf-8") as file:
        return [
            json.loads(line)
            for line in file
            if line.strip()
        ]


# Detect unnecessary actions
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

        # A fault may require verification or retry
        if fault is not None:
            seen_reads.clear()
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

            # A write may change the database state
            seen_reads.clear()

    return unnecessary


# Calculate agent performance scores
def calculate_scores(task, logs):

    if not logs:
        raise ValueError("Execution log is empty")

    run_id = logs[0]["run_id"]

    # Validate execution logs
    for entry in logs:
        if (
            entry["task_id"] != task["task_id"]
            or entry["seed"] != task["seed"]
            or entry["run_id"] != run_id
        ):
            raise ValueError("Task and execution log do not match")

    # 1. Task completion
    evaluation = evaluate_task(task)

    completed = evaluation["success"]
    total_calls = len(logs)
    shortest_steps = task["shortest_valid_steps"]

    # Count successful and failed tool calls
    successful_calls = sum(
        1 for entry in logs
        if entry["result"]["success"]
    )

    failed_calls = total_calls - successful_calls

    # 2. Planning efficiency
    efficiency = (
        round(shortest_steps / total_calls * 100, 2)
        if completed else None
    )

    # Detect exact repeated calls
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

    # 3. Unnecessary action detection
    unnecessary = detect_unnecessary_actions(logs)

    unnecessary_rate = round(
        len(unnecessary) / total_calls * 100, 2
    )

    # Detect faults encountered during execution
    faults = [
        entry["fault"]
        for entry in logs
        if entry.get("fault") is not None
    ]

    # 4. Fault recovery
    recovery = completed if faults else None

    # Logged token consumption
    logged_tokens = sum(
        entry.get("tokens", 0)
        for entry in logs
    )

    # 5. Memory-related outcome evaluation
    memory_result = evaluate_memory(evaluation)

    # 6. World reproducibility
    reproducibility_result = test_reproducibility(
        seed=task["seed"],
        trials=3
    )

    # Return complete score report
    return {
        "run_id": run_id,
        "task_id": task["task_id"],
        "agent": logs[0]["agent"],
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
        "recovery": recovery,

        "logged_tokens": logged_tokens,

        "memory": memory_result,
        "reproducibility": reproducibility_result
    }


# Command-line interface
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

    scores = calculate_scores(task, logs)

    print(json.dumps(scores, indent=4))


if __name__ == "__main__":
    main()
