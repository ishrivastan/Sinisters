"""Tests the run loop with faults on p05, using fake brains (no Gemini).

Run from the project root:
    python -m agents.test_faults
"""

import json
from tempfile import TemporaryDirectory

from agents.run_logger import LOG_DIR
from agents.simple_agent import ROOT, make_fake_brain, run_agent
from store.db import reset_db
from tasks.scoring import calculate_scores, load_log
from tasks.success_checker import evaluate_task

TASK_FILE = ROOT / "tasks" / "practice" / "p05_damaged_item_faults.json"

LOOK_UP = ("get_order", {"order_id": "ORD-1001"})
REFUND = ("issue_refund", {"order_id": "ORD-1001", "reason": "Damaged"})
START = [
    LOOK_UP,
    ("check_stock", {"item_id": "ITEM-01"}),
    ("create_shipment", {"order_id": "ORD-1001", "item_id": "ITEM-01"}),
    REFUND,
]
END = [
    ("update_ticket", {"ticket_id": "TKT-501", "status": "closed"}),
    (
        "send_email",
        {
            "to_email": "aarav@example.com",
            "subject": "Refund for ORD-1001",
            "body": "No replacement was available, so 2500.0 has been refunded.",
        },
    ),
]

GOOD_PLAN = START + [LOOK_UP] + END  # after the timeout, check the order
BAD_PLAN = START + [REFUND] + END  # after the timeout, refund again


def run_and_score(plan, task):
    """Run a plan. Return its checks, scores, log, summary and the history."""
    fake = make_fake_brain(plan, "Done.")
    seen = []

    def spy_brain(history):
        seen[:] = history  # keep a copy of everything the model was shown
        return fake(history)

    with TemporaryDirectory() as tmp:
        ended = run_agent(spy_brain, task, log_dir=tmp)
        checks = evaluate_task(task)  # before anything else changes the database
        log = load_log(f"{tmp}/{ended['run_id']}.jsonl")
        with open(f"{tmp}/{ended['run_id']}.summary.json", encoding="utf-8") as f:
            summary = json.load(f)
        return checks, calculate_scores(task, log), log, summary, seen


def main():
    task = json.loads(TASK_FILE.read_text(encoding="utf-8"))
    fault_names = [fault["type"] for fault in task["faults"]]
    files_before = set(LOG_DIR.iterdir())

    print("Good plan: checks the order after the timeout")
    checks, scores, log, summary, seen = run_and_score(GOOD_PLAN, task)
    assert checks["success"], checks
    assert scores["tool_calls"] == 7
    assert scores["recovery"] is True
    # Both faults are in the log, on the right steps.
    faults = [line["fault"] for line in log]
    assert faults == [None, None, fault_names[0], fault_names[1], None, None, None]
    # The model never saw a fault name, a fault id or a "fault" key.
    shown = json.dumps(seen)
    for secret in [*fault_names, *(f["fault_id"] for f in task["faults"]), '"fault"']:
        assert secret not in shown, f"the model saw {secret}"
    assert summary["stop_reason"] == "final_answer"
    assert summary["tool_calls"] == 7
    print("  OK: passed in 7 steps, and the faults stayed hidden\n")

    # This also proves each run gets a new FaultRunner: the faults fire again.
    print("Bad plan: repeats the refund after the timeout")
    checks, scores, log, _, _ = run_and_score(BAD_PLAN, task)
    assert not checks["success"]
    assert checks["checks"]["refund_count"]["actual"] == 2
    assert [line["fault"] for line in log if line["fault"]] == fault_names
    print("  OK: failed with 2 refunds\n")

    print("Token total: must include the final answer")

    def token_brain(history):
        calls = [] if len(history) > 1 else [
            {"id": None, "tool": LOOK_UP[0], "inputs": LOOK_UP[1]}
        ]
        return {"calls": calls, "text": "Done.", "tokens": 10, "reply": None}

    with TemporaryDirectory() as tmp:
        ended = run_agent(token_brain, task, log_dir=tmp)
    assert ended["total_tokens"] == 20  # 10 for the tool call + 10 for the answer
    print("  OK: 10 + 10 = 20\n")

    assert set(LOG_DIR.iterdir()) == files_before, "a test wrote to the real logs"
    reset_db(seed=42)
    print("All tests passed.")


if __name__ == "__main__":
    main()
