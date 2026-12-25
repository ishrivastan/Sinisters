"""Tests the planning agent's plan, notes and read retry, without Gemini.

Run from the project root:
    python -m agents.test_planning
"""

import json
from tempfile import TemporaryDirectory

from agents.planning_agent import ACT_PROMPT, PLAN_PROMPT, PlanningBrain
from agents.simple_agent import (
    FAKE_PLAN,
    MAX_TOOL_CALLS,
    ONE_TOOL_RULE,
    ROOT,
    SYSTEM_PROMPT,
    WRITE_TIMEOUT_RULE,
    run_agent,
    stuck_brain,
)
from agents.test_faults import END, GOOD_PLAN, LOOK_UP, REFUND, START
from store.db import reset_db
from tasks.scoring import load_log
from tasks.success_checker import evaluate_task

PRACTICE = ROOT / "tasks" / "practice"


def load_task(name):
    return json.loads((PRACTICE / f"{name}.json").read_text(encoding="utf-8"))


def read_timeout(times):
    """Faults that make the first `times` get_order calls time out.

    Each one uses occurrence 1, because FaultRunner does not count a call for
    the later faults in the list when an earlier fault fires on it.
    """
    return [
        {
            "fault_id": f"T{n}",
            "type": "api_timeout",
            "trigger_tool": "get_order",
            "trigger_occurrence": 1,
            "timing": "before_execution",
            "parameters": {"error": "Request timed out"},
        }
        for n in range(1, times + 1)
    ]


def run(task, script=None, actor=None):
    """Run a scripted actor. Return the result, checks, log and what it was shown."""
    shown = []  # one history per turn

    def fake_planner(history):
        return {"calls": [], "text": "1. If X, then Y.", "tokens": 5, "reply": None}

    def scripted(history):
        turn = len(shown) - 1
        calls = []
        if turn < len(script):
            tool, inputs = script[turn]
            calls = [{"id": None, "tool": tool, "inputs": inputs}]
        return {"calls": calls, "text": "Done.", "tokens": 10, "reply": None}

    def spy(history):
        shown.append(json.loads(json.dumps(history)))
        return (actor or scripted)(history)

    with TemporaryDirectory() as tmp:
        brain = PlanningBrain(fake_planner, spy)
        ended = run_agent(brain, task, agent="planning", log_dir=tmp)
        return ended, evaluate_task(task), load_log(f"{tmp}/{ended['run_id']}.jsonl"), shown


