"""Payment reminders sent per invoice, to show in the invoice list. Invio
doesn't record them."""

from datetime import UTC, datetime

import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id TEXT NOT NULL,
    sent_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reminders_invoice ON reminders (invoice_id);
"""


def record(invoice_id: str) -> str:
    """Note a sent reminder, returns its time"""
    sent_at = datetime.now(UTC).isoformat()
    with db.connect(SCHEMA) as con:
        con.execute(
            "INSERT INTO reminders (invoice_id, sent_at) VALUES (?, ?)",
            (invoice_id, sent_at),
        )
    return sent_at


def sent() -> dict[str, list[str]]:
    """Times of the sent reminders per invoice id, oldest first"""
    with db.connect(SCHEMA) as con:
        rows = con.execute(
            "SELECT invoice_id, sent_at FROM reminders ORDER BY id"
        ).fetchall()
    result: dict[str, list[str]] = {}
    for r in rows:
        result.setdefault(r["invoice_id"], []).append(r["sent_at"])
    return result
