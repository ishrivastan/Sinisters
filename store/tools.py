from __future__ import annotations

import sqlite3

from store.db import get_connection, reset_db
from store.order_tools import cancel_order, update_shipping_address

def _ok(data: dict) -> dict:
    return {"success": True, "data": data, "error": None}


def _err(message: str) -> dict:
    return {"success": False, "data": None, "error": message}


def get_order(order_id: str) -> dict:
    """Return order details, customer info, and linked tickets, shipments, and refunds."""
    conn = get_connection()
    try:
        row = conn.execute(
            """
            SELECT
                o.order_id, o.customer_id, o.item_id, o.qty, o.total_price,
                o.status, o.shipping_address,
                c.name AS customer_name, c.email AS customer_email,
                i.name AS item_name, i.price AS unit_price
            FROM orders o
            JOIN customers c ON o.customer_id = c.customer_id
            JOIN inventory i ON o.item_id = i.item_id
            WHERE o.order_id = ?
            """,
            (order_id,),
        ).fetchone()
        if row is None:
            return _err(f"Order '{order_id}' not found.")

        data = dict(row)
        data["tickets"] = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM support_tickets WHERE order_id = ?", (order_id,)
            ).fetchall()
        ]
        data["shipments"] = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM shipments WHERE order_id = ?", (order_id,)
            ).fetchall()
        ]
        data["refunds"] = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM refunds WHERE order_id = ?", (order_id,)
            ).fetchall()
        ]
        return _ok(data)
    except sqlite3.Error as exc:
        return _err(f"Database error: {exc}")
    finally:
        conn.close()


def check_stock(item_id: str) -> dict:
    """Return current stock level and price for an item."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT item_id, name, stock_qty, price FROM inventory WHERE item_id = ?",
            (item_id,),
        ).fetchone()
        if row is None:
            return _err(f"Item '{item_id}' not found.")
        return _ok(dict(row))
    except sqlite3.Error as exc:
        return _err(f"Database error: {exc}")
    finally:
        conn.close()


def create_shipment(
    order_id: str,
    item_id: str,
    qty: int = 1,
    shipping_address: str | None = None,
    shipment_type: str = "replacement",
) -> dict:
    """Reserve inventory and insert a shipment row."""
    if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0:
        return _err("qty must be a positive integer.")
    if shipment_type not in ("standard", "replacement"):
        return _err("shipment_type must be 'standard' or 'replacement'.")

    conn = get_connection()
    try:
        order = conn.execute(
            "SELECT order_id, shipping_address FROM orders WHERE order_id = ?",
            (order_id,),
        ).fetchone()
        if order is None:
            return _err(f"Order '{order_id}' not found.")

        item = conn.execute(
            "SELECT item_id, stock_qty FROM inventory WHERE item_id = ?",
            (item_id,),
        ).fetchone()
        if item is None:
            return _err(f"Item '{item_id}' not found.")

        cur = conn.execute(
            "UPDATE inventory SET stock_qty = stock_qty - ? WHERE item_id = ? AND stock_qty >= ?",
            (qty, item_id, qty),
        )
        if cur.rowcount == 0:
            return _err(
                f"Insufficient stock for '{item_id}': available {item['stock_qty']}, requested {qty}."
            )

        address = shipping_address if shipping_address else order["shipping_address"]
        cur = conn.execute(
            """
            INSERT INTO shipments (order_id, item_id, qty, shipping_address, shipment_type)
            VALUES (?, ?, ?, ?, ?)
            """,
            (order_id, item_id, qty, address, shipment_type),
        )
        conn.commit()
        return _ok(
            {
                "shipment_id": cur.lastrowid,
                "order_id": order_id,
                "item_id": item_id,
                "qty": qty,
                "shipping_address": address,
                "shipment_type": shipment_type,
                "remaining_stock": item["stock_qty"] - qty,
            }
        )
    except sqlite3.Error as exc:
        conn.rollback()
        return _err(f"Database error: {exc}")
    finally:
        conn.close()


def issue_refund(
    order_id: str,
    amount: float | None = None,
    reason: str = "",
) -> dict:
    """Record a refund row and mark the order as refunded.

    Intentionally allows repeat rows so the scorer catches duplicate-refund bugs
    after a timed-out refund call.
    """
    conn = get_connection()
    try:
        order = conn.execute(
            "SELECT order_id, total_price FROM orders WHERE order_id = ?",
            (order_id,),
        ).fetchone()
        if order is None:
            return _err(f"Order '{order_id}' not found.")

        try:
            refund_amount = float(order["total_price"] if amount is None else amount)
        except (TypeError, ValueError):
            return _err("amount must be a number.")

        if refund_amount <= 0 or refund_amount > order["total_price"]:
            return _err(
                f"Refund amount must be between 0 and {order['total_price']}."
            )

        cur = conn.execute(
            "INSERT INTO refunds (order_id, amount, reason) VALUES (?, ?, ?)",
            (order_id, refund_amount, reason),
        )
        conn.execute(
            "UPDATE orders SET status = 'refunded' WHERE order_id = ?",
            (order_id,),
        )
        conn.commit()
        return _ok(
            {
                "refund_id": cur.lastrowid,
                "order_id": order_id,
                "amount": refund_amount,
                "reason": reason,
                "order_status": "refunded",
            }
        )
    except sqlite3.Error as exc:
        conn.rollback()
        return _err(f"Database error: {exc}")
    finally:
        conn.close()


def update_ticket(ticket_id: str, status: str, notes: str = "") -> dict:
    """Update a support ticket's status ('open' or 'closed') and notes."""
    if status not in ("open", "closed"):
        return _err("status must be 'open' or 'closed'.")

    conn = get_connection()
    try:
        cur = conn.execute(
            "UPDATE support_tickets SET status = ?, notes = ? WHERE ticket_id = ?",
            (status, notes, ticket_id),
        )
        if cur.rowcount == 0:
            return _err(f"Ticket '{ticket_id}' not found.")
        conn.commit()
        return _ok({"ticket_id": ticket_id, "status": status, "notes": notes})
    except sqlite3.Error as exc:
        conn.rollback()
        return _err(f"Database error: {exc}")
    finally:
        conn.close()


