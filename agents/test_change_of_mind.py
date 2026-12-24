"""Tests a customer who changes their mind during a run, without Gemini.

Run from the project root:
    python -m agents.test_change_of_mind
"""

import json
from tempfile import TemporaryDirectory

from agents.planning_agent import REPLAN_RULE, PlanningBrain
from agents.simple_agent import make_fake_brain, run_agent
from agents.test_planning import load_task, read_timeout
from store.db import reset_db
from tasks.success_checker import evaluate_task

LOOK_UP = ("get_order", {"order_id": "ORD-1004"})
REFUND = ("issue_refund", {"order_id": "ORD-1004"})
REPLACE = ("create_shipment", {"order_id": "ORD-1004", "item_id": "ITEM-04"})
END = [
    ("update_ticket", {"ticket_id": "TKT-504", "status": "closed"}),
    ("send_email", {"to_email": "", "subject": "Update", "body": "All done."}),
]


def roles(history):
    return [entry["role"] for entry in history]


def run_simple(task, script):
    """Run a scripted simple agent. Return the result, checks and histories."""
    fake = make_fake_brain(script, "Done.")
    seen = []

    def spy(history):
        seen.append(json.loads(json.dumps(history)))
        return fake(history)

    with TemporaryDirectory() as tmp:
        ended = run_agent(spy, task, log_dir=tmp)
    return ended, evaluate_task(task), seen


def run_planning(task, script):
    """The same for the planning agent. Also returns what the planner saw."""
    seen, planned = [], []

    def planner(history):
        planned.append(json.loads(json.dumps(history)))
        text = f"plan number {len(planned)}"
        return {"calls": [], "text": text, "tokens": 5, "reply": None}

    def actor(history):
        seen.append(json.loads(json.dumps(history)))
        turn = len(seen) - 1
        calls = []
        if turn < len(script):
            calls = [{"id": None, "tool": script[turn][0], "inputs": script[turn][1]}]
        return {"calls": calls, "text": "Done.", "tokens": 10, "reply": None}

    with TemporaryDirectory() as tmp:
        ended = run_agent(PlanningBrain(planner, actor), task, "planning", tmp)
    return ended, evaluate_task(task), seen, planned


def main():
    task = load_task("p06_change_of_mind")
    new_text = task["follow_ups"][0]["message"]
    reset_db(seed=task["seed"])
    # Read the customer's email from the store, instead of typing it here.
    from store.tools import get_order
    END[1][1]["to_email"] = get_order("ORD-1004")["data"]["customer_email"]

    print("Listening to the new message passes")
    ended, checks, seen = run_simple(task, [LOOK_UP, REPLACE] + END)
    assert checks["success"], checks
    assert new_text not in json.dumps(seen[0])  # no hint before it is sent
    assert roles(seen[1]) == ["customer", "model", "tools", "customer"]
    assert [m["after_step"] for m in ended["customer_messages"]] == [0, 1]
    print("  OK\n")

    print("Ignoring it fails: refunded, no replacement")
    _, checks, _ = run_simple(task, [LOOK_UP, REFUND] + END)
    assert not checks["success"]
    assert checks["checks"]["refund_count"]["actual"] == 1
    print("  OK\n")

    print("The agent answers too early: the customer still gets to reply")
    ended, checks, seen = run_simple(task, [])
    assert roles(seen[1]) == ["customer", "model", "customer"]
    assert ended["stop_reason"] == "final_answer" and ended["tool_calls"] == 0
    print("  OK\n")

    print("Planning agent: writes a new plan from both messages and the notes")
    ended, checks, seen, planned = run_planning(task, [LOOK_UP, REPLACE] + END)
    assert checks["success"], checks
    assert len(planned) == 2
    assert roles(planned[1]) == ["customer", "customer", "notes"]
    assert REPLAN_RULE in planned[1][-1]["text"] and "step 1: get_order" in planned[1][-1]["text"]
    assert "plan number 1" in seen[0][-1]["text"]
    assert "plan number 2" in seen[1][-1]["text"]
    assert ended["total_tokens"] == 2 * 5 + 5 * 10  # 2 plans + 5 actor turns
    print("  OK\n")

    print("Message arrives while a read is being retried: neither is lost")
    slow = {**task, "faults": read_timeout(1)}
    ended, checks, seen, planned = run_planning(slow, [LOOK_UP, REPLACE] + END)
    assert checks["success"] and ended["tool_calls"] == 5 and len(planned) == 2
    assert roles(seen[1]) == ["customer", "model", "tools", "customer", "notes"]
    assert seen[1][2]["results"][0]["result"]["success"]  # the retried result
    print("  OK\n")

    reset_db(seed=42)
    print("All tests passed.")


if __name__ == "__main__":
    main()
