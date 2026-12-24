"""Tests run_all's scoring, saving and resuming with fake brains (no Gemini).

Run from the project root:
    python -m agents.test_run_all
"""

from tempfile import TemporaryDirectory

from agents.run_all import (
    estimate_calls,
    find_result,
    list_jobs,
    load_results,
    print_report,
    run_jobs,
)
from agents.simple_agent import fake_brain, make_fake_brain
from agents.test_planning import load_task
from store.db import reset_db


def broken_brain(message):
    def brain(history):
        raise RuntimeError(message)

    return brain


def main():
    task = load_task("p04_cancellation")
    jobs = list_jobs([task], trials=2)
    assert len(jobs) == 4
    assert estimate_calls(jobs) == (2 * 5 + 2 * 6, 2 * 15 + 2 * 16)

    started = []  # which agents really ran

    def brains(simple, planning):
        def maker(name, brain):
            return lambda: started.append(name) or brain
        return {"simple": maker("simple", simple), "planning": maker("planning", planning)}

    with TemporaryDirectory() as tmp:
        file = f"{tmp}/results.json"

        def go(simple, planning):
            started.clear()
            done = run_jobs(jobs, brains(simple, planning), file, tmp)
            return done, load_results(file)

        print("== The limit stops the batch, and is not an agent failure")
        limit = broken_brain("Gemini is rate limited or overloaded (error 429).")
        done, results = go(fake_brain, limit)
        assert not done and started == ["simple", "planning"]
        assert [r["status"] for r in results] == ["scored", "gemini_error"]
        assert results[0]["scores"]["task_completion"] and results[1]["scores"] is None

        print("== Resume skips the finished run and retries the broken one")
        lazy = make_fake_brain([], "All done!")  # claims success, uses no tools
        done, results = go(fake_brain, lazy)
        assert done and started == ["planning", "simple", "planning"]
        assert len(results) == 4 and all(r["status"] == "scored" for r in results)
        # Doing nothing is a real agent failure.
        assert [r["scores"]["task_completion"] for r in results
                if r["agent"] == "planning"] == [False, False]

        print("== A third time, nothing runs")
        done, results = go(fake_brain, lazy)
        assert done and started == []

        print("== A changed task makes the old result outdated")
        changed = {**task, "customer_message": "Something else"}
        assert find_result(results, changed, "simple", 1) is None
        print_report(jobs, results)

    with TemporaryDirectory() as tmp:
        print("\n== Any other Gemini error is listed, and the batch carries on")
        file = f"{tmp}/results.json"
        done = run_jobs(jobs, brains(fake_brain, broken_brain("bad reply")), file, tmp)
        results = load_results(file)
        assert done and len(results) == 4
        assert [r["status"] for r in results].count("gemini_error") == 2
        print_report(jobs, results)

    reset_db(seed=42)
    print("\nAll tests passed.")


if __name__ == "__main__":
    main()
