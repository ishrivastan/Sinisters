# Sinisters — Store World

## PS04: Simulation-Based Evaluation of Long-Running AI Agents

### Project Overview

Store World is a simulated e-commerce environment designed to evaluate the reliability, efficiency and task completion capabilities of AI agents.

Instead of evaluating agents based only on their responses, our system evaluates the actual changes they make to a SQLite database.

Two AI agents operate in the same environment using the same tools and AI model, allowing us to compare their performance under controlled conditions.

## Objectives

- Evaluate AI agents on multi-step customer support tasks.
- Compare simple and planning-based agent architectures.
- Measure task completion, memory accuracy and planning efficiency.
- Evaluate recovery from simulated tool failures.
- Detect repeated and unnecessary actions.
- Measure token consumption.
- Support reproducible evaluation using deterministic seeds.

## System Architecture

```text
Customer Task
      |
      v
Simple Agent / Planning Agent
      |
      v
Store Tools and Fault Injection
      |
      v
SQLite Store Database
      |
      v
Success Checker and Scoring Engine
      |
      v
Evaluation Results and Dashboard
```

## Agent Architectures

### Simple Agent

The simple agent directly processes customer requests, selects appropriate tools and uses their results to determine its next action.

### Planning Agent

The planning agent generates an initial plan, maintains working notes during execution and adapts its actions based on tool results and customer follow-up messages.

Both agents use the same Gemini model and store tools.

## Simulated Store

The store environment supports:

- Order retrieval
- Inventory checking
- Replacement shipments
- Refund processing
- Order cancellation
- Shipping address modification
- Support ticket management
- Email confirmation

All operations are simulated locally.

## Evaluation Metrics

| Metric | Description |
|---|---|
| Task Completion | Whether all expected database conditions are satisfied |
| Check Pass Rate | Percentage of individual database checks passed |
| Memory Accuracy | Correctness of task-specific information in the final database state |
| Planning Efficiency | Tool calls compared with the configured shortest valid path |
| Fault Recovery | Successful completion of runs containing injected faults |
| Unnecessary Actions | Detection of redundant successful tool operations |
| Token Consumption | Tokens recorded in the complete agent run summary |
| Reproducibility | Consistency of seeded environments and scripted fault replay |

## Practice Evaluation Results

Six practice tasks were evaluated using both agents, with one trial per task before and after tuning.

| Metric | Simple Before | Simple After | Planning Before | Planning After |
|---|---:|---:|---:|---:|
| Tasks Passed | 5/6 | 6/6 | 6/6 | 6/6 |
| Completion Rate | 83.33% | 100% | 100% | 100% |
| Database Checks | 53/55 | 55/55 | 55/55 | 55/55 |
| Average Tokens | 6,884 | 8,609 | 11,896 | 12,137 |

Practice results were used to evaluate and refine agent behaviour. These results alone are insufficient to establish general performance improvements.

## Surprise Task Results

After tuning, the two hardest practice tasks were run again on 2026-12-26 with both agents and three trials each, 12 runs in total. In p05 the stock runs out and the refund reply times out. In p06 the customer changes their mind after the first tool call. The results are in `logs/results_surprises.json`.

| Task | Agent | Passed | Database Checks | Average Tool Calls | Average Tokens |
|---|---|---:|---:|---:|---:|
| p05 damaged item | Simple | 3/3 | 24/24 | 7.33 | 13,409 |
| p05 damaged item | Planning | 3/3 | 24/24 | 7.00 | 18,495 |
| p06 change of mind | Simple | 3/3 | 33/33 | 5.00 | 8,851 |
| p06 change of mind | Planning | 3/3 | 33/33 | 5.00 | 12,878 |

- In all six p05 runs, the agent looked up the order after the timeout and did not repeat the refund.
- Both agents passed everything, so these runs do not show that planning is more reliable. The simple agent used about 29% fewer tokens in total.
- Both tasks were also used for tuning, and three trials is a small number, so this does not show how the agents handle new surprises.

## Mid-Answer Interruption Results

