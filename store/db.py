import random
import sqlite3
from pathlib import Path

DB_PATH = Path("store/store.db")

SCHEMA_SQL = """
DROP TABLE IF EXISTS email_outbox;
DROP TABLE IF EXISTS refunds;
DROP TABLE IF EXISTS shipments;
DROP TABLE IF EXISTS support_tickets;
DROP TABLE IF EXISTS orders;
DROP TABLE IF EXISTS inventory;
DROP TABLE IF EXISTS customers;

CREATE TABLE customers (
    customer_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    address TEXT NOT NULL
);

CREATE TABLE inventory (
    item_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    stock_qty INTEGER NOT NULL CHECK (stock_qty >= 0),
    price REAL NOT NULL
);

CREATE TABLE orders (
    order_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    qty INTEGER NOT NULL CHECK (qty > 0),
    total_price REAL NOT NULL,
    status TEXT NOT NULL,          -- 'processing', 'shipped', 'delivered', 'cancelled', 'refunded'
    shipping_address TEXT NOT NULL,
    FOREIGN KEY (customer_id) REFERENCES customers(customer_id),
    FOREIGN KEY (item_id) REFERENCES inventory(item_id)
);

CREATE TABLE support_tickets (
    ticket_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    issue TEXT NOT NULL,
    status TEXT NOT NULL,          -- 'open', 'closed'
    notes TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (order_id) REFERENCES orders(order_id)
);

CREATE TABLE shipments (
    shipment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    qty INTEGER NOT NULL CHECK (qty > 0),
    shipping_address TEXT NOT NULL,
    shipment_type TEXT NOT NULL,   -- 'standard', 'replacement'
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (order_id) REFERENCES orders(order_id),
    FOREIGN KEY (item_id) REFERENCES inventory(item_id)
);

CREATE TABLE refunds (
    refund_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL,
    amount REAL NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (order_id) REFERENCES orders(order_id)
);

CREATE TABLE email_outbox (
    email_id INTEGER PRIMARY KEY AUTOINCREMENT,
    to_email TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def reset_db(seed: int = 42, db_path: Path = DB_PATH) -> None:
    """Drop all tables, recreate schema, and insert seeded sample data."""
    rng = random.Random(seed)
    conn = get_connection(db_path)
    cur = conn.cursor()

    cur.executescript(SCHEMA_SQL)
    cur.execute("PRAGMA foreign_keys = ON;")

    customers = [
        ("CUST-101", "Aarav Sharma", "aarav@example.com", "12 MG Road, Indore, MP"),
        ("CUST-102", "Priya Verma", "priya@example.com", "45 Arera Colony, Bhopal, MP"),
        ("CUST-103", "Rohan Gupta", "rohan@example.com", "88 Vijay Nagar, Indore, MP"),
        ("CUST-104", "Neha Joshi", "neha@example.com", "19 MP Nagar, Bhopal, MP"),
    ]
    cur.executemany(
        "INSERT INTO customers (customer_id, name, email, address) VALUES (?, ?, ?, ?)",
        customers,
    )

    inventory = [
        ("ITEM-01", "Wireless Headphones", rng.randint(1, 4), 2500.0),
        ("ITEM-02", "Mechanical Keyboard", rng.randint(0, 3), 4000.0),
        ("ITEM-03", "USB-C Hub", rng.randint(2, 6), 1200.0),
        ("ITEM-04", "Laptop Stand", rng.randint(1, 5), 1800.0),
    ]
    cur.executemany(
        "INSERT INTO inventory (item_id, name, stock_qty, price) VALUES (?, ?, ?, ?)",
        inventory,
    )

    orders = [
        ("ORD-1001", "CUST-101", "ITEM-01", 1, 2500.0, "delivered", "12 MG Road, Indore, MP"),
        ("ORD-1002", "CUST-102", "ITEM-02", 1, 4000.0, "processing", "45 Arera Colony, Bhopal, MP"),
        ("ORD-1003", "CUST-103", "ITEM-03", 2, 2400.0, "processing", "88 Vijay Nagar, Indore, MP"),
        ("ORD-1004", "CUST-104", "ITEM-04", 1, 1800.0, "delivered", "19 MP Nagar, Bhopal, MP"),
        ("ORD-1005", "CUST-101", "ITEM-03", 1, 1200.0, "delivered", "12 MG Road, Indore, MP"),
    ]
    cur.executemany(
        """INSERT INTO orders
           (order_id, customer_id, item_id, qty, total_price, status, shipping_address)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        orders,
    )

    tickets = [
        ("TKT-501", "ORD-1001", "Damaged item received", "open", "Customer wants a replacement, or a refund if out of stock."),
        ("TKT-502", "ORD-1002", "Address change request", "open", ""),
        ("TKT-503", "ORD-1003", "Cancel order request", "open", ""),
        ("TKT-504", "ORD-1004", "Refund request", "open", ""),
    ]
    cur.executemany(
        "INSERT INTO support_tickets (ticket_id, order_id, issue, status, notes) VALUES (?, ?, ?, ?, ?)",
        tickets,
    )

    conn.commit()
    conn.close()


if __name__ == "__main__":
    reset_db(seed=42)
    print(f"Database reset and seeded at {DB_PATH}")