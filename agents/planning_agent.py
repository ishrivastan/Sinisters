"""The planning agent: plan first, keep notes, and handle timeouts with care.

A read that timed out is retried once by the code. A write that timed out is
never retried by the code: the model is told to check before it repeats it.

Run from the project root:
    python -m agents.planning_agent tasks/practice/p04_cancellation.json

It uses the simple agent's loop, model, tools and call limit. Only the brain
is different, so any difference in score comes from the strategy.
"""

import argparse
import json
import sys
from pathlib import Path

from agents.simple_agent import (
    SYSTEM_PROMPT,
    make_client,
    make_gemini_brain,
    run_agent,
)
from agents.tool_specs import TOOL_SPECS

# Read tools only look things up, so running one twice changes nothing.
# Every other tool is a write tool.
READ_TOOLS = {"get_order", "check_stock"}

# The planner cannot call tools, but it must know which ones exist.
TOOL_LIST = "\n".join(f"- {spec['name']}: {spec['description']}" for spec in TOOL_SPECS)

PLAN_PROMPT = (
    "You are planning the work of a customer support agent for an online store. "
    "Write a short numbered plan for the customer's request. Do not do the work yet. "
    "Write every condition from the customer as 'If X, then Y'. "
    "Include everything the customer asked for, and nothing extra.\n\n"
    f"The agent has these tools:\n{TOOL_LIST}"
)

# A timeout means the reply got lost. The change itself may have been saved, so
# repeating it blindly could do it twice. Checking first is always safe.
# If nothing can show the change, doing it twice or not at all are both possible,
# so the agent stops and says so instead of guessing.
WRITE_TIMEOUT_RULE = (
    "If a tool that changes something times out, it may still have worked. "
    "Do not repeat it straight away. First use a read tool to check. "
    "If the change is there, treat it as done. "
    "If it is not there, repeat it once. "
    "If no read tool can show the change, as with emails, do not repeat it, "
    "and say in your final answer that it could not be confirmed."
)

ACT_PROMPT = SYSTEM_PROMPT + (
    " Follow the plan, and change it if the results show that you should. "
    "Call one tool at a time, and read your notes before each call. "
    "If two notes disagree, trust the later step. "
) + WRITE_TIMEOUT_RULE


# ---------- Notes ----------

def timed_out(result):
    """True if a tool result is a timeout error."""
    error = str(result["error"] or "").lower()
    return "timed out" in error or "timeout" in error


def make_note(step, call, result):
    """Sort one tool result into confirmed, failed or uncertain."""
    action = f"step {step}: {call['tool']} {json.dumps(call['inputs'], ensure_ascii=False)}"
    if result["success"]:
        data = json.dumps(result["data"], ensure_ascii=False)
        return "confirmed", f"{action} -> {data}"
    if timed_out(result) and call["tool"] not in READ_TOOLS:
        # The change may have been saved before the reply got lost.
        return "uncertain", f"{action} -> {result['error']}. It may or may not have worked."
    return "failed", f"{action} -> {result['error']}"


def write_notes(plan, notes):
    """Turn the plan and notes into the message the model sees each turn."""
    lines = ["PLAN", plan]
    for kind in ("confirmed", "failed", "uncertain"):
        lines += ["", kind.upper()]
        lines += [f"- {text}" for k, text in notes if k == kind] or ["- nothing"]
    return "\n".join(lines)


# ---------- The brain ----------

class PlanningBrain:
    """A brain for run_agent. Make a new one for every run, as it has memory.

    `planner` writes the plan. `actor` picks the next tool. Both are brains too,
    so the tests can swap in fake ones.
    """

    def __init__(self, planner, actor):
        self.planner = planner
        self.actor = actor
        self.plan = None
        self.notes = []  # (kind, text) pairs
        self.shown = []  # the conversation as the model sees it
        self.calls = []  # the tool calls we asked for last
        self.retrying = []  # which results in the last turn are being retried
        self.steps = 0

    def __call__(self, history):
        tokens = 0
        if self.plan is None:
            # First turn: write the plan before using any tool.
            answer = self.planner(history)
            self.plan = answer["text"]
            tokens += answer["tokens"]
            self.shown.append(history[0])
            print(f"  plan:\n{self.plan}\n")
        else:
            retry = self.read_results(history)
            if retry:
                return retry

        message = {"role": "notes", "text": write_notes(self.plan, self.notes)}
        answer = self.actor(self.shown + [message])
        self.calls = answer["calls"]
        return {**answer, "tokens": answer["tokens"] + tokens}

    def read_results(self, history):
        """Note the new results. Return a retry if a read timed out, else None."""
        results = history[-1]["results"]
        for call, item in zip(self.calls, results):
            self.steps += 1
            self.notes.append(make_note(self.steps, call, item["result"]))

        if self.retrying:
            # These results are from a retry that the model did not ask for,
            # so put them in place of the timed-out results. The notes keep both.
            for place, item in zip(self.retrying, results):
                self.shown[-1]["results"][place] = item
            self.retrying = []  # one retry only
            return None

        self.shown.append(history[-2])  # the model's reply
        self.shown.append({"role": "tools", "results": list(results)})

        self.retrying = [
            i for i, (call, item) in enumerate(zip(self.calls, results))
            if call["tool"] in READ_TOOLS and timed_out(item["result"])
        ]
        if not self.retrying:
            return None
        # Hand the same calls back to the loop. It logs them and counts them
        # towards the limit, like any other call. No tokens, as no model was asked.
        self.calls = [self.calls[i] for i in self.retrying]
        return {"calls": self.calls, "text": None, "tokens": 0, "reply": None}


def make_planning_brain(client):
    """Return a planning brain that uses the real Gemini."""
    return PlanningBrain(
        planner=make_gemini_brain(client, PLAN_PROMPT, use_tools=False),
        actor=make_gemini_brain(client, ACT_PROMPT),
    )


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # so symbols like the rupee sign print
    parser = argparse.ArgumentParser(description="Run the planning agent on one task.")
    parser.add_argument("task_file", type=Path)
    args = parser.parse_args()

    task = json.loads(args.task_file.read_text(encoding="utf-8"))
    print(f"Task {task['task_id']}, agent: planning")
    brain = make_planning_brain(make_client())
    for key, value in run_agent(brain, task, agent="planning").items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()
