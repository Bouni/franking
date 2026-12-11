"""Stock of the goods, in the SQLite database (see db.py). Only products with
a stock entry are tracked, everything else is unlimited, so stock tracking
starts per product with its first booking.

Stock goes down when an order is placed in the order form, and when an
invoice created in Invio leaves draft (background check). It goes back up
when such an invoice gets voided. The background check runs as soon as an
invoice changes in Invio, and every STOCK_CHECK_INTERVAL seconds anyway.

A product can have an expected delivery, a reminder that more is on the
way. Booking in goods for the product clears it."""

import asyncio
import logging
import os
from datetime import datetime, timezone

from dotenv import load_dotenv

import db
import payments
from invio import Invio, InvioDB
from ntfy import send_notification

load_dotenv()

DEBUG = os.getenv("DEBUG", default="False").lower() in ("true", "1", "t")

# Off in DEBUG, a dev instance would book the real invoices into its stock
STOCK_CHECK_INTERVAL = int(
    os.getenv("STOCK_CHECK_INTERVAL", default="0" if DEBUG else "300")
)

# How often Invio's database is looked at for changed invoices
INVOICE_WATCH_INTERVAL = int(os.getenv("INVOICE_WATCH_INTERVAL", default="30"))

# Invoice statuses that count as sold, draft doesn't
COUNTED_STATUSES = {"sent", "paid", "complete", "overdue"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
-- Tracked products, a product without a row is unlimited
CREATE TABLE IF NOT EXISTS stock (
    product_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    quantity INTEGER NOT NULL
);
-- Invoices whose goods were subtracted, to count them only once and to
-- return the goods when they get voided
CREATE TABLE IF NOT EXISTS invoices (
    invoice_id TEXT PRIMARY KEY,
    number TEXT,
    source TEXT NOT NULL,
    restored INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS invoice_items (
    invoice_id TEXT NOT NULL REFERENCES invoices (invoice_id),
    product_id TEXT NOT NULL,
    name TEXT,
    quantity INTEGER NOT NULL,
    PRIMARY KEY (invoice_id, product_id)
);
-- Deliveries on the way, one per product, cleared when goods are booked in
CREATE TABLE IF NOT EXISTS expected (
    product_id TEXT PRIMARY KEY,
    quantity INTEGER NOT NULL,
    due TEXT,
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    product_id TEXT NOT NULL,
    product TEXT,
    change INTEGER NOT NULL,
    quantity INTEGER,
    reason TEXT NOT NULL,
    invoice TEXT,
    note TEXT NOT NULL DEFAULT ''
);
"""

# Orders, bookings and the background check run in the same event loop,
# the lock keeps a check and the following booking together (e.g. two
# orders for the last piece)
lock = asyncio.Lock()


class StockError(Exception):
    def __init__(self, msg: str):
        super().__init__(msg)
        # Text that may be shown to the user
        self.user_message = msg


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _db():
    return db.connect(SCHEMA)


def levels() -> dict[str, int]:
    """Stock of the tracked products"""
    with _db() as con:
        return {
            r["product_id"]: r["quantity"]
            for r in con.execute("SELECT product_id, quantity FROM stock")
        }


def expected() -> dict[str, dict]:
    """Expected deliveries per product, due is a date (YYYY-MM-DD) or None"""
    with _db() as con:
        return {
            r["product_id"]: {
                "quantity": r["quantity"],
                "due": r["due"],
                "note": r["note"],
            }
            for r in con.execute("SELECT * FROM expected")
        }


def expect(product_id: str, quantity: int | None, due: str | None, note: str = ""):
    """Set the expected delivery of a product, quantity None removes it"""
    with _db() as con:
        if quantity is None:
            con.execute("DELETE FROM expected WHERE product_id = ?", (product_id,))
            return
        if quantity < 1:
            raise StockError("The quantity must be at least 1")
        con.execute(
            "INSERT OR REPLACE INTO expected VALUES (?, ?, ?, ?)",
            (product_id, quantity, due, note),
        )


def booked_items() -> list[dict]:
    """Pieces per product and invoice that were subtracted and not
    returned (voided), to tell reserved from shipped ones"""
    with _db() as con:
        rows = con.execute(
            "SELECT invoice_id, it.product_id, it.quantity FROM invoice_items it "
            "JOIN invoices i USING (invoice_id) WHERE i.restored = 0"
        )
        return [dict(r) for r in rows]


def history(limit: int = 200) -> list[dict]:
    """Stock changes, newest first"""
    with _db() as con:
        rows = con.execute(
            "SELECT at, product_id, product, change, quantity, reason, invoice, "
            "note FROM history ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in rows]


def _since(con) -> str | None:
    row = con.execute("SELECT value FROM meta WHERE key = 'since'").fetchone()
    return row["value"] if row else None


def _change(
    con,
    product_id: str,
    name: str,
    change: int,
    reason: str,
    invoice: str | None = None,
    note: str = "",
):
    # Invoices created in Invio before the first booking don't count
    con.execute("INSERT OR IGNORE INTO meta VALUES ('since', ?)", (_now(),))
    con.execute(
        "INSERT INTO stock VALUES (?, ?, ?) ON CONFLICT (product_id) DO UPDATE "
        "SET quantity = quantity + excluded.quantity, name = excluded.name",
        (product_id, name, change),
    )
    quantity = con.execute(
        "SELECT quantity FROM stock WHERE product_id = ?", (product_id,)
    ).fetchone()["quantity"]
    con.execute(
        "INSERT INTO history (at, product_id, product, change, quantity, reason, "
        "invoice, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (_now(), product_id, name, change, quantity, reason, invoice, note),
    )


def receive(product_id: str, name: str, quantity: int, note: str = ""):
    """Book in newly arrived goods"""
    if quantity < 1:
        raise StockError("The quantity must be at least 1")
    with _db() as con:
        _change(con, product_id, name, quantity, "received", note=note)
        # The expected delivery arrived
        con.execute("DELETE FROM expected WHERE product_id = ?", (product_id,))


def correct(product_id: str, name: str, quantity: int | None, note: str = ""):
    """Set the stock after counting, None stops tracking the product. The
    stock may be set below zero, like invoices from Invio can take it there,
    to account for goods sold but not booked in yet."""
    with _db() as con:
        row = con.execute(
            "SELECT quantity FROM stock WHERE product_id = ?", (product_id,)
        ).fetchone()
        if quantity is None:
            if row is not None:
                con.execute("DELETE FROM stock WHERE product_id = ?", (product_id,))
                con.execute(
                    "INSERT INTO history (at, product_id, product, change, "
                    "quantity, reason, note) VALUES (?, ?, ?, 0, NULL, "
                    "'untracked', ?)",
                    (_now(), product_id, name, note),
                )
            return
        current = row["quantity"] if row else 0
        _change(con, product_id, name, quantity - current, "corrected", note=note)


def _tracked_items(con, items: list[dict]) -> dict[str, int]:
    """Quantities per tracked product of invoice items, items without a
    product (shipping costs) and untracked products are left out"""
    tracked = {r["product_id"] for r in con.execute("SELECT product_id FROM stock")}
    quantities: dict[str, int] = {}
    for item in items:
        product_id = item.get("productId")
        if product_id in tracked:
            quantities[product_id] = quantities.get(product_id, 0) + int(
                item.get("quantity") or 0
            )
    return quantities


def check_available(items: list[dict]):
    """Raise StockError when a tracked product of an order hasn't enough
    stock. Call under lock and book with book_order before releasing it."""
    names = {i.get("productId"): i.get("description") for i in items}
    with _db() as con:
        quantities = _tracked_items(con, items)
    stock = levels()
    for product_id, quantity in quantities.items():
        if stock[product_id] < quantity:
            name = names[product_id]
            raise StockError(
                f"{name} is out of stock"
                if stock[product_id] <= 0
                else f"Only {stock[product_id]} × {name} available"
            )


def _register(con, invoice_id, number, source, quantities, names):
    con.execute(
        "INSERT INTO invoices (invoice_id, number, source) VALUES (?, ?, ?)",
        (invoice_id, number, source),
    )
    con.executemany(
        "INSERT INTO invoice_items VALUES (?, ?, ?, ?)",
        [
            (invoice_id, product_id, names.get(product_id), quantity)
            for product_id, quantity in quantities.items()
        ],
    )


def book_order(invoice: dict, items: list[dict]) -> dict[str, int]:
    """Subtract the goods of an order form order once its invoice exists, and
    remember the invoice so the background check doesn't count it again and
    returns the goods when it's voided. Returns the stock before."""
    before = levels()
    number = invoice.get("invoiceNumber")
    names = {i.get("productId"): i.get("description") for i in items}
    with _db() as con:
        quantities = _tracked_items(con, items)
        for product_id, quantity in quantities.items():
            _change(con, product_id, names[product_id], -quantity, "ordered", number)
        _register(con, invoice["id"], number, "order form", quantities, names)
    return before


def book_extra(label_id: str, items: list[dict]) -> dict[str, int]:
    """Subtract the goods sent with an extra label (no invoice of their own).
    Returns the subtracted quantities of the tracked products, to return them
    when the label is cancelled."""
    names = {i.get("productId"): i.get("description") for i in items}
    with _db() as con:
        quantities = _tracked_items(con, items)
        for product_id, quantity in quantities.items():
            _change(
                con, product_id, names[product_id], -quantity, "extra label", label_id
            )
    return quantities


def return_extra(label_id: str, quantities: dict[str, int], items: list[dict]):
    """Return the goods of a cancelled extra label (see book_extra)"""
    names = {i.get("productId"): i.get("description") for i in items}
    tracked = levels()
    with _db() as con:
        for product_id, quantity in quantities.items():
            # Untracked meanwhile: nothing to return to
            if product_id in tracked:
                _change(
                    con,
                    product_id,
                    names.get(product_id) or product_id,
                    quantity,
                    "extra label cancelled",
                    label_id,
                )


async def notify_out_of_stock(before: dict[str, int]):
    """ntfy notification for products that just ran out"""
    with _db() as con:
        names = {
            r["product_id"]: r["name"]
            for r in con.execute("SELECT product_id, name FROM stock")
        }
    for product_id, quantity in levels().items():
        if quantity <= 0 < before.get(product_id, 1):
            try:
                await send_notification(
                    title=f"Out of stock: {names[product_id]}",
                    message=f"Stock is {quantity}, book in new goods in franking. "
                    "The order form doesn't offer it any more.",
                    tags=["package", "warning"],
                    priority=4,
                )
            except Exception as e:  # noqa: BLE001 - the stock is booked anyway
                logging.error(f"ntfy notification failed: {e}")


async def check_invoices() -> int:
    """Count invoices created in Invio once they leave draft, and return the
    goods of voided invoices. Returns how many invoices were booked."""
    async with lock:
        before = levels()
        if not before:
            return 0
        with _db() as con:
            since = _since(con) or _now()
            known = {
                r["invoice_id"]: dict(r)
                for r in con.execute("SELECT * FROM invoices").fetchall()
            }
        booked = 0
        async with await Invio.create() as invio:
            for i in await invio.get_invoices():
                invoice_id, status = i.get("id"), i.get("status")
                number = str(i.get("invoiceNumber"))
                registered = known.get(invoice_id)

                if status == "voided" and registered and not registered["restored"]:
                    with _db() as con:
                        rows = con.execute(
                            "SELECT * FROM invoice_items WHERE invoice_id = ?",
                            (invoice_id,),
                        ).fetchall()
                        for item in rows:
                            # Untracked meanwhile: nothing to return to
                            if item["product_id"] in before:
                                _change(
                                    con,
                                    item["product_id"],
                                    item["name"] or item["product_id"],
                                    item["quantity"],
                                    "voided",
                                    number,
                                )
                        con.execute(
                            "UPDATE invoices SET restored = 1 WHERE invoice_id = ?",
                            (invoice_id,),
                        )
                    booked += 1
                    logging.info(f"Stock of voided {number} returned")
                    continue

                if registered or status not in COUNTED_STATUSES:
                    continue
                if (i.get("createdAt") or "") < since:
                    continue
                items = (await invio.get_invoice_data(invoice_id)).get("items") or []
                names = {it.get("productId"): it.get("description") for it in items}
                with _db() as con:
                    quantities = _tracked_items(con, items)
                    for product_id, quantity in quantities.items():
                        _change(
                            con,
                            product_id,
                            names.get(product_id) or product_id,
                            -quantity,
                            "invoiced",
                            number,
                        )
                    _register(con, invoice_id, number, "invio", quantities, names)
                booked += 1
                logging.info(f"Stock of {number} (created in Invio) subtracted")
        if booked:
            payments.mark_changed()
            await notify_out_of_stock(before)
        return booked


async def stock_check_loop():
    """Background task, started with the app"""
    if STOCK_CHECK_INTERVAL <= 0:
        logging.info("Automatic stock check disabled")
        return
    logging.info(f"Automatic stock check every {STOCK_CHECK_INTERVAL} s")
    while True:
        await asyncio.sleep(STOCK_CHECK_INTERVAL)
        try:
            await check_invoices()
        except Exception as e:  # noqa: BLE001 - keep checking next time
            logging.error(f"Stock check failed: {e}")


async def invoice_watch_loop():
    """Background task, started with the app: when an invoice changes in
    Invio, book the stock right away and let the open pages reload (the
    reserved and shipped pieces follow the invoice status)"""
    if INVOICE_WATCH_INTERVAL <= 0:
        logging.info("Invoice watch disabled")
        return
    logging.info(f"Invoices watched for changes every {INVOICE_WATCH_INTERVAL} s")
    version = None
    failing = False
    while True:
        try:
            async with InvioDB() as invio_db:
                current = await invio_db.invoices_version()
            failing = False
        except Exception as e:  # noqa: BLE001 - keep watching
            # Only once until it works again, not every few seconds
            if not failing:
                logging.error(f"Invoice watch failed: {e}")
            failing = True
            current = version
        if version is not None and current != version:
            # The check books real invoices, off where the stock check is
            if STOCK_CHECK_INTERVAL > 0:
                try:
                    await check_invoices()
                except Exception as e:  # noqa: BLE001 - the regular check retries
                    logging.error(f"Stock check failed: {e}")
            payments.mark_changed()
        version = current
        await asyncio.sleep(INVOICE_WATCH_INTERVAL)
