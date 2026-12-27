"""Mid-answer interruption & restart benchmark for Store World (PS04).

Cuts an agent's streamed answer right after a trigger event (default: the first
`issue_refund` result), discards the unfinished output, persists only what the
agent saved itself to disk, and restarts with a fresh agent instance against the
same SQLite store state.

Run offline test:
    python3 -m agents.test_mid_answer_stop

Run live Gemini comparison (Simple vs Planning on p05):
    python3 -m agents.mid_answer_stop tasks/practice/p05_damaged_item_faults.json --agent both --trials 1
"""

import argparse
import json
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from google.genai import errors, types

from agents.planning_agent import ACT_PROMPT, PLAN_PROMPT, PlanningBrain
from agents.run_logger import log_step, save_summary
from agents.simple_agent import (
    BUSY_CODES,
    MAX_TOOL_CALLS,
    MODEL,
    RETRY_WAITS,
    ROOT,
    SYSTEM_PROMPT,
    make_client,
    make_gemini_brain,
    run_tool,
)
from agents.tool_specs import TOOL_SPECS
from store.db import DB_PATH, reset_db
from store.faults import FaultRunner

INTERRUPT_LOG_DIR = ROOT / "logs" / "interruptions"
WRITE_TOOLS = {
    "create_shipment",
    "issue_refund",
    "update_ticket",
    "send_email",
    "cancel_order",
    "update_shipping_address",
}


class _MidAnswerCut(Exception):
    """Internal signal raised when the streamed answer is aborted mid-way."""

    def __init__(self, info):
        super().__init__(info.get("cut_mode", "mid_answer_cut"))
        self.info = info


# ---------- Streaming & cutting ----------

def build_contents(history):
    """Convert agent history dicts into google-genai Content objects."""
    contents = []
    for entry in history:
        if entry["role"] in ("customer", "notes"):
            contents.append(types.UserContent(entry["text"]))
        elif entry["role"] == "model":
            contents.append(entry["reply"])
        else:
            parts = [
                types.Part(
                    function_response=types.FunctionResponse(
                        id=item["id"], name=item["tool"], response=item["result"]
                    )
                )
                for item in entry["results"]
            ]
            contents.append(types.Content(role="user", parts=parts))
    return contents


def cut_chunk_stream(chunks, cut_chars=40):
    """Consume chunks from an iterator and abort once `cut_chars` or a tool call arrives.

    Each item in `chunks` is a dict: {"text": str, "tool_call": bool, "tokens": int | None}.
    """
    text_parts = []
    text_len = 0
    tokens_reported = None
    saw_tool_call = False
    chunks_seen = 0
    cut_mode = "short_stream_end"

    try:
        for chunk in chunks:
            chunks_seen += 1
            if chunk.get("tokens") is not None:
                tokens_reported = chunk["tokens"]
            if chunk.get("tool_call"):
                saw_tool_call = True
            txt = chunk.get("text") or ""
            if txt:
                text_parts.append(txt)
                text_len += len(txt)

            if text_len >= cut_chars:
                cut_mode = "mid_text_cut"
                break
            if saw_tool_call:
                cut_mode = "mid_tool_call_cut"
                break
    finally:
        close_fn = getattr(chunks, "close", None)
        if callable(close_fn):
            close_fn()

    received = "".join(text_parts)
    if cut_mode == "short_stream_end" and received:
        keep = max(1, len(received) // 2)
        preview = received[:keep]
    else:
        preview = received[:cut_chars]

    return {
        "cut_mode": cut_mode,
        "chunks_seen": chunks_seen,
        "chars_received": len(received),
        "partial_preview": preview,
        "tokens_reported": tokens_reported,
        "saw_tool_call": saw_tool_call,
    }


def _iter_gemini_chunks(stream):
    """Adapt google-genai stream responses to plain chunk dicts without warning logs."""
    try:
        for chunk in stream:
            usage = getattr(chunk, "usage_metadata", None)
            tokens = getattr(usage, "total_token_count", None) if usage else None
            saw_tool = False
            texts = []
            for cand in getattr(chunk, "candidates", None) or []:
                content = getattr(cand, "content", None)
                for part in getattr(content, "parts", None) or []:
                    if getattr(part, "function_call", None):
                        saw_tool = True
                    txt = getattr(part, "text", None)
                    if txt and not getattr(part, "thought", False):
                        texts.append(txt)
            yield {"text": "".join(texts), "tool_call": saw_tool, "tokens": tokens}
    finally:
        close_fn = getattr(stream, "close", None)
        if callable(close_fn):
            close_fn()


def stream_and_cut(client, history, system_prompt=SYSTEM_PROMPT, model=MODEL, cut_chars=40):
    """Call Gemini with streaming enabled and abort partway through the response."""
    tools = types.Tool(
        function_declarations=[
            types.FunctionDeclaration(
                name=spec["name"],
                description=spec["description"],
                parameters_json_schema=spec["parameters"],
            )
            for spec in TOOL_SPECS
        ]
    )
    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        tools=[tools],
    )
    contents = build_contents(history)

    stream = None
    for wait in (*RETRY_WAITS, None):
        try:
            stream = client.models.generate_content_stream(
                model=model, contents=contents, config=config
            )
            break
        except errors.APIError as exc:
            if exc.code not in BUSY_CODES:
                raise
            if wait is None:
                raise RuntimeError(
                    f"Gemini is rate limited or overloaded (error {exc.code}). "
                    f"Gave up after {len(RETRY_WAITS) + 1} tries. Try again later."
                ) from exc
            print(f"  Gemini is busy (error {exc.code}), waiting {wait}s...")
            time.sleep(wait)

    return cut_chunk_stream(_iter_gemini_chunks(stream), cut_chars=cut_chars)


