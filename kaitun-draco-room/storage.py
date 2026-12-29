import sqlite3
import unicodedata
from pathlib import Path
from datetime import datetime, timezone

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "room.sqlite3"

DATA_DIR.mkdir(parents=True, exist_ok=True)


class ClosingConnection(sqlite3.Connection):
    """Commit/rollback on context exit, then always close the SQLite handle."""

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def connect():
    conn = sqlite3.connect(
        DB_PATH, timeout=30, factory=ClosingConnection
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def initialize():
    with connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_messages_id
            ON messages(id)
        """)


def save_message(sender, content):
    sender = str(sender).strip().upper()
    content = unicodedata.normalize("NFC", str(content))

    if not sender:
        raise ValueError("Sender không được để trống")
    if not content.strip():
        raise ValueError("Tin nhắn không được để trống")

    created_at = datetime.now(timezone.utc).isoformat()

    with connect() as conn:
        cursor = conn.execute(
            """
            INSERT INTO messages (sender, content, created_at)
            VALUES (?, ?, ?)
            """,
            (sender, content, created_at)
        )
        return cursor.lastrowid


def get_history(limit=None):
    with connect() as conn:
        if limit is None:
            rows = conn.execute("""
                SELECT id, sender, content, created_at
                FROM messages
                ORDER BY id ASC
            """).fetchall()
        else:
            limit = max(1, min(int(limit), 1000000))
            rows = conn.execute("""
                SELECT id, sender, content, created_at
                FROM messages
                ORDER BY id DESC
                LIMIT ?
            """, (limit,)).fetchall()
            rows = list(reversed(rows))

    result = [dict(row) for row in rows]
    for item in result:
        item["content"] = unicodedata.normalize("NFC", str(item["content"]))
    return result


def count_messages():
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS total FROM messages"
        ).fetchone()
    return row["total"]


def delete_latest_message(sender):
    """Delete only the newest message for one sender (or sender list)."""
    senders = [sender] if isinstance(sender, str) else list(sender)
    senders = [str(item).strip().upper() for item in senders if str(item).strip()]
    if not senders:
        return 0
    placeholders = ",".join("?" for _ in senders)
    with connect() as conn:
        cursor = conn.execute(
            f"DELETE FROM messages WHERE id = ("
            f"SELECT id FROM messages WHERE sender IN ({placeholders}) "
            "ORDER BY id DESC LIMIT 1)",
            senders,
        )
        return cursor.rowcount


def clear_history():
    """Delete all chat history only when explicitly requested."""
    with connect() as conn:
        cursor = conn.execute("DELETE FROM messages")
        return cursor.rowcount


initialize()
