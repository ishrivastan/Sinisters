from dashboard.comparison import (
    load_results,
    load_held_out_results,
    HELD_OUT_FILE,
    read_results,
    summarize,
    average,
    percentage,
    format_value,
)


def test_helpers():
    assert average([10, 20, None]) == 15
    assert average([]) is None
    assert average([None]) is None

    assert percentage(1, 2) == 50
    assert percentage(0, 0) is None

    assert format_value(None) == "N/A"

    print("PASS: Helper functions")


def test_practice_results():
    results = load_results("results.json")

    assert len(results) == 12

    simple = summarize(results, "simple")
    planning = summarize(results, "planning")

    for metrics in [simple, planning]:
        assert metrics["runs"] == 6
        assert metrics["completed"] == 6
        assert metrics["completion_rate"] == 100
        assert metrics["passed_checks"] == 55
        assert metrics["total_checks"] == 55
        assert metrics["memory_score"] == 100
        assert metrics["memory_total"] == 17
        assert metrics["planning_efficiency"] == 100
        assert metrics["recovery_total"] == 1
        assert metrics["recovery_rate"] == 100
        assert metrics["unnecessary_actions"] == 0
        assert metrics["excluded_runs"] == 0

    assert simple["total_tokens"] == 51654
    assert planning["total_tokens"] == 72823

    print("PASS: Saved practice results")


def test_empty_results():
    metrics = summarize([], "simple")

    assert metrics["runs"] == 0
    assert metrics["completion_rate"] is None
    assert metrics["memory_score"] is None
    assert metrics["recovery_rate"] is None
    assert metrics["average_tokens"] is None

    print("PASS: Empty results")


def test_api_error():
    results = [
        {
            "agent": "simple",
            "status": "gemini_error",
            "run": {"total_tokens": 100},
            "scores": None,
        }
    ]

    metrics = summarize(results, "simple")

    assert metrics["runs"] == 0
    assert metrics["excluded_runs"] == 1
    assert metrics["completion_rate"] is None
    assert metrics["average_tokens"] is None

    print("PASS: API errors excluded")


def test_failed_run():
    results = [
        {
            "agent": "simple",
            "status": "scored",
            "run": {"total_tokens": 500},
            "scores": {
                "task_completion": False,
                "passed_checks": 2,
                "total_checks": 8,
                "tool_calls": 15,
                "planning_efficiency": None,
                "memory": None,
                "recovery": False,
                "unnecessary_actions": 14,
                "unnecessary_action_rate": 93.33,
            },
        }
    ]

    metrics = summarize(results, "simple")

    assert metrics["runs"] == 1
    assert metrics["completed"] == 0
    assert metrics["completion_rate"] == 0
    assert metrics["check_rate"] == 25
    assert metrics["recovery_rate"] == 0
    assert metrics["unnecessary_actions"] == 14
    assert metrics["average_tokens"] == 500

    print("PASS: Failed run calculations")


def test_no_fault():
    results = [
        {
            "agent": "planning",
            "status": "scored",
            "run": {"total_tokens": 200},
            "scores": {
                "task_completion": True,
                "passed_checks": 8,
                "total_checks": 8,
                "tool_calls": 4,
                "planning_efficiency": 100,
                "memory": None,
                "recovery": None,
                "unnecessary_actions": 0,
            },
        }
    ]

    metrics = summarize(results, "planning")

    assert metrics["completion_rate"] == 100
    assert metrics["recovery_total"] == 0
    assert metrics["recovery_rate"] is None

    print("PASS: Recovery not applicable")


def test_private_loader():
    import tempfile
    from pathlib import Path
    import json

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "results.json"
        assert read_results(path) == []
        path.write_text(json.dumps([{"agent": "simple"}]), encoding="utf-8")
        assert read_results(path) == [{"agent": "simple"}]

    print("PASS: Private results loader")


def test_held_out_results():
    if not HELD_OUT_FILE.exists():
        print("SKIP: Private held-out results unavailable")
        return

    results = load_held_out_results()
    assert isinstance(results, list)
    keys = [(r["task_id"], r["agent"], r["trial"]) for r in results]
    assert len(keys) == len(set(keys))

    for agent in ("simple", "planning"):
        selected = [r for r in results if r["agent"] == agent]
        metrics = summarize(results, agent)
        assert metrics["runs"] + metrics["excluded_runs"] == len(selected)
        valid = [r for r in selected if r["status"] == "scored" and r.get("scores")]
        assert metrics["total_tokens"] == sum(
            r["run"]["total_tokens"] for r in valid
            if r["run"].get("total_tokens") is not None
        )

    print("PASS: Private held-out result consistency")


if __name__ == "__main__":
    test_helpers()
    test_practice_results()
    test_empty_results()
    test_api_error()
    test_failed_run()
    test_no_fault()
    test_private_loader()
    test_held_out_results()

    print("\nAll comparison dashboard tests passed.")
