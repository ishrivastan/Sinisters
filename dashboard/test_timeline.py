"""Tests the timeline page on the sample log and a made-up run.

Run from the project root:
    python -m dashboard.test_timeline
"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from streamlit.testing.v1 import AppTest

from dashboard.timeline import ROOT, SAMPLE_LOG, build_timeline, load_run, load_scores


def test_scores():
    """Scores come from both result files, and either file may be missing."""
    def result(run_id, scores):
        return {"run": {"run_id": run_id}, "scores": scores}

    failed, passed = {"task_completion": False}, {"task_completion": True}
    with TemporaryDirectory() as tmp:
        assert load_scores(tmp) == {}
        before = [result("old", failed), result("gemini-error", None)]
        (Path(tmp) / "results_before.json").write_text(json.dumps(before), encoding="utf-8")
        assert load_scores(tmp) == {"old": failed}
        (Path(tmp) / "results.json").write_text(
            json.dumps([result("new", passed)]), encoding="utf-8")
        assert load_scores(tmp) == {"old": failed, "new": passed}


def main():
    test_scores()

    steps, summary = load_run(SAMPLE_LOG)
    assert summary == {} and len(build_timeline(steps, summary)) == 7

    summary = {
        "stop_reason": "final_answer", "error": None, "final": "Done.",
        "customer_messages": [
            {"after_step": 0, "text": "Refund please"},
            {"after_step": 1, "text": "No, a replacement"},
        ],
    }
    events = build_timeline(steps[:2], summary)
    assert [e["kind"] for e in events] == ["customer", "tool", "customer", "tool", "final"]
    assert [e["changed"] for e in events if e["kind"] == "customer"] == [False, True]

    stopped = {"stop_reason": "tool_call_limit", "error": None, "final": None}
    assert build_timeline(steps, stopped)[-1]["text"] == "tool_call_limit"

    # Open the real page, alone and then comparing two runs.
    app = AppTest.from_file(str(ROOT / "dashboard" / "timeline.py"), default_timeout=30).run()
    assert not app.exception, app.exception
    app.selectbox[1].select_index(len(app.selectbox[1].options) - 1).run()
    assert not app.exception, app.exception
    assert len(app.metric) == 6  # 3 numbers for each run
    assert any("Injected fault" in w.value for w in app.warning)
    print("All tests passed.")


if __name__ == "__main__":
    main()