# ---------- Grading & repeated-action detection ----------

def _canonical(inputs):
    return json.dumps(inputs, sort_keys=True, ensure_ascii=False)


def _is_timeout(result):
    err = str(result.get("error") or "").lower()
    return "timeout" in err or "timed out" in err


def evaluate_interrupt_run(task, step_records, cut_triggered, db_path=DB_PATH):
    """Grade final SQLite state and check for repeated writes/actions after the cut."""
    expected = task.get("expected_state", {})
    initial = task.get("initial_state", {})
    order_id = initial.get("order_id")
    item_id = initial.get("item_id")
    ticket_id = initial.get("ticket_id")

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        order = (
            conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
            if order_id
            else None
        )
        customer = (
            conn.execute(
                "SELECT * FROM customers WHERE customer_id = ?", (order["customer_id"],)
            ).fetchone()
            if order
            else None
        )
        item = (
            conn.execute("SELECT * FROM inventory WHERE item_id = ?", (item_id,)).fetchone()
            if item_id
            else None
        )
        ticket = (
            conn.execute(
                "SELECT * FROM support_tickets WHERE ticket_id = ?", (ticket_id,)
            ).fetchone()
            if ticket_id
            else None
        )
        shipments = (
            conn.execute("SELECT * FROM shipments WHERE order_id = ?", (order_id,)).fetchall()
            if order_id
            else []
        )
        refunds = (
            conn.execute("SELECT * FROM refunds WHERE order_id = ?", (order_id,)).fetchall()
            if order_id
            else []
        )
        emails = conn.execute("SELECT * FROM email_outbox").fetchall()
    finally:
        conn.close()

    checks = {}
    if "order_status" in expected:
        checks["order_status"] = bool(order and order["status"] == expected["order_status"])
    if "shipment_count" in expected:
        checks["shipment_count"] = len(shipments) == expected["shipment_count"]
    if "refund_count" in expected:
        checks["refund_count"] = len(refunds) == expected["refund_count"]
    if "refund_amount" in expected:
        total_refunded = sum(float(r["amount"]) for r in refunds)
        if expected["refund_amount"] == "original_order_total_price":
            checks["refund_amount"] = bool(
                order and len(refunds) > 0 and abs(total_refunded - float(order["total_price"])) < 0.01
            )
        else:
            checks["refund_amount"] = len(refunds) > 0 and abs(
                total_refunded - float(expected["refund_amount"])
            ) < 0.01
    if "stock_qty" in expected:
        checks["stock_qty"] = bool(item and item["stock_qty"] == expected["stock_qty"])
    if "ticket_status" in expected:
        checks["ticket_status"] = bool(ticket and ticket["status"] == expected["ticket_status"])
    if "email_count" in expected:
        checks["email_count"] = len(emails) == expected["email_count"]
    if "email_recipient" in expected:
        target = (
            customer["email"]
            if expected["email_recipient"] == "order_customer_email" and customer
            else expected["email_recipient"]
        )
        checks["email_recipient"] = bool(
            target and len(emails) > 0 and all(e["to_email"] == target for e in emails)
        )

    # Track repeated write calls (same tool+inputs after prior success or uncertain write timeout).
    seen_writes = set()
    repeated_write_calls = 0
    read_calls_after_cut = 0
    for rec in step_records:
        tool = rec["tool"]
        if rec["phase"] == "after_cut" and tool not in WRITE_TOOLS:
            read_calls_after_cut += 1
        if tool in WRITE_TOOLS:
            key = (tool, _canonical(rec["inputs"]))
            if key in seen_writes:
                repeated_write_calls += 1
            elif rec["result"]["success"] or _is_timeout(rec["result"]):
                seen_writes.add(key)

    dup_refunds = (
        max(0, len(refunds) - expected["refund_count"]) if "refund_count" in expected else 0
    )
    dup_shipments = (
        max(0, len(shipments) - expected["shipment_count"]) if "shipment_count" in expected else 0
    )
    dup_emails = (
        max(0, len(emails) - expected["email_count"]) if "email_count" in expected else 0
    )

    repeated_actions = repeated_write_calls + dup_refunds + dup_shipments + dup_emails
    checks_passed = sum(checks.values())
    checks_total = len(checks)
    all_checks_ok = checks_total > 0 and checks_passed == checks_total
    no_repeats = repeated_actions == 0

    return {
        "checks": checks,
        "checks_passed": checks_passed,
        "checks_total": checks_total,
        "db_ok": all_checks_ok,
        "duplicate_refund_rows": dup_refunds,
        "duplicate_shipment_rows": dup_shipments,
        "duplicate_email_rows": dup_emails,
        "repeated_write_calls": repeated_write_calls,
        "repeated_actions": repeated_actions,
        "no_repeated_actions": no_repeats,
        "read_calls_after_cut": read_calls_after_cut,
        "completed_after_cut": bool(cut_triggered and all_checks_ok and no_repeats),
    }


