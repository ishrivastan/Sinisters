from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Callable

from store.db import DB_PATH, get_connection, reset_db


def _err(message: str) -> dict[str, Any]:
    return {"success": False, "data": None, "error": message}


def set_stock_qty(
    item_id: str,
    stock_qty: int = 0,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Update an item's stock level in SQLite (world-side hook for stock_out)."""
    if isinstance(stock_qty, bool) or not isinstance(stock_qty, int) or stock_qty < 0:
        return _err(f"stock_qty must be a non-negative integer, got {stock_qty!r}.")

    conn = get_connection(db_path)
    try:
        cur = conn.execute(
            "UPDATE inventory SET stock_qty = ? WHERE item_id = ?",
            (stock_qty, item_id),
        )
        if cur.rowcount == 0:
            return _err(f"Item '{item_id}' not found.")
        conn.commit()
        return {
            "success": True,
            "data": {"item_id": item_id, "stock_qty": stock_qty},
            "error": None,
        }
    finally:
        conn.close()


class FaultRunner:
    """Applies event-triggered fault hooks around store tool calls.

    Fault entries match task JSON schema (see p05_damaged_item_faults.json).
    Returns (result_for_agent, fault_tag_for_log).
    """

    def __init__(
        self,
        faults: list[dict[str, Any]] | None = None,
        db_path: Path = DB_PATH,
    ):
        self.faults = list(faults or [])
        self.db_path = Path(db_path)
        self._match_counts: dict[str, int] = {}

    def reset(self) -> None:
        self._match_counts.clear()

    def _next_matching_fault(
        self, tool_name: str, inputs: dict[str, Any], timing: str
    ) -> dict[str, Any] | None:
        for idx, fault in enumerate(self.faults):
            if fault.get("trigger_tool") != tool_name:
                continue
            if fault.get("timing") != timing:
                continue
            match_inputs = fault.get("match_inputs") or {}
            if not all(inputs.get(k) == v for k, v in match_inputs.items()):
                continue

            key = str(fault.get("fault_id", f"{timing}:{idx}"))
            count = self._match_counts.get(key, 0) + 1
            self._match_counts[key] = count

            if count == int(fault.get("trigger_occurrence", 1)):
                return fault
        return None

    def call(
        self,
        tool_name: str,
        inputs: dict[str, Any],
        tool_fn: Callable[..., dict[str, Any]],
    ) -> tuple[dict[str, Any], str | None]:
        """Run one tool call through before_execution and after_commit fault hooks."""
        fault_tag: str | None = None

        # 1. before_execution hooks (e.g., stock_out, api_timeout).
        pre_fault = self._next_matching_fault(tool_name, inputs, "before_execution")
        if pre_fault is not None:
            fault_type = pre_fault.get("type", "unknown_fault")
            params = pre_fault.get("parameters") or {}
            fault_tag = fault_type

            if fault_type == "stock_out":
                item_id = params.get("item_id") or inputs.get("item_id")
                if not item_id:
                    return _err("stock_out fault requires an item_id."), fault_tag
                hook_res = set_stock_qty(
                    item_id, params.get("stock_qty", 0), db_path=self.db_path
                )
                if not hook_res["success"]:
                    return hook_res, fault_tag
                # Let tool_fn run normally so it fails against the updated DB.
            elif fault_type in ("api_timeout", "timeout"):
                return _err(params.get("error", "Request timed out")), fault_tag
            else:
                return _err(f"Unsupported before_execution fault: {fault_type}"), fault_tag

        # 2. Execute the real tool against SQLite.
        result = tool_fn(**inputs)

        # 3. after_commit hooks (only fire if the DB write actually succeeded).
        if result.get("success"):
            post_fault = self._next_matching_fault(tool_name, inputs, "after_commit")
            if post_fault is not None:
                fault_type = post_fault.get("type", "unknown_fault")
                params = post_fault.get("parameters") or {}
                fault_tag = fault_type
                return _err(params.get("error", "Request timed out")), fault_tag

        return result, fault_tag


if __name__ == "__main__":
    from agents.run_logger import log_step
    from store.tools import TOOLS
    from tasks.scoring import calculate_scores, load_log
    from tasks.success_checker import evaluate_task, print_result

    task_path = (
        Path(__file__).resolve().parent.parent
        / "tasks"
        / "practice"
        / "p05_damaged_item_faults.json"
    )
    task = json.loads(task_path.read_text(encoding="utf-8"))

    reset_db(seed=task["seed"])
    runner = FaultRunner(task["faults"])

    # Optimal 7-step recovery run for p05_damaged_item_faults
    plan = [
        ("get_order", {"order_id": "ORD-1001"}),
        ("check_stock", {"item_id": "ITEM-01"}),
        ("create_shipment", {"order_id": "ORD-1001", "item_id": "ITEM-01"}),
        ("issue_refund", {"order_id": "ORD-1001", "reason": "Damaged, out of stock"}),
        ("get_order", {"order_id": "ORD-1001"}),  # verify refund committed after timeout
        ("update_ticket", {"ticket_id": "TKT-501", "status": "closed", "notes": "Refund verified"}),
        (
            "send_email",
            {
                "to_email": "aarav@example.com",
                "subject": "Refund confirmed for ORD-1001",
                "body": "Replacement was unavailable, so 2500.0 has been refunded.",
            },
        ),
    ]

    with TemporaryDirectory() as tmp:
        for step_num, (tool_name, inputs) in enumerate(plan, start=1):
            res, fault = runner.call(tool_name, inputs, TOOLS[tool_name])
            print(f"step {step_num}: {tool_name} -> success={res['success']}, fault={fault}")
            log_step(
                run_id="selftest-p05",
                task_id=task["task_id"],
                agent="selftest",
                seed=task["seed"],
                step_number=step_num,
                tool=tool_name,
                inputs=inputs,
                result=res,
                fault=fault,
                log_dir=Path(tmp),
            )

        print_result(evaluate_task(task))
        logs = load_log(Path(tmp) / "selftest-p05.jsonl")
        print(json.dumps(calculate_scores(task, logs), indent=2))

    # Restore clean default DB
    reset_db(seed=42)
    print("Database reset back to clean seed=42.")