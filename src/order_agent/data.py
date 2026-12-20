"""Mock customer and account data in SQLite (demo only, read-only access)."""

import sqlite3
import threading

_CUSTOMERS = [
    ("C001", "Acme Corp", "ops@acme.example", "enterprise"),
    ("C002", "Globex Ltd", "billing@globex.example", "mid-market"),
    ("C003", "Initech", "it@initech.example", "smb"),
]
_ACCOUNTS = [
    ("C001", "premium", 12500.00, "active"),
    ("C002", "standard", 0.00, "active"),
    ("C003", "basic", 349.50, "past_due"),
]


class CustomerStore:
    def __init__(self, db_path: str = ":memory:"):
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._seed()

    def _seed(self) -> None:
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS customers "
                "(id TEXT PRIMARY KEY, name TEXT, email TEXT, segment TEXT)"
            )
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS accounts "
                "(customer_id TEXT PRIMARY KEY, plan TEXT, balance REAL, status TEXT)"
            )
            self._conn.executemany(
                "INSERT OR IGNORE INTO customers VALUES (?, ?, ?, ?)", _CUSTOMERS
            )
            self._conn.executemany(
                "INSERT OR IGNORE INTO accounts VALUES (?, ?, ?, ?)", _ACCOUNTS
            )
            self._conn.commit()

    def get_customer(self, customer_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, name, email, segment FROM customers WHERE id = ?",
                (customer_id,),
            ).fetchone()
        return dict(row) if row else None

    def get_account(self, customer_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT customer_id, plan, balance, status FROM accounts "
                "WHERE customer_id = ?",
                (customer_id,),
            ).fetchone()
        return dict(row) if row else None