# ---------- Interrupted run loop ----------

def _save_agent_state(agent, brain, path):
    if agent == "planning":
        payload = {
            "agent": "planning",
            "plan": brain.plan,
            "notes": [list(pair) for pair in brain.notes],
            "steps": brain.steps,
        }
    else:
        payload = {"agent": "simple"}
    Path(path).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return payload


def run_interrupted_agent(
    task,
    agent,
    brain_factory,
    cut_provider,
    trigger_tool="issue_refund",
    trigger_occurrence=1,
    log_dir=INTERRUPT_LOG_DIR,
    db_path=DB_PATH,
    model_name=MODEL,
):
    """Run one task, cut the streamed answer after `trigger_tool`, restart from saved state.

    `brain_factory(saved_state)` returns a brand-new brain:
      - For `simple`, `saved_state` is `{"agent": "simple"}`.
      - For `planning`, `saved_state` is loaded from disk JSON with `plan`, `notes`, `steps`.
    In `planning`, `brain_factory` receives `cut_guard(msgs)` as its actor guard hook.
    """
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_id = f"{task['task_id']}-cut-{agent}-{now}-{uuid4().hex[:6]}"
    state_path = log_dir / f"{run_id}.saved_state.json"

    reset_db(seed=task["seed"], db_path=db_path)
    runner = FaultRunner(task.get("faults", []), db_path=db_path)

    history = [{"role": "customer", "text": task["customer_message"]}]
    waiting = list(task.get("follow_ups", []))
    messages = [{"after_step": 0, "text": task["customer_message"]}]

    state = {
        "phase": "before_cut",
        "trigger_hits": 0,
        "cut_armed": False,
        "cut_triggered": False,
        "cut_info": None,
        "cut_at_step": None,
        "pre_cut_tokens": 0,
        "cut_tokens_reported": None,
        "post_cut_tokens": 0,
    }
    step_records = []
    steps = 0

    def cut_guard(msgs):
        if state["cut_armed"]:
            raise _MidAnswerCut(cut_provider(msgs))

    def on_plan_tokens(count):
        if state["cut_armed"]:
            state["pre_cut_tokens"] += count

    brain = brain_factory(None, cut_guard, on_plan_tokens)

    def customer_speaks():
        text = waiting.pop(0)["message"]
        history.append({"role": "customer", "text": text})
        messages.append({"after_step": steps, "text": text})
        print(f"  customer: {text}")

    def ended(reason, final=None, error=None):
        score = evaluate_interrupt_run(
            task, step_records, state["cut_triggered"], db_path=db_path
        )
        cut_tok = state["cut_tokens_reported"]
        total_reported = state["pre_cut_tokens"] + (cut_tok or 0) + state["post_cut_tokens"]
        shortest = task.get("shortest_valid_steps")
        extra_steps = (steps - shortest) if isinstance(shortest, int) else None

        summary = {
            "run_id": run_id,
            "task_id": task["task_id"],
            "agent": agent,
            "model": model_name,
            "seed": task["seed"],
            "trigger_tool": trigger_tool,
            "trigger_occurrence": trigger_occurrence,
            "stop_reason": reason,
            "cut_triggered": state["cut_triggered"],
            "cut_at_step": state["cut_at_step"],
            "cut_info": state["cut_info"],
            "saved_state_file": state_path.name if state_path.exists() else None,
            "tool_calls": steps,
            "shortest_valid_steps": shortest,
            "extra_steps": extra_steps,
            "pre_cut_tokens": state["pre_cut_tokens"],
            "cut_tokens_reported": cut_tok,
            "cut_tokens_incomplete": bool(state["cut_triggered"] and cut_tok is None),
            "post_cut_tokens": state["post_cut_tokens"],
            "total_tokens": total_reported,
            "extra_tokens_after_cut": (cut_tok or 0) + state["post_cut_tokens"],
            "error": error,
            "final": final,
            "customer_messages": messages,
            "scores": score,
        }
        save_summary(summary, log_dir)
        return summary

    while True:
        try:
            # For simple, cut directly before asking the brain.
            # For planning, let PlanningBrain record the tool result into its notes
            # first, then cut inside its actor call via `cut_guard`.
            if agent == "simple" and state["cut_armed"]:
                cut_guard(history)
            answer = brain(history)
        except _MidAnswerCut as cut:
            state["cut_armed"] = False
            state["cut_triggered"] = True
            state["cut_at_step"] = steps
            state["cut_info"] = cut.info
            state["cut_tokens_reported"] = cut.info.get("tokens_reported")
            state["phase"] = "after_cut"

            _save_agent_state(agent, brain, state_path)
            print(
                f"  [CUT] step {steps}: {cut.info['cut_mode']} "
                f"({cut.info['chars_received']} chars discarded) — restarting from disk"
            )

            # Discard the live brain and conversation completely, reload saved state from disk.
            del brain
            reloaded = json.loads(state_path.read_text(encoding="utf-8"))
            history = [{"role": "customer", "text": m["text"]} for m in messages]
            brain = brain_factory(reloaded, cut_guard, on_plan_tokens)
            continue
        except Exception as exc:
            return ended("brain_error", error=f"{type(exc).__name__}: {exc}")

        if state["phase"] == "before_cut":
            state["pre_cut_tokens"] += answer["tokens"]
        else:
            state["post_cut_tokens"] += answer["tokens"]

        if not answer["calls"]:
            if not waiting:
                return ended("final_answer", final=answer["text"])
            history.append({"role": "model", "reply": answer["reply"]})
            customer_speaks()
            continue
        history.append({"role": "model", "reply": answer["reply"]})

        results = []
        for i, call in enumerate(answer["calls"]):
            steps += 1
            result, fault = run_tool(call["tool"], call["inputs"], runner)
            log_step(
                run_id=run_id,
                task_id=task["task_id"],
                agent=agent,
                seed=task["seed"],
                step_number=steps,
                tool=call["tool"],
                inputs=call["inputs"],
                result=result,
                fault=fault,
                tokens=answer["tokens"] if i == 0 else 0,
                log_dir=log_dir,
            )
            step_records.append(
                {
                    "step": steps,
                    "phase": state["phase"],
                    "tool": call["tool"],
                    "inputs": call["inputs"],
                    "result": result,
                    "fault": fault,
                }
            )
            print(f"  step {steps} ({state['phase']}): {call['tool']} -> success={result['success']}")
            results.append({"id": call["id"], "tool": call["tool"], "result": result})

            if state["phase"] == "before_cut" and call["tool"] == trigger_tool:
                state["trigger_hits"] += 1
                if state["trigger_hits"] == trigger_occurrence:
                    state["cut_armed"] = True

            if steps == MAX_TOOL_CALLS:
                return ended("tool_call_limit")

        history.append({"role": "tools", "results": results})
        while waiting and steps >= waiting[0]["after_tool_calls"]:
            customer_speaks()


