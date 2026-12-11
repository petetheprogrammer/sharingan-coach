"""Store the Coach's observed hands locally for review."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3


ARCHIVE_PATH = Path(__file__).resolve().parent.parent / "logs" / "previous-hands.sqlite3"


def save_hands(hands):
    with closing(sqlite3.connect(ARCHIVE_PATH, timeout=.1)) as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS hands (
                id INTEGER PRIMARY KEY,
                table_name TEXT NOT NULL,
                started_at REAL NOT NULL,
                activity TEXT NOT NULL
            )
        """)
        db.executemany(
            "INSERT INTO hands (table_name, started_at, activity) VALUES (?, ?, ?)",
            ((hand["table"], hand["started_at"], json.dumps(hand, ensure_ascii=False)) for hand in hands),
        )


def list_hands():
    if not ARCHIVE_PATH.is_file():
        return []
    with closing(sqlite3.connect(ARCHIVE_PATH, timeout=.1)) as db:
        return db.execute(
            "SELECT id, table_name, started_at FROM hands ORDER BY started_at DESC, id DESC"
        ).fetchall()


def read_hand(hand_id):
    with closing(sqlite3.connect(ARCHIVE_PATH, timeout=.1)) as db:
        row = db.execute("SELECT activity FROM hands WHERE id = ?", (hand_id,)).fetchone()
    return json.loads(row[0]) if row else None
