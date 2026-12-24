from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from store.config import (
    DEFAULT_CONFIG_PATH,
    apply_scenario_config,
    load_scenario_config,
)
from store.db import DB_PATH, get_db_snapshot, reset_db
from store.faults import FaultRunner
from store.tools import TOOLS

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TASK_PATH = ROOT / "tasks" / "practice" / "p05_damaged_item_faults.json"
TIMESTAMP_KEYS = {"created_at", "sent_at"}

P05_PLAN = [
    ("get_order", {"order_id": "ORD-1001"}),
    ("check_stock", {"item_id": "ITEM-01"}),
    ("create_shipment", {"order_id": "ORD-1001", "item_id": "ITEM-01"}),
    ("issue_refund", {"order_id": "ORD-1001", "reason": "Damaged, out of stock"}),
    ("get_order", {"order_id": "ORD-1001"}),
    (
        "update_ticket",
        {"ticket_id": "TKT-501", "status": "closed", "notes": "Refund verified"},
    ),
    (
        "send_email",
        {
            "to_email": "aarav@example.com",
            "subject": "Refund confirmed for ORD-1001",
            "body": "Replacement was unavailable, so 2500.0 has been refunded.",
        },
    ),
]


def _strip_timestamps(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: _strip_timestamps(v)
            for k, v in value.items()
            if k not in TIMESTAMP_KEYS
        }
    if isinstance(value, list):
        return [_strip_timestamps(item) for item in value]
    return value


def _sha256_json(data: Any) -> str:
    payload = json.dumps(data, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def run_replay_test(
    scenario: dict[str, Any],
    plan: list[tuple[str, dict[str, Any]]] = P05_PLAN,
    trials: int = 3,
) -> dict[str, Any]:
    """Run the same plan and fault config multiple times and verify identical results."""
    if trials < 2:
        raise ValueError("trials must be at least 2.")

    seed = scenario["seed"]
    stock_overrides = scenario.get("stock_overrides") or None
    faults = scenario.get("faults", [])

    initial_hashes: list[str] = []
    final_hashes: list[str] = []
    fault_sequences: list[tuple[str | None, ...]] = []
    trace_hashes: list[str] = []

    try:
        for _ in range(trials):
            init_snap = reset_db(
                seed=seed, db_path=DB_PATH, stock_overrides=stock_overrides
            )
            initial_hashes.append(_sha256_json(init_snap))

            runner = FaultRunner(faults, db_path=DB_PATH)
            trace = []
            for step_num, (tool_name, inputs) in enumerate(plan, start=1):
                result, fault = runner.call(tool_name, inputs, TOOLS[tool_name])
                trace.append(
                    {
                        "step": step_num,
                        "tool": tool_name,
                        "inputs": inputs,
                        "result": _strip_timestamps(result),
                        "fault": fault,
                    }
                )

            final_snap = get_db_snapshot(DB_PATH, include_timestamps=False)
            final_hashes.append(_sha256_json(final_snap))
            fault_sequences.append(tuple(step["fault"] for step in trace))
            trace_hashes.append(_sha256_json(trace))
    finally:
        # Leave the local store DB in the clean default state.
        reset_db(seed=42, db_path=DB_PATH)

    world_ok = len(set(initial_hashes)) == 1
    fault_ok = len(set(fault_sequences)) == 1
    trace_ok = len(set(trace_hashes)) == 1
    final_ok = len(set(final_hashes)) == 1

    return {
        "seed": seed,
        "difficulty": scenario.get("difficulty", "normal"),
        "stock_overrides": scenario.get("stock_overrides", {}),
        "trials": trials,
        "fault_sequence": list(fault_sequences[0]),
        "initial_hash": initial_hashes[0],
        "final_hash": final_hashes[0],
        "world_reproducible": world_ok,
        "fault_reproducible": fault_ok,
        "trace_reproducible": trace_ok,
        "final_state_reproducible": final_ok,
        "all_match": world_ok and fault_ok and trace_ok and final_ok,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Check that seeded runs and injected faults replay identically."
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--task", type=Path, default=DEFAULT_TASK_PATH)
    parser.add_argument("--seed", type=int, default=None, help="Override YAML seed")
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()

    config = load_scenario_config(args.config)
    if args.seed is not None:
        config["seed"] = args.seed

    task = json.loads(args.task.read_text(encoding="utf-8"))
    scenario = apply_scenario_config(task, config)
    result = run_replay_test(scenario, trials=args.trials)
    print(json.dumps(result, indent=2))
    if not result["all_match"]:
        sys.exit(1)


if __name__ == "__main__":
    main()