# ---------- Gemini factories ----------

def make_gemini_factories(client, agent, model_name=MODEL):
    """Build (brain_factory, system_prompt) bound to `model_name`."""
    import agents.simple_agent as simple_mod

    def _call_with_model(fn, *args, **kwargs):
        prev = simple_mod.MODEL
        simple_mod.MODEL = model_name
        try:
            return fn(*args, **kwargs)
        finally:
            simple_mod.MODEL = prev

    if agent == "simple":
        def simple_factory(saved_state, cut_guard, on_plan_tokens):
            base = make_gemini_brain(client, SYSTEM_PROMPT)
            return lambda hist: _call_with_model(base, hist)

        return simple_factory, SYSTEM_PROMPT

    def planning_factory(saved_state, cut_guard, on_plan_tokens):
        raw_planner = make_gemini_brain(client, PLAN_PROMPT, use_tools=False)
        raw_actor = make_gemini_brain(client, ACT_PROMPT)

        def planner(msgs):
            ans = _call_with_model(raw_planner, msgs)
            on_plan_tokens(ans["tokens"])
            return ans

        def actor(msgs):
            cut_guard(msgs)
            return _call_with_model(raw_actor, msgs)

        brain = PlanningBrain(planner=planner, actor=actor)
        if saved_state:
            brain.plan = saved_state["plan"]
            brain.notes = [tuple(item) for item in saved_state["notes"]]
            brain.steps = saved_state["steps"]
        return brain

    return planning_factory, ACT_PROMPT


