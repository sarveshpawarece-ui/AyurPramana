"""SQLite connection factory with foreign-key enforcement and WAL configuration."""

from __future__ import annotations

import sqlite3
from pathlib import Path


def get_connection(db_path: str | Path, *, enable_wal: bool = True) -> sqlite3.Connection:
    """Open a SQLite connection with PRAGMA foreign_keys = ON and Row factory.

    Does not create a persistent file when `db_path` is ':memory:'.
    For file-backed databases, parent directories are created on demand.
    """
    db_str = str(db_path)
    if db_str != ":memory:":
        Path(db_str).parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_str, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    if enable_wal and db_str != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")

    return conn
