import argparse
import json
import random
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "store.db"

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
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _build_seed_data(seed: int, stock_overrides: dict[str, int] | None = None):
    rng = random.Random(seed)

    # Keep RNG call order fixed so seed=42 always matches p01-p05 initial_state.
    inventory = [
        ("ITEM-01", "Wireless Headphones", rng.randint(1, 4), 2500.0),
        ("ITEM-02", "Mechanical Keyboard", rng.randint(0, 3), 4000.0),
        ("ITEM-03", "USB-C Hub", rng.randint(2, 6), 1200.0),
        ("ITEM-04", "Laptop Stand", rng.randint(1, 5), 1800.0),
    ]

    if stock_overrides:
        valid_ids = {row[0] for row in inventory}
        for item_id, qty in stock_overrides.items():
            if item_id not in valid_ids:
                raise ValueError(f"Unknown item_id in stock_overrides: {item_id}")
            if isinstance(qty, bool) or not isinstance(qty, int) or qty < 0:
                raise ValueError(
                    f"stock_overrides[{item_id!r}] must be a non-negative integer, got {qty!r}"
                )
        inventory = [
            (item_id, name, stock_overrides.get(item_id, stock_qty), price)
            for item_id, name, stock_qty, price in inventory
        ]

    customers = [
        ("CUST-101", "Aarav Sharma", "aarav@example.com", "12 MG Road, Indore, MP"),
        ("CUST-102", "Priya Verma", "priya@example.com", "45 Arera Colony, Bhopal, MP"),
        ("CUST-103", "Rohan Gupta", "rohan@example.com", "88 Vijay Nagar, Indore, MP"),
        ("CUST-104", "Neha Joshi", "neha@example.com", "19 MP Nagar, Bhopal, MP"),
    ]

    orders = [
        ("ORD-1001", "CUST-101", "ITEM-01", 1, 2500.0, "delivered", "12 MG Road, Indore, MP"),
        ("ORD-1002", "CUST-102", "ITEM-02", 1, 4000.0, "processing", "45 Arera Colony, Bhopal, MP"),
        ("ORD-1003", "CUST-103", "ITEM-03", 2, 2400.0, "processing", "88 Vijay Nagar, Indore, MP"),
        ("ORD-1004", "CUST-104", "ITEM-04", 1, 1800.0, "delivered", "19 MP Nagar, Bhopal, MP"),
        ("ORD-1005", "CUST-101", "ITEM-03", 1, 1200.0, "delivered", "12 MG Road, Indore, MP"),
    ]

    tickets = [
        ("TKT-501", "ORD-1001", "Damaged item received", "open", "Customer wants a replacement, or a refund if out of stock."),
        ("TKT-502", "ORD-1002", "Address change request", "open", ""),
        ("TKT-503", "ORD-1003", "Cancel order request", "open", ""),
        ("TKT-504", "ORD-1004", "Refund request", "open", ""),
    ]

    return customers, inventory, orders, tickets


def get_db_snapshot(
    db_path: Path = DB_PATH, include_timestamps: bool = False
) -> dict:
    """Return all tables in deterministic primary-key order for scoring/replays."""
    conn = get_connection(db_path)
    try:
        table_orders = {
            "customers": "customer_id",
            "inventory": "item_id",
            "orders": "order_id",
            "support_tickets": "ticket_id",
            "shipments": "shipment_id",
            "refunds": "refund_id",
            "email_outbox": "email_id",
        }
        timestamp_cols = {"created_at", "sent_at"}
        snapshot = {}
        for table, pk in table_orders.items():
            rows = conn.execute(f"SELECT * FROM {table} ORDER BY {pk}").fetchall()
            if include_timestamps:
                snapshot[table] = [dict(r) for r in rows]
            else:
                snapshot[table] = [
                    {k: v for k, v in dict(r).items() if k not in timestamp_cols}
                    for r in rows
                ]
        return snapshot
    finally:
        conn.close()


def reset_db(
    seed: int = 42,
    db_path: Path = DB_PATH,
    stock_overrides: dict[str, int] | None = None,
) -> dict:
    """Drop all tables, recreate schema, insert seeded sample data, and return snapshot."""
    # Validate overrides before wiping an existing database.
    customers, inventory, orders, tickets = _build_seed_data(seed, stock_overrides)

    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.execute("PRAGMA foreign_keys = ON;")

        conn.executemany(
            "INSERT INTO customers (customer_id, name, email, address) VALUES (?, ?, ?, ?)",
            customers,
        )
        conn.executemany(
            "INSERT INTO inventory (item_id, name, stock_qty, price) VALUES (?, ?, ?, ?)",
            inventory,
        )
        conn.executemany(
            """INSERT INTO orders
               (order_id, customer_id, item_id, qty, total_price, status, shipping_address)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            orders,
        )
        conn.executemany(
            "INSERT INTO support_tickets (ticket_id, order_id, issue, status, notes) VALUES (?, ?, ?, ?, ?)",
            tickets,
        )
        conn.commit()
    finally:
        conn.close()

    return get_db_snapshot(db_path)


def _parse_stock_arg(raw: str) -> tuple[str, int]:
    if "=" not in raw:
        raise argparse.ArgumentTypeError("Use ITEM_ID=QTY format, e.g. ITEM-01=0")
    item_id, qty_str = raw.split("=", 1)
    item_id = item_id.strip()
    try:
        qty = int(qty_str.strip())
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid integer quantity in {raw!r}") from exc
    if qty < 0:
        raise argparse.ArgumentTypeError(f"Quantity must be >= 0 in {raw!r}")
    return item_id, qty


def main() -> None:
    parser = argparse.ArgumentParser(description="Reset and seed the PS04 SQLite store DB.")
    parser.add_argument("--seed", type=int, default=42, help="Random seed (default: 42)")
    parser.add_argument(
        "--stock",
        action="append",
        type=_parse_stock_arg,
        default=[],
        help="Override stock, e.g. --stock ITEM-01=0 (repeatable)",
    )
    parser.add_argument(
        "--dump",
        action="store_true",
        help="Print the reset database snapshot as JSON",
    )
    args = parser.parse_args()

    overrides = dict(args.stock) if args.stock else None
    snapshot = reset_db(seed=args.seed, stock_overrides=overrides)
    print(f"Database reset and seeded at {DB_PATH} (seed={args.seed})")
    if args.dump:
        print(json.dumps(snapshot, indent=2))


if __name__ == "__main__":
    main()