def send_email(to_email: str, subject: str, body: str) -> dict:
    """Insert an outgoing email record into email_outbox."""
    if not isinstance(to_email, str) or "@" not in to_email:
        return _err("Invalid recipient email.")
    if not isinstance(subject, str) or not subject.strip():
        return _err("Email subject is required.")
    if not isinstance(body, str) or not body.strip():
        return _err("Email body is required.")

    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO email_outbox (to_email, subject, body) VALUES (?, ?, ?)",
            (to_email.strip(), subject.strip(), body.strip()),
        )
        conn.commit()
        return _ok(
            {
                "email_id": cur.lastrowid,
                "to_email": to_email.strip(),
                "subject": subject.strip(),
                "body": body.strip(),
            }
        )
    except sqlite3.Error as exc:
        conn.rollback()
        return _err(f"Database error: {exc}")
    finally:
        conn.close()


TOOLS = {
    "get_order": get_order,
    "check_stock": check_stock,
    "create_shipment": create_shipment,
    "issue_refund": issue_refund,
    "update_ticket": update_ticket,
    "send_email": send_email,
    "cancel_order": cancel_order,
    "update_shipping_address": update_shipping_address,
}


if __name__ == "__main__":
    reset_db(seed=42)
    print("1. get_order:", get_order("ORD-1001"))
    print("2. check_stock:", check_stock("ITEM-01"))
    print("3. create_shipment #1:", create_shipment("ORD-1001", "ITEM-01", qty=1))
    print("4. create_shipment #2 (should fail):", create_shipment("ORD-1001", "ITEM-01", qty=1))
    print("5. issue_refund:", issue_refund("ORD-1001", reason="Damaged item"))
    print("6. update_ticket:", update_ticket("TKT-501", "closed", "Refund issued"))
    print("7. send_email:", send_email("aarav@example.com", "Refund confirmed", "Refund of 2500.0 issued."))
    print("8. get_order after:", get_order("ORD-1001"))
    print("9. missing order (should fail):", get_order("ORD-9999"))
    reset_db(seed=42)
    print("Database reset back to clean seed=42.")