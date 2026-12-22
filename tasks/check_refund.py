
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "store" / "store.db"


def check_refund():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    try:
        order = conn.execute(
            "SELECT * FROM orders WHERE order_id = ?",
            ("ORD-1004",)
        ).fetchone()

        refunds = conn.execute(
            "SELECT * FROM refunds WHERE order_id = ?",
            ("ORD-1004",)
        ).fetchall()

        ticket = conn.execute(
            "SELECT status FROM support_tickets WHERE ticket_id = ?",
            ("TKT-504",)
        ).fetchone()

        checks = {
            "Order refunded": order["status"] == "refunded",
            "Exactly one refund": len(refunds) == 1,
            "Correct refund amount": (
                len(refunds) == 1
                and refunds[0]["amount"] == order["total_price"]
            ),
            "Ticket closed": ticket["status"] == "closed"
        }

        for name, passed in checks.items():
            print(f"{name}: {'PASS' if passed else 'FAIL'}")

        print("\nOverall:", "PASS" if all(checks.values()) else "FAIL")

        return all(checks.values())

    finally:
        conn.close()


if __name__ == "__main__":
    check_refund()