On 2026-12-27, both agents were run on `p05_damaged_item_faults` (`seed=42`, shortest valid path: 7 steps) with a live streamed cutoff right after step 4 (`issue_refund` #1, timed out after commit). After the cut, the unfinished streamed turn and chat history were discarded, and a fresh agent instance restarted from disk-saved state (`{}` for Simple; saved `plan`, `notes`, and step count for Planning) against the same SQLite database. Results are in `logs/interruptions/results.json`.

| Agent | Result | DB Checks | Repeated Actions | Cut Mode | Discarded Cut Turn | Steps (Extra) | Total Tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Simple | PASS | 8/8 | 0 | `mid_tool_call_cut` | 1,506 tokens (0 text chars) | 8 (+1) | 14,317 |
| Planning | PASS | 8/8 | 0 | `mid_tool_call_cut` | 2,057 tokens (0 text chars) | 7 (+0) | 19,505 |

- **Simple** avoided a duplicate refund by calling `get_order` first after restart, but forgot it had already checked stock and made an extra `check_stock` call (+1 step).
- **Planning** reloaded its saved plan and notes from disk, replanned around step 4's uncertain refund, skipped `check_stock`, and finished in the optimal 7 steps (+0) — using 5,188 more tokens (Simple used ~26.6% fewer tokens).
- This was a single trial per agent (`--trials 1`) on a practice task. Both cuts intercepted a streamed function call rather than prose text, and the planning run hit temporary Gemini `429` rate limits that recovered after automatic `10s`/`20s` waits.

## Final Held-Out Evaluation

The final evaluation used three private held-out tasks, two agents and three trials per agent for each task.

Total evaluations: 3 × 2 × 3 = 18

| Metric | Simple Agent | Planning Agent |
|---|---:|---:|
| Evaluations | 9 | 9 |
| Successful Evaluations | 9 | 9 |
| Task Completion | 100% | 100% |
| Database Checks | 84/84 | 84/84 |
| Memory Checks | 27/27 | 27/27 |
| Memory Accuracy | 100% | 100% |
| Planning Efficiency | 100% | 100% |
| Average Tool Calls | 4.33 | 4.33 |
| Average Tokens | 7,665.22 | 10,386.22 |
| Total Tokens | 68,987 | 93,476 |
| Unnecessary Actions | 0 | 0 |
| Fault Recovery | N/A | N/A |
| Excluded Evaluations | 0 | 0 |

### Key Findings

Held-out tasks:

- All 18 held-out evaluations completed successfully.
- All 168 database checks passed.
- Both agents achieved identical task completion and planning efficiency.
- The simple agent consumed 24,489 fewer tokens.
- The simple agent used approximately 26.2% fewer tokens than the planning agent.

For the tested held-out tasks, additional planning increased token consumption without improving task completion.

This does not establish that the simple agent performs better in all environments.

What went wrong before tuning:

- The simple agent failed the damaged item task (p05) with 6/8 checks, because it refunded the customer twice.
- The first refund was saved, but its reply was lost to an injected timeout. The agent sent the same refund again straight away, without looking up the order first.
- It then told the customer about one refund of ₹2,500 and never mentioned the second.
- After this, both agents were told to check with a lookup before repeating a change that timed out.
- This was one run, so it shows that the mistake can happen, not how often.

## Fault Injection and Recovery

The practice environment includes simulated faults such as:

- Inventory becoming unavailable during execution.
- Tool timeouts after a refund has already been committed.

The evaluation system checks whether agents recover successfully without creating incorrect database states or duplicate operations.

Customer changes of mind are also tested through follow-up messages.

## Reproducibility

The simulation supports reproducible evaluation through:

- Deterministic database seeds.
- Database resets before independent evaluations.
- Scripted fault injection.
- Database fingerprints.
- Structured execution logs.
- Held-out task integrity verification.
- Saved evaluation progress and batch resumption.

The simulated environment and scripted faults are reproducible, although AI-generated responses may vary between runs.

## Evaluation Dashboard

The Streamlit dashboard provides:

- Agent performance comparison.
- Completion and memory metrics.
- Token consumption charts.
- Planning efficiency comparison.
- Fault recovery statistics.
- Individual task results.
- Before-and-after tuning comparison.
- Local held-out evaluation visualization.
- CSV result export.
- Mid-answer stop & restart comparison with token breakdown and restart trace view.

## Technology Stack

- Python
- Google Gemini API
- SQLite
- Streamlit
- Pandas
- JSON and JSONL
- YAML
- Git and GitHub

## Repository Structure

```text
Sinisters/
├── .streamlit/
│   └── config.toml
├── agents/
│   ├── README.md
│   ├── simple_agent.py
│   ├── planning_agent.py
│   ├── run_all.py
│   ├── run_held_out.py
│   ├── run_logger.py
│   ├── tool_specs.py
│   ├── test_change_of_mind.py
│   ├── test_faults.py
│   ├── test_planning.py
│   ├── mid_answer_stop.py
│   ├── test_mid_answer_stop.py
│   └── test_run_all.py
├── dashboard/
│   ├── app.py
│   ├── comparison.py
│   ├── interruptions.py
│   ├── timeline.py
│   ├── test_app.py
│   ├── test_comparison.py
│   └── test_timeline.py
├── docs/
│   └── decisions/
├── store/
│   ├── config.py
│   ├── db.py
│   ├── faults.py
│   ├── order_tools.py
│   ├── replay_test.py
│   ├── scenario.yaml
│   ├── schema.md
│   └── tools.py
├── tasks/
│   ├── practice/
│   ├── success_checker.py
│   ├── scoring.py
│   ├── memory_checker.py
│   └── reproducibility.py
├── logs/
│   ├── results.json
│   ├── results_before.json
│   ├── results_surprises.json
│   ├── reproducibility_report.json
│   └── interruptions/
│       └── results.json
├── .gitignore
├── LICENSE
├── README.md
└── requirements.txt
```

## Installation and Setup

### 1. Clone the repository

```bash
git clone https://github.com/ishrivastan/Sinisters.git
cd Sinisters
```

### 2. Install dependencies

The versions in `requirements.txt` were tested with Python 3.13 and 3.14. Create a virtual environment and activate it:

```bash
python -m venv .venv

# Windows PowerShell
.venv\Scripts\Activate.ps1

# macOS or Linux
source .venv/bin/activate
```

Then install the packages:

```bash
python -m pip install -r requirements.txt
```

### 3. Configure Gemini API access

Create a `.env` file in the project root:

```env
GEMINI_API_KEY=your_api_key_here
```

Never commit API keys to GitHub.

## Running the Project

### Run practice evaluations

```bash
python -m agents.run_all tasks/practice --trials 1
```

### Run the dashboard

```bash
python -m streamlit run dashboard/app.py
```

It has three pages: the agent comparison, the run timeline, and the mid-answer stop. Each page also works on its own:

```bash
python -m streamlit run dashboard/comparison.py
python -m streamlit run dashboard/timeline.py
python -m streamlit run dashboard/interruptions.py
```

Run logs are not in Git, so a fresh clone shows only the sample run in the timeline until you run an agent.

### Run automated tests

```bash
python -m agents.test_faults
python -m agents.test_planning
python -m agents.test_change_of_mind
python -m agents.test_run_all
python -m agents.test_mid_answer_stop
python -m dashboard.test_comparison
python -m dashboard.test_timeline
python -m dashboard.test_app
python -m store.replay_test
```

The tests do not use Gemini, so they need no API key.

Run database-dependent tests sequentially because the simulation uses a shared SQLite database.

## Held-Out Evaluation Privacy

Private held-out task definitions, integrity manifests, detailed results and execution logs are excluded from version control.

Only aggregate evaluation results are published in this README.

The held-out runner and dashboard support local evaluation when the private dataset is available.

## Limitations

- The final held-out evaluation contains only three task scenarios.
- Held-out tasks do not include injected faults.
- Memory accuracy measures final-state correctness rather than persistent memory across agent restarts.
- Mid-answer interruption was evaluated with 1 trial per agent on `p05` (mid-tool-call cut, not mid-prose text); more trials and non-practice tasks are needed to establish restart reliability across tasks.
- Planning efficiency depends on the configured reference path.
- Gemini responses may vary across trials.
- API rate limits can delay evaluations.
- Database checks do not fully evaluate natural-language response quality.
- Recorded token totals may not include usage from interrupted or unsuccessful API attempts.

## Team

Team Sinisters — LearningPanda National AI Agents Hackathon 2026 (PS04):

- Ishan Shrivastava (`@ishrivastan`)
- Sonika R. Chandra (`@Sonika-Chandra`)
- Mandapati Sai Venkat Yashwant (`@mandapatiyashwant-maker`)
- Sonali Lakra
