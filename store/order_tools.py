"""Option A tools: cancel an order, or change where it will be delivered.

Both only work while an order is still `processing`.
Both return {"success": bool, "data": dict | None, "error": str | None}.
"""

import sqlite3
from contextlib import closing
from pathlib import Path

DB_PATH = Path(__file__).parent / "store.db"


def _connect():
    if not DB_PATH.exists():
        raise FileNotFoundError("store.db not found. Run: python3 store/db.py")
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # lets us write order["status"]
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _ok(data):
    return {"success": True, "data": data, "error": None}


def _fail(message):
    return {"success": False, "data": None, "error": message}


def _find_changeable_order(conn, order_id):
    """Return (order, None) if it can still be changed, else (None, reason)."""
    order = conn.execute(
        "SELECT * FROM orders WHERE order_id = ?", (order_id,)
    ).fetchone()
    if order is None:
        return None, f"Order {order_id} not found"
    if order["status"] != "processing":
        return None, f"Order {order_id} is already {order['status']}"

    shipment = conn.execute(
        "SELECT 1 FROM shipments WHERE order_id = ?", (order_id,)
    ).fetchone()
    if shipment is not None:
        return None, f"Order {order_id} already has a shipment"
    return order, None


def cancel_order(order_id: str, reason: str = "") -> dict:
    """Cancel a processing order and refund the full amount paid."""
    with closing(_connect()) as conn, conn:
        order, problem = _find_changeable_order(conn, order_id)
        if problem:
            return _fail(problem)

        conn.execute(
            "UPDATE orders SET status = 'cancelled' WHERE order_id = ?",
            (order_id,),
        )
        refund = conn.execute(
            "INSERT INTO refunds (order_id, amount, reason) VALUES (?, ?, ?)",
            (order_id, order["total_price"], reason),
        )
        # Stock is not added back: only create_shipment subtracts it,
        # and this order was never shipped.
        return _ok({
            "order_id": order_id,
            "status": "cancelled",
            "refund_id": refund.lastrowid,
            "refund_amount": order["total_price"],
        })


def update_shipping_address(order_id: str, new_address: str) -> dict:
    """Change the delivery address of one processing order."""
    new_address = new_address.strip()
    if not new_address:
        return _fail("new_address cannot be empty")

    with closing(_connect()) as conn, conn:
        _, problem = _find_changeable_order(conn, order_id)
        if problem:
            return _fail(problem)

        conn.execute(
            "UPDATE orders SET shipping_address = ? WHERE order_id = ?",
            (new_address, order_id),
        )
        return _ok({"order_id": order_id, "shipping_address": new_address})
