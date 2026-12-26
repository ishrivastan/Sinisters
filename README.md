# Sinisters

PS04

\# Sinisters — Store World



\## PS04: Simulation-Based Evaluation of Long-Running AI Agents



\### Project Overview



Store World is a simulated e-commerce environment designed to evaluate the reliability, efficiency and task completion capabilities of AI agents.



Instead of evaluating agents based only on their responses, our system evaluates the actual changes they make to a SQLite database.



Two AI agents operate in the same environment using the same tools and AI model, allowing us to compare their performance under controlled conditions.



\## Objectives



\- Evaluate AI agents on multi-step customer support tasks.

\- Compare simple and planning-based agent architectures.

\- Measure task completion, memory accuracy and planning efficiency.

\- Evaluate recovery from simulated tool failures.

\- Detect repeated and unnecessary actions.

\- Measure token consumption.

\- Support reproducible evaluation using deterministic seeds.



\## System Architecture



```text

Customer Task

&#x20;     |

&#x20;     v

Simple Agent / Planning Agent

&#x20;     |

&#x20;     v

Store Tools and Fault Injection

&#x20;     |

&#x20;     v

SQLite Store Database

&#x20;     |

&#x20;     v

Success Checker and Scoring Engine

&#x20;     |

&#x20;     v

Evaluation Results and Dashboard

```



\## Agent Architectures



\### Simple Agent



The simple agent directly processes customer requests, selects appropriate tools and uses their results to determine its next action.



\### Planning Agent



The planning agent generates an initial plan, maintains working notes during execution and adapts its actions based on tool results and customer follow-up messages.



Both agents use the same Gemini model and store tools.



\## Simulated Store



The store environment supports:



\- Order retrieval

\- Inventory checking

\- Replacement shipments

\- Refund processing

\- Order cancellation

\- Shipping address modification

\- Support ticket management

\- Email confirmation



All operations are simulated locally.



\## Evaluation Metrics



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



\## Practice Evaluation Results



Six practice tasks were evaluated using both agents, with one trial per task before and after tuning.



| Metric | Simple Before | Simple After | Planning Before | Planning After |

|---|---:|---:|---:|---:|

| Tasks Passed | 5/6 | 6/6 | 6/6 | 6/6 |

| Completion Rate | 83.33% | 100% | 100% | 100% |

| Database Checks | 53/55 | 55/55 | 55/55 | 55/55 |

| Average Tokens | 6,884 | 8,609 | 11,896 | 12,137 |



Practice results were used to evaluate and refine agent behaviour. These results alone are insufficient to establish general performance improvements.



\## Final Held-Out Evaluation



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



\### Key Findings



\- All 18 held-out evaluations completed successfully.

\- All 168 database checks passed.

\- Both agents achieved identical task completion and planning efficiency.

\- The simple agent consumed 24,489 fewer tokens.

\- The simple agent used approximately 26.2% fewer tokens than the planning agent.



For the tested held-out tasks, additional planning increased token consumption without improving task completion.



This does not establish that the simple agent performs better in all environments.



\## Fault Injection and Recovery



The practice environment includes simulated faults such as:



\- Inventory becoming unavailable during execution.

\- Tool timeouts after a refund has already been committed.



The evaluation system checks whether agents recover successfully without creating incorrect database states or duplicate operations.



Customer changes of mind are also tested through follow-up messages.



\## Reproducibility



The simulation supports reproducible evaluation through:



\- Deterministic database seeds.

\- Database resets before independent evaluations.

\- Scripted fault injection.

\- Database fingerprints.

\- Structured execution logs.

\- Held-out task integrity verification.

\- Saved evaluation progress and batch resumption.



The simulated environment and scripted faults are reproducible, although AI-generated responses may vary between runs.



\## Evaluation Dashboard



The Streamlit dashboard provides:



\- Agent performance comparison.

\- Completion and memory metrics.

\- Token consumption charts.

\- Planning efficiency comparison.

\- Fault recovery statistics.

\- Individual task results.

\- Before-and-after tuning comparison.

\- Local held-out evaluation visualization.

\- CSV result export.



\## Technology Stack



\- Python

\- Google Gemini API

\- SQLite

\- Streamlit

\- Pandas

\- JSON and JSONL

\- YAML

\- Git and GitHub



\## Repository Structure



```text

Sinisters/

├── agents/

│   ├── simple\_agent.py

│   ├── planning\_agent.py

│   ├── run\_all.py

│   ├── run\_held\_out.py

│   ├── run\_logger.py

│   └── tool\_specs.py

├── dashboard/

│   ├── comparison.py

│   ├── timeline.py

│   ├── test\_comparison.py

│   └── test\_timeline.py

├── store/

├── tasks/

│   ├── practice/

│   ├── success\_checker.py

│   ├── scoring.py

│   ├── memory\_checker.py

│   └── reproducibility.py

├── logs/

├── .gitignore

├── LICENSE

└── README.md

```



\## Installation and Setup



\### 1. Clone the repository



```bash

git clone https://github.com/ishrivastan/Sinisters.git

cd Sinisters

```



\### 2. Install dependencies



```bash

python -m pip install google-genai python-dotenv streamlit pandas pyyaml

```



\### 3. Configure Gemini API access



Create a `.env` file in the project root:



```env

GEMINI\_API\_KEY=your\_api\_key\_here

```



Never commit API keys to GitHub.



\## Running the Project



\### Run practice evaluations



```bash

python -m agents.run\_all tasks/practice --trials 1

```



\### Run the comparison dashboard



```bash

python -m streamlit run dashboard/comparison.py

```



\### Run the execution timeline



```bash

python -m streamlit run dashboard/timeline.py

```



\### Run automated tests



```bash

python -m agents.test\_faults

python -m agents.test\_planning

python -m agents.test\_change\_of\_mind

python -m agents.test\_run\_all

python -m dashboard.test\_comparison

python -m dashboard.test\_timeline

```



Run database-dependent tests sequentially because the simulation uses a shared SQLite database.



\## Held-Out Evaluation Privacy



Private held-out task definitions, integrity manifests, detailed results and execution logs are excluded from version control.



Only aggregate evaluation results are published in this README.



The held-out runner and dashboard support local evaluation when the private dataset is available.



\## Limitations



\- The final held-out evaluation contains only three task scenarios.

\- Held-out tasks do not include injected faults.

\- Memory accuracy measures final-state correctness rather than persistent memory across agent restarts.

\- Mid-answer interruption and persistent agent memory are not established by the current evaluation.

\- Planning efficiency depends on the configured reference path.

\- Gemini responses may vary across trials.

\- API rate limits can delay evaluations.

\- Database checks do not fully evaluate natural-language response quality.

\- Recorded token totals may not include usage from interrupted or unsuccessful API attempts.



\## Team



Team Sinisters



Developed for the LearningPanda AI Agents Hackathon — PS04.
