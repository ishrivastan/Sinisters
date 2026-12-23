
import argparse
import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from store.db import reset_db


ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "store" / "store.db"


def read_state(db_path, task):
    initial = task["initial_state"]

    order_id = initial["order_id"]
    customer_id = initial["customer_id"]
    item_id = initial["item_id"]
    ticket_id = initial["ticket_id"]

    # Open the database in read-only mode.
    conn = sqlite3.connect(
        Path(db_path).resolve().as_uri() + "?mode=ro",
        uri=True
    )
    conn.row_factory = sqlite3.Row

    try:
        order = conn.execute(
            "SELECT * FROM orders WHERE order_id = ?",
            (order_id,)
        ).fetchone()

        customer = conn.execute(
            "SELECT * FROM customers WHERE customer_id = ?",
            (customer_id,)
        ).fetchone()

        inventory = conn.execute(
            "SELECT * FROM inventory WHERE item_id = ?",
            (item_id,)
        ).fetchone()

        ticket = conn.execute(
            "SELECT * FROM support_tickets WHERE ticket_id = ?",
            (ticket_id,)
        ).fetchone()

        shipments = conn.execute(
            "SELECT * FROM shipments WHERE order_id = ?",
            (order_id,)
        ).fetchall()

        refunds = conn.execute(
            "SELECT * FROM refunds WHERE order_id = ?",
            (order_id,)
        ).fetchall()

        emails = conn.execute(
            "SELECT * FROM email_outbox"
        ).fetchall()

        if any(row is None for row in
               (order, customer, inventory, ticket)):
            raise ValueError("Required database record missing")

        shipment = shipments[0] if len(shipments) == 1 else None
        refund = refunds[0] if len(refunds) == 1 else None
        email = emails[0] if len(emails) == 1 else None

        return {
            "order_status": order["status"],
            "shipping_address": order["shipping_address"],
            "customer_address": customer["address"],
            "order_total_price": order["total_price"],
            "customer_email": customer["email"],

            "stock_qty": inventory["stock_qty"],
            "ticket_status": ticket["status"],

            "shipment_count": len(shipments),
            "shipment_type": shipment["shipment_type"] if shipment else None,
            "shipment_item_id": shipment["item_id"] if shipment else None,
            "shipment_qty": shipment["qty"] if shipment else None,
            "shipment_address": shipment["shipping_address"] if shipment else None,

            "refund_count": len(refunds),
            "refund_amount": refund["amount"] if refund else None,

            "email_count": len(emails),
            "email_recipient": email["to_email"] if email else None
        }

    finally:
        conn.close()


def evaluate_task(task, db_path=DB_PATH):
    # Read the database after the agent has executed.
    actual = read_state(db_path, task)

    # Recreate the original seeded state in a temporary database.
    # This does not modify the actual store database.
    with TemporaryDirectory() as temp_dir:
        original_db = Path(temp_dir) / "original.db"

        reset_db(
            seed=task["seed"],
            db_path=original_db
        )

        original = read_state(original_db, task)

    # Resolve special references used in task JSON files.
    references = {
        "original_order_address": original["shipping_address"],
        "original_customer_address": original["customer_address"],
        "original_order_total_price": original["order_total_price"],
        "order_customer_email": original["customer_email"]
    }

    checks = {}

    for key, expected in task["expected_state"].items():

        if key not in actual:
            raise ValueError(f"Unsupported check: {key}")

        if isinstance(expected, str):
            expected = references.get(expected, expected)

        actual_value = actual[key]

        checks[key] = {
            "expected": expected,
            "actual": actual_value,
            "passed": actual_value == expected
        }

    if not checks:
        raise ValueError("Task has no expected-state checks")

    passed = sum(
        check["passed"] for check in checks.values()
    )

    total = len(checks)

    return {
        "task_id": task["task_id"],
        "success": passed == total,
        "passed_checks": passed,
        "total_checks": total,
        "checks": checks
    }


def print_result(result):
    print("\nTask:", result["task_id"])
    print("-" * 60)

    for name, check in result["checks"].items():
        status = "PASS" if check["passed"] else "FAIL"

        print(f"{name}: {status}")

        if not check["passed"]:
            print(f"  Expected: {check['expected']}")
            print(f"  Actual:   {check['actual']}")

    print("-" * 60)

    print(
        f"Checks passed: "
        f"{result['passed_checks']}/{result['total_checks']}"
    )

    print(
        "Overall:",
        "PASS" if result["success"] else "FAIL"
    )


def main():
    parser = argparse.ArgumentParser(
        description="Evaluate an agent's final database state"
    )

    parser.add_argument("task_file", type=Path)

    parser.add_argument(
        "--db",
        type=Path,
        default=DB_PATH
    )

    args = parser.parse_args()

    task = json.loads(
        args.task_file.read_text(encoding="utf-8")
    )

    result = evaluate_task(task, args.db)

    print_result(result)


if __name__ == "__main__":
    main()
