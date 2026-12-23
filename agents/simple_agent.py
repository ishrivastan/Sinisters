"""The simple agent: ask the model, run the tool it picks, repeat.

Run from the project root:
    python -m agents.simple_agent tasks/practice/p04_cancellation.json

Add "--brain fake" or "--brain stuck" to test the loop without using Gemini.
The fake brain only knows the p04 task.
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

from agents.run_logger import log_step
from agents.tool_specs import TOOL_SPECS
from store.db import reset_db
from store.order_tools import cancel_order, update_shipping_address
from store.tools import TOOLS as CORE_TOOLS

ROOT = Path(__file__).parent.parent
MAX_TOOL_CALLS = 15
MODEL = "gemini-3.5-flash-lite"
SYSTEM_PROMPT = (
    "You are a customer support agent for an online store. "
    "Use the tools to handle the customer's request. "
    "Look up the order before you change anything."
)

BUSY_CODES = (429, 503)  # 429 = rate limit, 503 = Gemini is overloaded
RETRY_WAITS = (10, 20, 40)  # seconds to wait before each retry


# ---------- Tools ----------

# Tool name -> Python function, for all 8 tools.
ALL_TOOLS = {
    **CORE_TOOLS,
    "cancel_order": cancel_order,
    "update_shipping_address": update_shipping_address,
}

# Tool name -> its allowed and required inputs.
PARAMETERS = {spec["name"]: spec["parameters"] for spec in TOOL_SPECS}


def _error(message):
    return {"success": False, "data": None, "error": message}


def run_tool(name, inputs):
    """Run one tool. Always returns a result dict, even when something fails."""
    # 1. Is this a real tool?
    if not isinstance(name, str) or name not in ALL_TOOLS:
        return _error(f"Unknown tool '{name}'. Choose from: {', '.join(ALL_TOOLS)}")

    # 2. Are the inputs right?
    if not isinstance(inputs, dict):
        return _error("inputs must be a dict")

    allowed = PARAMETERS[name]["properties"]
    required = PARAMETERS[name]["required"]
    missing = [key for key in required if key not in inputs]
    unexpected = [key for key in inputs if key not in allowed]
    if missing:
        return _error(f"{name} is missing inputs: {missing}")
    if unexpected:
        return _error(f"{name} does not accept inputs: {unexpected}")

    # 3. Run it, and catch any crash inside the tool.
    try:
        return ALL_TOOLS[name](**inputs)
    except Exception as exc:
        return _error(f"{name} failed: {type(exc).__name__}: {exc}")


# ---------- Gemini ----------

def make_client():
    """Read the API key from .env and connect to Gemini."""
    load_dotenv(ROOT / ".env")
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise SystemExit("GEMINI_API_KEY not found. Add it to the .env file.")
    options = types.HttpOptions(
        timeout=30_000,  # give up on one request after 30 seconds
        retry_options=types.HttpRetryOptions(attempts=1),  # ask_gemini retries
    )
    return genai.Client(api_key=api_key, http_options=options)


def ask_gemini(client, contents):
    """Send the conversation and tool list. If Gemini is busy, wait and retry."""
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
        system_instruction=SYSTEM_PROMPT, tools=[tools]
    )

    for wait in (*RETRY_WAITS, None):  # None means this is the last try
        try:
            return client.models.generate_content(
                model=MODEL, contents=contents, config=config
            )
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


def make_gemini_brain(client):
    """Return a brain that asks the real Gemini what to do next."""

    def gemini_brain(history):
        # Gemini remembers nothing, so send the whole conversation each time.
        contents = []
        for entry in history:
            if entry["role"] == "customer":
                contents.append(types.UserContent(entry["text"]))
            elif entry["role"] == "model":
                contents.append(entry["reply"])  # Gemini's own reply, unchanged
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

        response = ask_gemini(client, contents)
        calls = [
            {"id": call.id, "tool": call.name, "inputs": call.args or {}}
            for call in response.function_calls or []
        ]
        if not calls and not response.text:
            raise RuntimeError("Gemini sent back neither a tool call nor text.")

        usage = response.usage_metadata
        return {
            "calls": calls,
            "text": None if calls else response.text,
            "tokens": (usage.total_token_count or 0) if usage else 0,
            "reply": response.candidates[0].content,
        }

    return gemini_brain


# ---------- Fake brains, for testing the loop without Gemini ----------

FAKE_PLAN = [
    ("get_order", {"order_id": "ORD-1003"}),
    ("cancel_order", {"order_id": "ORD-1003"}),
    ("update_ticket", {"ticket_id": "TKT-503", "status": "closed"}),
    (
        "send_email",
        {
            "to_email": "rohan@example.com",
            "subject": "Order ORD-1003 cancelled",
            "body": "Your order is cancelled and 2400.0 has been refunded.",
        },
    ),
]


def _fake_answer(tool=None, inputs=None, text=None):
    calls = [{"id": None, "tool": tool, "inputs": inputs}] if tool else []
    return {"calls": calls, "text": text, "tokens": 0, "reply": None}


def fake_brain(history):
    """Follow FAKE_PLAN one tool at a time, then give a final answer."""
    turns_done = sum(entry["role"] == "model" for entry in history)
    if turns_done < len(FAKE_PLAN):
        return _fake_answer(*FAKE_PLAN[turns_done])
    return _fake_answer(text="Your order is cancelled and refunded.")


def stuck_brain(history):
    """Never finish: ask for the same tool every time."""
    return _fake_answer("get_order", {"order_id": "ORD-1003"})


# ---------- The run loop ----------

def run_agent(brain, task):
    """Run one task and return how it ended.

    A brain is any function that takes the history and returns
    {"calls": [...], "text": ..., "tokens": ..., "reply": ...}.
    An empty "calls" list means "text" is the final answer.
    """
    # A new id for every run, so two runs never share a log file.
    now = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_id = f"{task['task_id']}-{now}-{uuid4().hex[:6]}"
    reset_db(seed=task["seed"])

    # The brain sees only the customer's message, never the expected answer.
    history = [{"role": "customer", "text": task["customer_message"]}]
    steps = 0
    tokens = 0

    def ended(reason, final=None, error=None):
        return {
            "run_id": run_id,
            "stopped": reason,
            "tool_calls": steps,
            "tokens": tokens,
            "final": final,
            "error": error,
        }

    while True:
        # 1. Ask the brain what to do next.
        try:
            answer = brain(history)
        except Exception as exc:
            return ended("brain_error", error=f"{type(exc).__name__}: {exc}")
        tokens += answer["tokens"]

        # 2. No tool call means this is the final answer.
        if not answer["calls"]:
            return ended("final_answer", final=answer["text"])
        history.append({"role": "model", "reply": answer["reply"]})

        # 3. Run and log each tool. Gemini may ask for several at once.
        results = []
        for i, call in enumerate(answer["calls"]):
            steps += 1
            result = run_tool(call["tool"], call["inputs"])
            log_step(
                run_id=run_id,
                task_id=task["task_id"],
                agent="simple",
                seed=task["seed"],
                step_number=steps,
                tool=call["tool"],
                inputs=call["inputs"],
                result=result,
                # Count one Gemini reply once, even if it asked for several tools.
                tokens=answer["tokens"] if i == 0 else 0,
            )
            print(f"  step {steps}: {call['tool']} -> success={result['success']}")
            results.append({"id": call["id"], "tool": call["tool"], "result": result})
            if steps == MAX_TOOL_CALLS:
                return ended("tool_call_limit")

        # 4. Save the results, so the brain sees them next time.
        history.append({"role": "tools", "results": results})


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # so symbols like the rupee sign print
    parser = argparse.ArgumentParser(description="Run the simple agent on one task.")
    parser.add_argument("task_file", type=Path)
    parser.add_argument("--brain", choices=["gemini", "fake", "stuck"], default="gemini")
    args = parser.parse_args()

    task = json.loads(args.task_file.read_text(encoding="utf-8"))
    if args.brain == "gemini":
        brain = make_gemini_brain(make_client())
    else:
        brain = {"fake": fake_brain, "stuck": stuck_brain}[args.brain]

    print(f"Task {task['task_id']}, brain: {args.brain}")
    for key, value in run_agent(brain, task).items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()
