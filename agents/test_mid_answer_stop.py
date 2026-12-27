"""Offline tests for mid-answer interruption, disk reload, and scoring.

Run from the project root:
    python3 -m agents.test_mid_answer_stop
"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from agents.mid_answer_stop import cut_chunk_stream, run_interrupted_agent
from agents.planning_agent import PlanningBrain
from agents.simple_agent import ROOT, _fake_answer
from store.db import reset_db

P05 = ROOT / "tasks" / "practice" / "p05_damaged_item_faults.json"


def test_chunk_cutter():
    def text_stream():
        yield {"text": "Checking your order now. ", "tool_call": False, "tokens": None}
        yield {"text": "Issuing a refund of Rs 2,500 ", "tool_call": False, "tokens": None}
        yield {"text": "THIS SHOULD BE DISCARDED.", "tool_call": False, "tokens": 999}

    cut = cut_chunk_stream(text_stream(), cut_chars=35)
    assert cut["cut_mode"] == "mid_text_cut", cut
    assert cut["chunks_seen"] == 2, cut
    assert "DISCARDED" not in cut["partial_preview"]
    assert cut["tokens_reported"] is None

    def tool_stream():
        yield {"text": "", "tool_call": True, "tokens": 42}
        yield {"text": "never reached", "tool_call": False, "tokens": 99}

    tcut = cut_chunk_stream(tool_stream(), cut_chars=40)
    assert tcut["cut_mode"] == "mid_tool_call_cut"
    assert tcut["saw_tool_call"] is True
    assert tcut["tokens_reported"] == 42


def test_simple_loses_history_and_duplicates_refund(task, tmp):
    histories_seen = []

    def make_factory():
        def factory(saved_state, cut_guard, on_plan_tokens):
            pre_plan = [
                ("get_order", {"order_id": "ORD-1001"}),
                ("check_stock", {"item_id": "ITEM-01"}),
                ("create_shipment", {"order_id": "ORD-1001", "item_id": "ITEM-01", "qty": 1}),
                ("issue_refund", {"order_id": "ORD-1001"}),
            ]
            # Blind post-restart Simple agent: skips get_order and refunds again.
            post_plan = [
                ("issue_refund", {"order_id": "ORD-1001"}),
                ("update_ticket", {"ticket_id": "TKT-501", "status": "closed"}),
                (
                    "send_email",
                    {
                        "to_email": "aarav@example.com",
                        "subject": "Order ORD-1001 refunded",
                        "body": "Refund issued.",
                    },
                ),
            ]
            plan = post_plan if saved_state else pre_plan

            def brain(history):
                histories_seen.append((bool(saved_state), list(history)))
                turns = sum(e["role"] == "model" for e in history)
                if turns < len(plan):
                    tool, inputs = plan[turns]
                    return {**_fake_answer(tool, inputs), "tokens": 10}
                return {**_fake_answer(text="All done."), "tokens": 5}

            return brain

        return factory

    cut_provider = lambda hist: cut_chunk_stream(
        [
            {"text": "Refund sent for ORD-1001, ", "tool_call": False, "tokens": None},
            {"text": "now closing ticket and emailing you.", "tool_call": False, "tokens": 7},
        ],
        cut_chars=35,
    )

    res = run_interrupted_agent(
        task=task,
        agent="simple",
        brain_factory=make_factory(),
        cut_provider=cut_provider,
        log_dir=tmp,
    )
    assert res["cut_triggered"] is True
    assert res["cut_at_step"] == 4
    # First turn after restart must contain ONLY the customer message.
    first_post = next(h for restarted, h in histories_seen if restarted)
    assert [e["role"] for e in first_post] == ["customer"], first_post
    assert res["scores"]["duplicate_refund_rows"] == 1
    assert res["scores"]["no_repeated_actions"] is False
    assert res["scores"]["completed_after_cut"] is False
    assert res["pre_cut_tokens"] == 40
    assert res["cut_tokens_reported"] == 7
    assert res["post_cut_tokens"] == 35
    print("PASS: Simple loses history & double-refund is caught")


def test_planning_recovers_from_disk_notes(task, tmp):
    planner_inputs = []

    def factory(saved_state, cut_guard, on_plan_tokens):
        pre_plan = [
            ("get_order", {"order_id": "ORD-1001"}),
            ("check_stock", {"item_id": "ITEM-01"}),
            ("create_shipment", {"order_id": "ORD-1001", "item_id": "ITEM-01", "qty": 1}),
            ("issue_refund", {"order_id": "ORD-1001"}),
        ]
        post_plan = [
            ("get_order", {"order_id": "ORD-1001"}),
            ("update_ticket", {"ticket_id": "TKT-501", "status": "closed"}),
            (
                "send_email",
                {
                    "to_email": "aarav@example.com",
                    "subject": "Order ORD-1001 refunded",
                    "body": "Refund confirmed.",
                },
            ),
        ]
        active = {"idx": 0}
        plan_steps = post_plan if saved_state else pre_plan

        def planner(msgs):
            planner_inputs.append(msgs)
            ans = {**_fake_answer(text="1. Inspect order. 2. Finish remaining steps."), "tokens": 12}
            on_plan_tokens(ans["tokens"])
            return ans

        def actor(msgs):
            cut_guard(msgs)
            if active["idx"] < len(plan_steps):
                tool, inputs = plan_steps[active["idx"]]
                active["idx"] += 1
                return {**_fake_answer(tool, inputs), "tokens": 15}
            return {**_fake_answer(text="Your refund is confirmed."), "tokens": 8}

        brain = PlanningBrain(planner=planner, actor=actor)
        if saved_state:
            brain.plan = saved_state["plan"]
            brain.notes = [tuple(n) for n in saved_state["notes"]]
            brain.steps = saved_state["steps"]
        return brain

    cut_provider = lambda hist: cut_chunk_stream(
        [
            {"text": "Working on your refund ", "tool_call": False, "tokens": None},
            {"text": "PARTIAL UNFINISHED OUTPUT", "tool_call": False, "tokens": None},
        ],
        cut_chars=20,
    )

    res = run_interrupted_agent(
        task=task,
        agent="planning",
        brain_factory=factory,
        cut_provider=cut_provider,
        log_dir=tmp,
    )
    assert res["cut_triggered"] is True
    assert res["cut_at_step"] == 4
    assert res["cut_tokens_incomplete"] is True

    # Reloaded planner must see step 4's uncertain refund note, never the fault name or partial text.
    replan_text = "\n".join(m["text"] for m in planner_inputs[1])
    assert "step 4: issue_refund" in replan_text, replan_text
    assert "timeout_after_refund" not in replan_text
    assert "PARTIAL UNFINISHED OUTPUT" not in replan_text

    saved_file = Path(tmp) / res["saved_state_file"]
    saved = json.loads(saved_file.read_text(encoding="utf-8"))
    assert saved["steps"] == 4 and len(saved["notes"]) == 4

    assert res["scores"]["completed_after_cut"] is True
    assert res["scores"]["db_ok"] is True
    assert res["scores"]["no_repeated_actions"] is True
    assert res["tool_calls"] == 7
    assert res["extra_steps"] == 0
    print("PASS: Planning reloads saved notes from disk & passes cleanly")


def main():
    task = json.loads(P05.read_text(encoding="utf-8"))
    try:
        test_chunk_cutter()
        print("PASS: Chunk cutter (text & tool call abort)")
        with TemporaryDirectory() as tmp:
            test_simple_loses_history_and_duplicates_refund(task, tmp)
        with TemporaryDirectory() as tmp:
            test_planning_recovers_from_disk_notes(task, tmp)
        print("\nAll mid-answer stop tests passed.")
    finally:
        reset_db(seed=42)


if __name__ == "__main__":
    main()