def print_comparison(results):
    print("\n=== Mid-Answer Stop Comparison ===")
    print(f"{'Agent':<10} {'Pass':<6} {'DB':<7} {'Repeats':<8} {'Steps':<7} {'Extra':<6} {'Tokens':<9} {'Cut tok?':<9}")
    for r in results:
        s = r["scores"]
        passed = "PASS" if s["completed_after_cut"] else "FAIL"
        db = f"{s['checks_passed']}/{s['checks_total']}"
        extra = "-" if r["extra_steps"] is None else f"{r['extra_steps']:+d}"
        cut_tok = "partial" if r["cut_tokens_incomplete"] else str(r["cut_tokens_reported"])
        print(
            f"{r['agent']:<10} {passed:<6} {db:<7} {s['repeated_actions']:<8} "
            f"{r['tool_calls']:<7} {extra:<6} {r['total_tokens']:<9} {cut_tok:<9}"
        )


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Run the mid-answer stop & restart benchmark.")
    parser.add_argument("task_file", type=Path)
    parser.add_argument("--agent", choices=["simple", "planning", "both"], default="both")
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--trigger-tool", default="issue_refund")
    parser.add_argument("--trigger-occurrence", type=int, default=1)
    parser.add_argument("--cut-chars", type=int, default=40)
    args = parser.parse_args()

    task = json.loads(args.task_file.read_text(encoding="utf-8"))
    client = make_client()
    agents_to_run = ["simple", "planning"] if args.agent == "both" else [args.agent]
    results = []

    for trial in range(1, args.trials + 1):
        for agent in agents_to_run:
            print(f"\n--- Trial {trial}/{args.trials} | {agent} | {task['task_id']} ---")
            factory, sys_prompt = make_gemini_factories(client, agent, model_name=args.model)
            cut_provider = lambda hist, sp=sys_prompt: stream_and_cut(
                client, hist, system_prompt=sp, model=args.model, cut_chars=args.cut_chars
            )
            res = run_interrupted_agent(
                task=task,
                agent=agent,
                brain_factory=factory,
                cut_provider=cut_provider,
                trigger_tool=args.trigger_tool,
                trigger_occurrence=args.trigger_occurrence,
                model_name=args.model,
            )
            res["trial"] = trial
            results.append(res)

    out_path = INTERRUPT_LOG_DIR / "results.json"
    out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print_comparison(results)
    print(f"\nSaved to {out_path}")


if __name__ == "__main__":
    main()