def main():
    print("p04: plan, notes and tokens")
    ended, checks, log, shown = run(load_task("p04_cancellation"), FAKE_PLAN)
    assert checks["success"], checks
    assert {line["agent"] for line in log} == {"planning"}
    assert ended["total_tokens"] == 5 + 10 * 5  # plan + 4 tool turns + final answer
    for turn in shown:  # the plan and notes are sent every turn, once
        assert [entry["role"] for entry in turn].count("notes") == 1
        assert "If X, then Y" in turn[-1]["text"]
    assert "step 2: cancel_order" in shown[-1][-1]["text"]
    print("  OK\n")

    print("p05: results land under the right heading, faults stay hidden")
    task = load_task("p05_damaged_item_faults")
    ended, checks, log, shown = run(task, GOOD_PLAN)
    assert checks["success"] and ended["tool_calls"] == 7
    notes = shown[4][-1]["text"]  # the turn right after the refund timeout
    failed, uncertain = notes.split("FAILED")[1].split("UNCERTAIN")
    assert "create_shipment" in failed and "issue_refund" in uncertain
    for fault in task["faults"]:
        assert fault["type"] not in json.dumps(shown)
        assert fault["fault_id"] not in json.dumps(shown)
    print("  OK\n")

    print("Read timeout: retried once, logged and counted")
    task = {**load_task("p04_cancellation"), "faults": read_timeout(1)}
    ended, checks, log, shown = run(task, FAKE_PLAN)
    assert checks["success"]
    assert [line["tool"] for line in log[:3]] == ["get_order", "get_order", "cancel_order"]
    assert ended["tool_calls"] == len(log) == 5
    assert log[1]["tokens"] == 0
    # The model sees one call with the good result. The notes show both tries.
    assert [entry["role"] for entry in shown[1]] == ["customer", "model", "tools", "notes"]
    assert shown[1][2]["results"][0]["result"]["success"]
    assert "step 1: get_order" in shown[1][-1]["text"].split("FAILED")[1]
    print("  OK\n")

    print("Two read timeouts: no second automatic retry")
    task = {**load_task("p04_cancellation"), "faults": read_timeout(2)}
    _, _, log, shown = run(task, FAKE_PLAN)
    assert [line["result"]["success"] for line in log[:3]] == [False, False, True]
    assert not shown[1][2]["results"][0]["result"]["success"]  # the model is told
    assert [line["tool"] for line in log[:3]] == ["get_order", "get_order", "cancel_order"]
    print("  OK\n")

    print("Limit: retries count towards it")
    task = {**load_task("p04_cancellation"), "faults": read_timeout(99)}
    ended, _, log, _ = run(task, actor=stuck_brain)
    assert ended["stop_reason"] == "tool_call_limit"
    assert ended["tool_calls"] == len(log) == MAX_TOOL_CALLS
    assert not any(line["result"]["success"] for line in log)
    print("  OK\n")

    print("Two calls in one turn: only the read that timed out is retried")

    def two_calls(history):
        if len(history) > 2:
            return {"calls": [], "text": "Done.", "tokens": 0, "reply": None}
        calls = [
            {"id": "a", "tool": "check_stock", "inputs": {"item_id": "ITEM-03"}},
            {"id": "b", "tool": "get_order", "inputs": {"order_id": "ORD-1003"}},
        ]
        return {"calls": calls, "text": None, "tokens": 0, "reply": None}

    task = {**load_task("p04_cancellation"), "faults": read_timeout(1)}
    _, _, log, shown = run(task, actor=two_calls)
    assert [line["tool"] for line in log] == ["check_stock", "get_order", "get_order"]
    results = shown[1][2]["results"]  # still one answer per call, in order
    assert [item["id"] for item in results] == ["a", "b"]
    assert all(item["result"]["success"] for item in results)
    print("  OK\n")

    print("Mistakes by the model: noted as failed, not retried, no crash")
    script = [("make_coffee", {}), ("get_order", {}), ("get_order", {"order_id": "ORD-0"})]
    ended, _, log, shown = run(load_task("p04_cancellation"), script)
    assert ended["stop_reason"] == "final_answer" and len(log) == 3
    failed = shown[-1][-1]["text"].split("FAILED")[1].split("UNCERTAIN")[0]
    assert all(f"step {n}:" in failed for n in (1, 2, 3))
    print("  OK\n")

    print("Write timeout, change NOT saved: check, repeat once, one refund")
    task = load_task("p05_damaged_item_faults")
    lost = {**task["faults"][1], "type": "api_timeout", "timing": "before_execution"}
    task["faults"] = [task["faults"][0], lost]
    _, checks, log, shown = run(task, START + [LOOK_UP, REFUND] + END)
    assert checks["success"], checks
    # The code itself did not repeat the refund: the next call is the check.
    assert [line["tool"] for line in log[3:6]] == ["issue_refund", "get_order", "issue_refund"]
    assert log[4]["result"]["data"]["refunds"] == []
    print("  OK\n")

    print("Email timeout: uncertain, and the code does not send it again")
    task = load_task("p04_cancellation")
    task["faults"] = [{**lost, "trigger_tool": "send_email", "match_inputs": {},
                       "timing": "after_commit"}]
    _, checks, log, shown = run(task, FAKE_PLAN)
    assert checks["success"] and len(log) == 4  # one email, sent once
    assert "send_email" in shown[-1][-1]["text"].split("UNCERTAIN")[1]
    print("  OK\n")

    print("Prompts: both agents get the shared rules once, with no hints about a task")
    for prompt in (SYSTEM_PROMPT, ACT_PROMPT):
        assert prompt.count(WRITE_TIMEOUT_RULE) == 1
        assert prompt.count(ONE_TOOL_RULE) == 1
    for hint in ("p05", "ORD-", "TKT-", "ITEM-0"):
        assert hint not in ACT_PROMPT + PLAN_PROMPT, hint
    print("  OK\n")

    reset_db(seed=42)
    print("All tests passed.")


if __name__ == "__main__":
    main()
