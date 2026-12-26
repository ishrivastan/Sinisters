"""Run private held-out evaluations for both agents."""

import argparse
import json
import hashlib

from agents.run_all import (
    ROOT,
    list_jobs,
    load_results,
    find_result,
    is_finished,
    estimate_calls,
    run_jobs,
    print_report,
    make_client,
    make_gemini_brain,
    make_planning_brain,
)


TASK_DIR = ROOT / "tasks" / "held_out"

PRIVATE_DIR = TASK_DIR / "evaluation"

RESULTS_FILE = PRIVATE_DIR / "results_held_out.json"

LOG_DIR = PRIVATE_DIR / "logs"


def verify_integrity():
    manifest = TASK_DIR / "manifest.sha256"

    expected = manifest.read_text(
        encoding="utf-8"
    ).splitlines()

    actual = [
        hashlib.sha256(path.read_bytes()).hexdigest()
        + "  "
        + path.name
        for path in sorted(TASK_DIR.glob("*.json"))
    ]

    if expected != actual:
        raise SystemExit(
            "Integrity FAIL: held-out tasks have changed."
        )

    print("Held-out integrity: PASS")


def main():
    parser = argparse.ArgumentParser(
        description="Run private held-out evaluations."
    )

    parser.add_argument(
        "--trials",
        type=int,
        default=3
    )

    parser.add_argument(
        "--dry-run",
        action="store_true"
    )

    args = parser.parse_args()

    if args.trials < 1:
        raise SystemExit("Trials must be at least 1.")

    verify_integrity()

    files = sorted(TASK_DIR.glob("*.json"))

    if len(files) != 3:
        raise SystemExit(
            "Expected exactly three held-out tasks."
        )

    tasks = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in files
    ]

    jobs = list_jobs(tasks, args.trials)

    results = load_results(RESULTS_FILE)

    todo = [
        job for job in jobs
        if not is_finished(find_result(results, *job))
    ]

    likely, most = estimate_calls(todo)

    print(f"Tasks: {len(tasks)}")
    print(f"Trials per agent: {args.trials}")
    print(f"Total runs: {len(jobs)}")
    print(f"Remaining runs: {len(todo)}")
    print(f"Estimated Gemini calls: {likely}")
    print(f"Runner upper estimate: {most}")
    print(f"Results file: {RESULTS_FILE}")
    print(f"Log directory: {LOG_DIR}")

    if args.dry_run:
        print("\nDry run complete. No API calls made.")
        return

    if todo:
        answer = input("\nStart evaluation? [y/N] ")

        if answer.strip().lower() != "y":
            print("Evaluation cancelled.")
            return

        LOG_DIR.mkdir(parents=True, exist_ok=True)

        client = make_client()

        brains = {
            "simple": lambda: make_gemini_brain(client),
            "planning": lambda: make_planning_brain(client),
        }

        finished = run_jobs(
            jobs,
            brains,
            results_file=RESULTS_FILE,
            log_dir=LOG_DIR
        )

        if not finished:
            print(
                "\nGemini limit reached. "
                "Run the same command later to resume."
            )

    print_report(
        jobs,
        load_results(RESULTS_FILE)
    )


if __name__ == "__main__":
    main()