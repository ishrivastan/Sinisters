# Agents

Two customer support agents for the online store. Both use the same Gemini model, tools and run loop, so we can compare their strategies.

## How the loop works

`run_agent` in `simple_agent.py` runs one task:

1. Reset the database, so every run starts from the same state.
2. Send the conversation so far to the agent's "brain" (Gemini, or a fake one in tests).
3. If it asks for tools, check the inputs, run each tool, log it and add the result to the conversation. Then go back to step 2.
4. If it asks for no tool, its text is the final answer and the run ends.

A run also ends after 15 tool calls, or if Gemini fails. Bad tool names or inputs come back to the model as errors, so it can correct itself. Each tool call is a line in `logs/<run_id>.jsonl`, and the ending is in `logs/<run_id>.summary.json`. Injected faults are logged but never shown to the model.

## How the two agents differ

| | Simple | Planning |
|---|---|---|
| Before acting | Nothing extra | One extra Gemini call writes a plan |
| Each turn sees | The conversation | The conversation, the plan, and notes sorted into confirmed, failed and uncertain |
| Prompt | Shared prompt | Shared prompt, plus rules for using the plan and notes |
| A lookup times out | The model decides what to do | The code retries it once |
| The customer writes again | The message joins the conversation | The same, and it writes a new plan |

## Timeouts

- **Lookups** (`get_order`, `check_stock`) change nothing, so they are safe to repeat.
- **Changes** (such as refunds and shipments) may have worked even though the reply was lost. The code never repeats them. The shared prompt tells both agents to check with a lookup, and to repeat the change once only if it is missing.
- **Emails** cannot be checked with any tool. Both agents are told not to resend, and to say that the email could not be confirmed.

If Gemini itself is busy (error 429 or 503), the code waits 10, 20, then 40 seconds before giving up. That run counts as a Gemini error, not an agent failure.

## Customer interruptions

A task can include `follow_ups`: messages the customer sends after a set number of tool calls. The agent is not told that one is coming. If it finishes early, the message arrives as a reply to its answer. The planning agent's new plan is told that the latest message wins and that confirmed work should not be repeated.

## How to run

Run these from the project root, with `GEMINI_API_KEY` in `.env`:

```
python -m agents.simple_agent tasks/practice/p04_cancellation.json
python -m agents.planning_agent tasks/practice/p04_cancellation.json
python -m agents.run_all tasks/practice --trials 1
```

`run_all` shows the estimated Gemini calls and asks before starting. Results go to `logs/results.json`. Run the same command again to resume; finished runs are skipped unless the agents or the task changed.

These tests do not use Gemini. Run them one at a time, because they share one database:

```
python -m agents.test_faults
python -m agents.test_planning
python -m agents.test_change_of_mind
python -m agents.test_run_all
```

## Practice results

Real runs on 2026-12-25: 6 practice tasks, one run each. "Before" is `logs/results_before.json` and "after" is `logs/results.json`. In between, three shared changes were made for both agents: check before repeating a change that timed out, call one tool at a time, and use real line breaks in emails.

| Agent | Tasks passed | Checks passed | Average tool calls | Average tokens |
|---|---|---|---|---|
| Simple, before | 5/6 | 53/55 | 5.0 | 6,884 |
| Simple, after | 6/6 | 55/55 | 4.8 | 8,609 |
| Planning, before | 6/6 | 55/55 | 4.8 | 11,896 |
| Planning, after | 6/6 | 55/55 | 4.8 | 12,137 |

The only pass/fail change is one task for one agent, so it could be luck. These tasks were also used for tuning, so they do not show how the agents do on new tasks.

## Known limits

- Gemini can answer differently each time, so one run per task is too few to rank the agents.
- The rules about timeouts and calling one tool at a time are instructions, not code. The model can ignore them.
- There is no tool to undo a refund or shipment, so a change of mind that arrives too late may not be fixable.
- Only one run can use the database at a time.
- The scorer does not judge the wording of emails or final answers.
