import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    canonical_url TEXT NOT NULL UNIQUE,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    published_at TEXT,
    status TEXT NOT NULL DEFAULT 'inbox' CHECK (status IN ('inbox','saved','archived')),
    note TEXT NOT NULL DEFAULT '',
    generated_summary TEXT,
    generated_by TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS item_tags (
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    tag TEXT NOT NULL,
    confirmed INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (item_id, tag)
);
"""


def db_path() -> Path:
    return Path(os.environ.get("CURIOFEED_DB", "data/curiofeed.db"))


@contextmanager
def connect():
    """One connection and one transaction per unit of work."""
    connection = sqlite3.connect(db_path(), timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    # SQLite's built-in lower() and LIKE only fold ASCII.
    connection.create_function("casefold", 1, str.casefold, deterministic=True)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def init_db() -> None:
    db_path().parent.mkdir(parents=True, exist_ok=True)
    with connect() as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(SCHEMA)
