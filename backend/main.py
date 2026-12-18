import asyncio
import hashlib
import json
import logging
import os
import re
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path

import anyio
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

import bookkeeping
import db
import order
import payments
import reminders
import settings
import stock
from internetmarke import PRODUCT_GROSSBRIEF, Internetmarke
from invio import Invio, InvioDB
from mail import Mail
from models import Address
from ntfy import send_notification
from payments import payment_check_loop, run_payment_check
from printer import (
    INTERNETMARKE_SIZE,
    MFC_IP,
    BrotherMFC,
    debug_label,
    print_internetmarke,
    print_shipping_label,
)
from sendcloud import (
    CUSTOMS_FIELDS,
    Sendcloud,
    SendcloudError,
    alpha_2,
    apply_product_data,
    cancel_deadline,
    destination,
    needs_customs,
    parcel_weight,
    shipping_option,
)
from tracking import tracking_check_loop

load_dotenv()

DEBUG = os.getenv("DEBUG", default="False").lower() in ("true", "1", "t")

logging.info(f"DEBUG = {DEBUG}")

LABEL_PATH = os.getenv("LABEL_PATH", default="/opt/docker/invio/labels")

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.migrate()
    settings.migrate()
    tasks = [
        asyncio.create_task(payment_check_loop()),
        asyncio.create_task(tracking_check_loop()),
        asyncio.create_task(stock.stock_check_loop()),
        asyncio.create_task(stock.invoice_watch_loop()),
    ]
    yield
    for task in tasks:
        task.cancel()


app = FastAPI(lifespan=lifespan)


LABEL_DIR = os.path.realpath(LABEL_PATH)
INVOICE_NUMBER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def label_file(invoice_number: str, suffix: str) -> Path:
    """Path of a label file. Invoice numbers come from requests, so refuse
    anything that isn't a plain name or would leave the label folder."""
    if not INVOICE_NUMBER_RE.match(str(invoice_number)):
        raise ValueError("Invalid invoice number")
    path = os.path.normpath(os.path.join(LABEL_DIR, f"{invoice_number}{suffix}"))
    if not path.startswith(LABEL_DIR + os.sep):
        raise ValueError("Invalid invoice number")
    return Path(path)


def label_info(invoice_number) -> dict | None:
    try:
        meta = label_file(invoice_number, ".json")
        png = label_file(invoice_number, ".png")
    except ValueError:
        return None
    if not png.is_file():
        return None
    info = json.loads(meta.read_text()) if meta.is_file() else {}
    # Older labels have no creation time, the image was written with it
    created = (
        datetime.fromisoformat(info["created"])
        if info.get("created")
        else datetime.fromtimestamp(png.stat().st_mtime, UTC)
    )
    info["cancel_until"] = cancel_deadline(created).isoformat()
    return info


# Extra labels of an invoice, for goods sent later without an invoice of
# their own: INV-1.extra-1.png/.json, INV-1.extra-2.png/.json, ...
EXTRA_LABEL_RE = re.compile(r"^(?P<invoice>.+)\.extra-(?P<n>\d+)$")


def extra_labels() -> dict[str, list[dict]]:
    """Extra labels per invoice number, oldest first, cancelled ones left out"""
    labels: dict[str, list[tuple[int, dict]]] = {}
    for png in Path(LABEL_DIR).glob("*.extra-*.png"):
        if not (m := EXTRA_LABEL_RE.match(png.stem)):
            continue
        meta = label_info(png.stem)
        if meta is None:
            continue
        labels.setdefault(m["invoice"], []).append(
            (int(m["n"]), {**meta, "id": png.stem})
        )
    return {
        invoice: [meta for _, meta in sorted(items, key=lambda x: x[0])]
        for invoice, items in labels.items()
    }


def next_extra_label_id(invoice_number: str) -> str:
    """Cancelled extra labels keep their number, so it is never reused"""
    pattern = re.compile(rf"^{re.escape(invoice_number)}\.extra-(\d+)\.")
    numbers = [
        int(m[1])
        for f in Path(LABEL_DIR).glob(f"{invoice_number}.extra-*")
        if (m := pattern.match(f.name))
    ]
    return f"{invoice_number}.extra-{max(numbers, default=0) + 1}"


@app.get("/api/payments/check")
async def check_payments():
    return await run_payment_check(interactive=True)


def frontend_version() -> str | None:
    """index.html names the hashed assets, so it changes with every new build"""
    try:
        return hashlib.sha256(Path("static/index.html").read_bytes()).hexdigest()[:12]
    except OSError:
        return None


FRONTEND_VERSION = frontend_version()


@app.get("/api/payments/status")
async def payments_status():
    return {**payments.status(), "frontend": FRONTEND_VERSION}


def ship_to(customer: dict | None) -> str | None:
    """Country the parcel goes to, differs from the customer's country for
    French overseas territories"""
    try:
        return destination(customer["countryCode"], customer.get("postalCode") or "")
    except (KeyError, TypeError, ValueError):
        return None


def customs_needed(country: str | None) -> bool:
    """The parcel leaves the EU and needs a customs declaration"""
    try:
        return bool(country) and needs_customs(country)
    except (KeyError, ValueError):
        return False


@app.get("/api/invoices/{invoice_id}")
async def get_invoice(invoice_id: str):
    async with await Invio.create() as invio:
        invoice_data = await invio.get_invoice_data(invoice_id)
        customer_data = await invio.get_customer_data(invoice_data.get("customerId"))

        invoice_data["customer"] = customer_data

        invoice_data["label"] = label_info(invoice_data.get("invoiceNumber"))
        invoice_data["extraLabels"] = extra_labels().get(
            str(invoice_data.get("invoiceNumber")), []
        )
        invoice_data["shipTo"] = ship_to(customer_data)
        invoice_data["needsCustoms"] = customs_needed(invoice_data["shipTo"])
        invoice_data["reminders"] = reminders.sent().get(invoice_id, [])

        return invoice_data


@app.get("/api/invoices")
async def invoices():
    async with InvioDB() as db:
        rows = await db.query_invoices()
        invoices = [json.loads(r["invoice_json"]) for r in rows]
        extras = extra_labels()
        sent_reminders = reminders.sent()
        for i in invoices:
            i["label"] = label_info(i.get("invoiceNumber"))
            i["extraLabels"] = extras.get(str(i.get("invoiceNumber")), [])
            i["shipTo"] = ship_to(i.get("customer"))
            i["needsCustoms"] = customs_needed(i["shipTo"])
            i["reminders"] = sent_reminders.get(i.get("id"), [])
        invoices.sort(key=lambda x: x.get("invoiceNumber", 0), reverse=True)
        return {"invoices": invoices}


@app.post("/api/invoices/mark/paid")
async def mark_invoice_paid(data: dict):
    async with await Invio.create() as invio:
        await invio.set_status_paid(data.get("invoice_id", ""), data.get("method", ""))
    return JSONResponse({"success": True})


@app.post("/api/invoices/mark/complete")
async def mark_invoice_complete(data: dict):
    async with await Invio.create() as invio:
        await invio.set_status_complete(data.get("invoice_id", ""))
    return JSONResponse({"success": True})


@app.post("/api/invoices/print")
async def print_invoice(data: dict):
    async with await Invio.create() as invio:
        invoice_pdf = await invio.get_invoice_pdf(data.get("invoice_id", ""))
    printer = BrotherMFC(MFC_IP)
    await anyio.to_thread.run_sync(printer.print, invoice_pdf)
    return JSONResponse({"success": True})


# Statuses a payment reminder can be sent for, sent but not paid yet
REMINDER_STATUSES = {"sent", "overdue"}


def invoice_email(invoice_data: dict, kind: str = "invoice") -> tuple[str, str]:
    """Subject and text of the invoice or payment reminder email, from the
    template in the settings"""
    config = settings.load()
    values = {
        "name": (invoice_data.get("customer") or {}).get("name"),
        "invoice_number": invoice_data.get("invoiceNumber"),
    }
    return (
        settings.render(config[f"{kind}_email_subject"], values),
        settings.render(config[f"{kind}_email_body"], values),
    )


def _email_kind(data: dict, invoice_data: dict) -> tuple[str, JSONResponse | None]:
    """invoice or reminder, a reminder only for unpaid sent invoices. The
    response is the error to return, built from fixed texts only (no
    exception messages, they could expose internals)."""
    kind = data.get("kind") or "invoice"
    if kind not in ("invoice", "reminder"):
        msg = "Unknown email kind"
    elif kind == "reminder" and invoice_data.get("status") not in REMINDER_STATUSES:
        msg = "A payment reminder can only be sent for unpaid sent invoices"
    else:
        return kind, None
    return kind, JSONResponse({"success": False, "msg": msg}, status_code=400)


@app.post("/api/invoices/email/preview")
async def preview_invoice_email(data: dict):
    async with await Invio.create() as invio:
        invoice_data = await invio.get_invoice_data(data.get("invoice_id", ""))
    kind, error = _email_kind(data, invoice_data)
    if error is not None:
        return error
    subject, body = invoice_email(invoice_data, kind)
    return JSONResponse(
        {
            "subject": subject,
            "body": body,
            "recipient": (invoice_data.get("customer") or {}).get("email"),
        }
    )


@app.post("/api/invoices/email")
async def send_invoice_email(data: dict):
    """Send the invoice, or with kind "reminder" a payment reminder with the
    invoice attached again"""
    async with await Invio.create() as invio:
        invoice_data = await invio.get_invoice_data(data.get("invoice_id", ""))
        kind, error = _email_kind(data, invoice_data)
        if error is not None:
            return error
        subject, body = invoice_email(invoice_data, kind)
        # Text edited in the send dialog replaces the template
        if isinstance(data.get("subject"), str) and data["subject"].strip():
            subject = data["subject"].strip()
        if isinstance(data.get("body"), str) and data["body"].strip():
            body = data["body"]
        invoice_pdf = await invio.get_invoice_pdf(data.get("invoice_id", ""))
        if DEBUG:
            recipient = (invoice_data.get("customer") or {}).get("email")
            logging.info(
                f"DEBUG active, {kind} email not sent: '{subject}' to {recipient} "
                f"({len(invoice_pdf)} bytes PDF), status unchanged"
            )
            return JSONResponse({"success": True, "debug": True})
        m = Mail(subject, body, invoice_data, invoice_pdf)
        await m.send_invoice()
        if kind == "reminder":
            logging.info(f"Payment reminder for {invoice_data.get('invoiceNumber')}")
            return JSONResponse(
                {"success": True, "reminder": reminders.record(data["invoice_id"])}
            )
        # Re-sending must not move a paid/complete invoice back to "sent"
        elif invoice_data.get("status") == "draft":
            await invio.set_status_sent(data.get("invoice_id"))
    return JSONResponse({"success": True})


async def load_invoice(invoice_id: str) -> dict:
    """Invoice with customer, and the current customs data of the products"""
    async with await Invio.create() as invio:
        invoice_data = await invio.get_invoice_data(invoice_id)
        invoice_data["customer"] = await invio.get_customer_data(
            invoice_data.get("customerId")
        )
        products = await invio.get_products()
    return apply_product_data(invoice_data, products)


def open_label_costs(since: datetime | None) -> float:
    """Prices of the labels Sendcloud hasn't invoiced yet"""
    total = 0.0
    for f in Path(LABEL_DIR).glob("*.json"):
        # Only labels, not cancelled ones
        if f.name.endswith(".cancelled.json") or not f.with_suffix(".png").is_file():
            continue
        meta = json.loads(f.read_text())
        if "price" not in meta:
            continue
        created = datetime.fromisoformat(meta["created"])
        if since is None or created > since:
            total += meta["price"]
    return round(total, 2)


@app.get("/api/sendcloud/outstanding")
async def sendcloud_outstanding():
    try:
        async with Sendcloud() as sc:
            invoices = await sc.invoices()
    except (SendcloudError, httpx.HTTPError) as e:
        logging.error(f"Sendcloud invoices failed: {e}")
        return JSONResponse({"success": False, "msg": "Sendcloud invoices unavailable"})
    return JSONResponse(
        {
            "success": True,
            "open": open_label_costs(invoices["last_invoice"]),
            "unpaid": invoices["unpaid"],
            "unpaid_count": invoices["unpaid_count"],
        }
    )


@app.get("/api/internetmarke/balance")
async def internetmarke_balance():
    try:
        balance = await anyio.to_thread.run_sync(lambda: Internetmarke().get_balance())
    except Exception as e:  # noqa: BLE001 - inema raises plain exceptions
        logging.error(f"Portokasse balance failed: {e}")
        return JSONResponse({"success": False, "msg": "Portokasse unavailable"})
    return JSONResponse({"success": True, "balance": balance})


def is_germany(country_code: str | None) -> bool:
    try:
        return alpha_2(country_code or "") == "DE"
    except ValueError:
        return False


@app.get("/api/internetmarke/customers")
async def internetmarke_customers():
    # Internetmarke Großbrief is Germany only, so only offer German addresses
    async with await Invio.create() as invio:
        customers = await invio.get_customers()
    keys = ("id", "name", "contactName", "address", "postalCode", "city")
    result = [
        {k: c.get(k) or "" for k in keys}
        for c in customers
        if is_germany(c.get("countryCode"))
    ]
    result.sort(key=lambda c: c["name"].lower())
    return {"customers": result}


@app.post("/api/internetmarke/label")
async def internetmarke_label(data: dict):
    """Buy a Großbrief Internetmarke for an Invio customer or a manually
    entered address and print it on the QL-710W"""
    if customer_id := data.get("customer_id"):
        async with await Invio.create() as invio:
            customer = await invio.get_customer_data(customer_id)
        if not is_germany(customer.get("countryCode")):
            return JSONResponse(
                {"success": False, "msg": "Internetmarken are for Germany only"}
            )
        fields = {
            "name": customer.get("name"),
            "address": customer.get("address"),
            "postcode": customer.get("postalCode"),
            "city": customer.get("city"),
        }
    else:
        fields = data.get("address") or {}
    fields = {
        k: str(fields.get(k) or "").strip()
        for k in ("name", "address", "postcode", "city")
    }
    if missing := [k for k, v in fields.items() if not v]:
        return JSONResponse(
            {"success": False, "msg": f"Address incomplete: {', '.join(missing)}"}
        )
    if not re.fullmatch(r"\d{5}", fields["postcode"]):
        return JSONResponse({"success": False, "msg": "A German postcode has 5 digits"})

    label_path = Path(LABEL_PATH)
    if not label_path.is_dir():
        logging.error(f"Label path {LABEL_PATH} is not a directory")
        return JSONResponse(
            {"success": False, "msg": f"Label path ({LABEL_PATH}) does not exist!"}
        )

    # Not tied to an invoice, so name the label after the purchase time
    name = f"internetmarke-{datetime.now():%Y%m%d-%H%M%S-%f}"
    png = label_file(name, ".png")
    receiver = Address(**fields, country="DEU")

    if DEBUG:
        logging.info("DEBUG active, Internetmarke dryrun")
        debug_label(
            png,
            [f"{receiver.name}, {receiver.postcode} {receiver.city}"],
            size=INTERNETMARKE_SIZE,
        )
    else:
        try:
            im = Internetmarke()
            await anyio.to_thread.run_sync(
                im.order, label_path, name, receiver, PRODUCT_GROSSBRIEF
            )
        except Exception as e:  # noqa: BLE001 - inema raises plain exceptions
            logging.error(f"Internetmarke purchase failed: {e}")
            return JSONResponse(
                {"success": False, "msg": "Buying the Internetmarke failed"}
            )
        if not png.is_file():
            return JSONResponse(
                {"success": False, "msg": "Internetmarke bought but no label found"}
            )
    logging.info(f"Internetmarke {name} for {receiver.name}, {receiver.city}")

    # The stamp is paid for by now, so always tell that it was bought
    try:
        printed = await anyio.to_thread.run_sync(print_internetmarke, png)
    except Exception as e:  # noqa: BLE001 - printer offline, unreadable image, ...
        logging.error(f"Printing Internetmarke {name} failed: {e}")
        printed = False
    if not printed:
        return JSONResponse(
            {
                "success": False,
                "msg": f"Internetmarke bought, but printing failed ({png.name})",
            }
        )
    return JSONResponse(
        {"success": True, "msg": f"Internetmarke for {receiver.name} printed"}
    )


def customer_address(customer: dict) -> Address:
    return Address(
        name=customer["name"],
        address=customer["address"],
        city=customer["city"],
        postcode=customer["postalCode"],
        country=destination(customer["countryCode"], customer.get("postalCode") or ""),
        region=customer.get("region") or "",
        phone=customer.get("phone"),
        email=customer.get("email") or "",
    )


async def buy_label(
    label_id: str,
    invoice_data: dict,
    customer: dict,
    code: str,
    weight_g: int,
    gift: bool,
    extra_meta: dict | None = None,
) -> dict:
    """Buy a label at Sendcloud (a placeholder in DEBUG) and store it as
    label_id.png with its metadata in label_id.json. Raises SendcloudError
    with a message for the user."""
    if not Path(LABEL_PATH).is_dir():
        logging.error(f"Label path {LABEL_PATH} is not a directory")
        raise SendcloudError(f"Label path ({LABEL_PATH}) does not exist!")
    address = customer_address(customer)
    country = address.country

    if DEBUG:
        logging.info("DEBUG active, shipping label dryrun")
        debug_label(
            label_file(label_id, ".png"),
            [
                label_id,
                code,
                f"{country} {weight_g}g" + (" gift" if gift else ""),
            ],
        )
        meta = {
            "carrier": "debug",
            "shipping_option_code": code,
            "weight_g": weight_g,
        }
    else:
        async with Sendcloud() as sc:
            result = await sc.announce(invoice_data, address, code, weight_g, gift)
            # Sendcloud invoices the label later, keep its price for the
            # open shipping costs
            try:
                quote = await sc.quote(country, weight_g)
                result["price"] = quote["price"]
            except SendcloudError as e:
                logging.error(f"No price for the label of {label_id}: {e}")
        label_file(label_id, ".png").write_bytes(result.pop("label"))
        meta = {
            "shipping_option_code": code,
            "weight_g": weight_g,
            **result,
        }

    if gift:
        meta["gift"] = True
    meta.update(extra_meta or {})
    meta["created"] = datetime.now(UTC).isoformat()
    label_file(label_id, ".json").write_text(json.dumps(meta))
    logging.info(
        f"Shipping label {code} ({weight_g}g{', gift' if gift else ''}) created "
        f"for {label_id}"
    )
    return meta


@app.post("/api/shipping/label")
async def create_shipping_label(data: dict):
    invoice_data = await load_invoice(data.get("invoice_id", ""))
    customer = invoice_data["customer"]
    invoice_number = invoice_data["invoiceNumber"]
    # Overseas territories are stored as France by older orders
    country = destination(customer["countryCode"], customer.get("postalCode") or "")

    # No Sendcloud product for these countries, the label is bought manually
    if country in order.MANUAL_SHIPPING:
        return JSONResponse(
            {
                "success": False,
                "msg": f"Invoice {invoice_number} ships to "
                f"{country}: buy a DHL label for a 2kg Paket "
                "manually.",
            }
        )

    # Ship only after payment, and never twice
    if invoice_data.get("status") != "paid":
        return JSONResponse(
            {
                "success": False,
                "msg": f"Invoice {invoice_number} is {invoice_data.get('status')}, "
                "labels can only be bought for paid invoices.",
            }
        )
    if label_info(invoice_number) is not None:
        return JSONResponse(
            {"success": False, "msg": f"Invoice {invoice_number} already has a label."}
        )
    # DHL Kleinpaket within Germany, DHL Warenpost International Premium otherwise
    code = shipping_option(country)
    # Declared as a gift in the customs data, ignored where no customs
    # declaration is needed
    gift = bool(data.get("gift")) and needs_customs(country)
    # Heavier parcels get the next weight step of the same product
    estimate_g, weight_g = parcel_weight(invoice_data)
    logging.info(
        f"{invoice_number}: parcel estimated at {estimate_g:g}g, label for {weight_g}g"
    )

    try:
        meta = await buy_label(
            invoice_number, invoice_data, customer, code, weight_g, gift
        )
    except SendcloudError as e:
        return JSONResponse({"success": False, "msg": e.user_message})

    tracking_email = await send_tracking_email(invoice_data, meta)
    if tracking_email["sent"]:
        meta["tracking_email_sent"] = True
        label_file(invoice_number, ".json").write_text(json.dumps(meta))
    return JSONResponse(
        {
            "success": True,
            "msg": f"Shipping label {code} ({weight_g} g"
            f"{', gift' if gift else ''}) created",
            "label": label_info(invoice_number),
            "tracking_email": tracking_email,
        }
    )


@app.post("/api/shipping/extra-label")
async def create_extra_label(data: dict):
    """Another label to the customer of an invoice, for goods sent later
    without an invoice of their own (e.g. a missing part). The contents are
    picked from the goods, they give the weight and, outside the EU, the
    customs data, declared as a gift since nothing is charged for them."""
    async with await Invio.create() as invio:
        invoice_data = await invio.get_invoice_data(data.get("invoice_id", ""))
        customer = await invio.get_customer_data(invoice_data.get("customerId"))
        products = await invio.get_products()
    invoice_number = str(invoice_data["invoiceNumber"])
    country = destination(customer["countryCode"], customer.get("postalCode") or "")
    if country in order.MANUAL_SHIPPING:
        return JSONResponse(
            {
                "success": False,
                "msg": f"Invoice {invoice_number} ships to {country}: buy a DHL "
                "label manually.",
            }
        )

    goods = {
        p["id"]: p
        for p in products
        if p.get("category") == "goods" and p.get("isActive", True)
    }
    quantities: dict[str, int] = {}
    for item in data.get("items") or []:
        product = goods.get(item.get("productId"))
        try:
            quantity = int(item.get("quantity"))
        except (TypeError, ValueError):
            quantity = 0
        if product is None or quantity < 1:
            return JSONResponse(
                {"success": False, "msg": "Invalid product or quantity"}
            )
        quantities[product["id"]] = quantities.get(product["id"], 0) + quantity
    if not quantities:
        return JSONResponse(
            {"success": False, "msg": "Pick at least one product to send"}
        )

    label_id = next_extra_label_id(invoice_number)
    # Same shape as an invoice, for the weight and the customs declaration
    contents = {
        "invoiceNumber": label_id,
        "currency": invoice_data.get("currency", "EUR"),
        "items": [
            {
                "productId": product_id,
                "description": goods[product_id].get("name") or "",
                "quantity": quantity,
                "unitPrice": goods[product_id].get("unitPrice") or 0,
                **{f: goods[product_id].get(f) for f in CUSTOMS_FIELDS},
            }
            for product_id, quantity in quantities.items()
        ],
    }
    code = shipping_option(country)
    gift = needs_customs(country)
    estimate_g, weight_g = parcel_weight(contents)
    logging.info(
        f"{label_id}: parcel estimated at {estimate_g:g}g, label for {weight_g}g"
    )
    items = [
        {k: i[k] for k in ("productId", "description", "quantity")}
        for i in contents["items"]
    ]
    try:
        meta = await buy_label(
            label_id, contents, customer, code, weight_g, gift, {"items": items}
        )
    except SendcloudError as e:
        return JSONResponse({"success": False, "msg": e.user_message})

    async with stock.lock:
        before = stock.levels()
        booked = stock.book_extra(label_id, items)
    if booked:
        meta["stock"] = booked
        label_file(label_id, ".json").write_text(json.dumps(meta))
        await stock.notify_out_of_stock(before)

    invoice_data["customer"] = customer
    tracking_email = await send_tracking_email(invoice_data, meta)
    if tracking_email["sent"]:
        meta["tracking_email_sent"] = True
        label_file(label_id, ".json").write_text(json.dumps(meta))
    return JSONResponse(
        {
            "success": True,
            "msg": f"Extra shipping label {code} ({weight_g} g"
            f"{', gift' if gift else ''}) created",
            "label": {**label_info(label_id), "id": label_id},
            "tracking_email": tracking_email,
        }
    )


async def send_tracking_email(invoice_data: dict, meta: dict) -> dict:
    """Mail the tracking link to the customer. The label is already bought at
    this point, so problems are only reported, never raised."""
    config = settings.load()
    if not config["tracking_email_enabled"]:
        return {"sent": False, "msg": "Tracking email is disabled"}
    tracking_url = meta.get("tracking_url")
    if DEBUG:
        tracking_url = tracking_url or "https://example.com/tracking/DEBUG"
    if not tracking_url:
        return {"sent": False, "msg": "Sendcloud returned no tracking link"}
    customer = invoice_data.get("customer") or {}
    if not customer.get("email"):
        return {"sent": False, "msg": "Customer has no email address"}

    values = {
        "tracking_link": tracking_url,
        "tracking_number": meta.get("tracking_number"),
        "name": customer.get("name"),
        "invoice_number": invoice_data.get("invoiceNumber"),
    }
    subject = settings.render(config["tracking_email_subject"], values)
    body = settings.render(config["tracking_email_body"], values)

    if DEBUG:
        logging.info(
            f"DEBUG active, tracking email not sent: '{subject}' to "
            f"{customer['email']}\n{body}"
        )
        return {"sent": False, "msg": "Dry run (DEBUG): tracking email NOT sent"}
    try:
        await Mail(subject, body, invoice_data).send_tracking()
    except Exception as e:  # noqa: BLE001 - the label itself already worked
        logging.error(f"Tracking email for {values['invoice_number']} failed: {e}")
        return {"sent": False, "msg": "Tracking email failed, see the log"}
    return {"sent": True, "msg": f"Tracking email sent to {customer['email']}"}


@app.get("/api/settings")
async def get_settings():
    return {
        **settings.load(),
        "invoice_placeholders": settings.INVOICE_PLACEHOLDERS,
        "tracking_placeholders": settings.TRACKING_PLACEHOLDERS,
    }


@app.put("/api/settings")
async def update_settings(data: dict):
    try:
        return settings.save(data)
    except settings.SettingsError as e:
        return JSONResponse({"success": False, "msg": e.user_message}, status_code=400)


@app.post("/api/shipping/print")
async def print_shipping(data: dict):
    invoice_number = data.get("invoice_number")
    try:
        label = label_file(invoice_number, ".png")
    except ValueError:
        return JSONResponse({"success": False, "msg": "Invalid invoice number"})
    meta = label_info(invoice_number)
    if meta is None:
        logging.info(f"No shipping label found for invoice number {invoice_number}")
        return JSONResponse(
            {
                "success": False,
                "msg": f"No shipping label found for invoice number {invoice_number}",
            }
        )
    result = await anyio.to_thread.run_sync(print_shipping_label, label)
    if result:
        # Shown in the app, labels printed already are marked there
        printed = datetime.now(UTC).isoformat()
        meta_file = label_file(invoice_number, ".json")
        meta = json.loads(meta_file.read_text()) if meta_file.is_file() else {}
        meta["printed"] = printed
        label_file(invoice_number, ".json").write_text(json.dumps(meta))
        return JSONResponse(
            {"success": True, "msg": "Shipping label printed", "printed": printed}
        )
    logging.info("Printing failed")
    return JSONResponse({"success": False, "msg": "Printing failed"})


@app.get("/api/shipping/tracking/{invoice_number}")
async def shipping_tracking(invoice_number: str):
    """Full tracking history of a parcel, newest event first, for the timeline"""
    try:
        label_file(invoice_number, ".png")
    except ValueError:
        return JSONResponse(
            {"success": False, "msg": "Invalid invoice number"}, status_code=400
        )
    meta = label_info(invoice_number)
    if not meta or not meta.get("tracking_number"):
        return JSONResponse(
            {"success": False, "msg": f"No tracked parcel for {invoice_number}"},
            status_code=404,
        )
    try:
        async with Sendcloud() as sc:
            tracking = await sc.tracking(meta["tracking_number"])
    except SendcloudError as e:
        return JSONResponse({"success": False, "msg": e.user_message}, status_code=502)
    events = sorted(
        tracking.get("events") or [],
        key=lambda e: e.get("event_at") or "",
        reverse=True,
    )
    return {
        "success": True,
        "tracking_number": meta["tracking_number"],
        "tracking_url": meta.get("tracking_url"),
        "expected_delivery_date": (tracking.get("details") or {}).get(
            "expected_delivery_date"
        ),
        "events": [
            {
                k: e.get(k)
                for k in (
                    "event_at",
                    "event_type",
                    "phase",
                    "sub_status",
                    "exception",
                    "status_type",
                    "description",
                )
            }
            for e in events
        ],
    }


@app.post("/api/shipping/cancel")
async def cancel_shipping(data: dict):
    invoice_number = data.get("invoice_number")
    try:
        label_file(invoice_number, ".png")
    except ValueError:
        return JSONResponse({"success": False, "msg": "Invalid invoice number"})
    meta = label_info(invoice_number)
    if meta is None:
        return JSONResponse(
            {
                "success": False,
                "msg": f"No shipping label found for invoice number {invoice_number}",
            }
        )
    msg = "Debug label removed"
    if shipment_id := meta.get("shipment_id"):
        try:
            async with Sendcloud() as sc:
                result = await sc.cancel(shipment_id)
            msg = result.get("message", "Shipment cancelled")
        except SendcloudError as e:
            # Already cancelled (e.g. in the Sendcloud panel), clean up locally anyway
            if e.status_code != 409 or "already" not in e.user_message:
                return JSONResponse({"success": False, "msg": e.user_message})
            msg = "Shipment was already cancelled"

    # Keep the cancelled label around, but out of the way
    for ext in ("png", "json"):
        f = label_file(invoice_number, f".{ext}")
        if f.is_file():
            f.rename(label_file(invoice_number, f".cancelled.{ext}"))
    # Goods of an extra label go back into stock
    if meta.get("stock"):
        async with stock.lock:
            stock.return_extra(invoice_number, meta["stock"], meta.get("items") or [])
    logging.info(f"Shipping label for {invoice_number} cancelled: {msg}")
    return JSONResponse({"success": True, "msg": msg})


async def _goods() -> dict:
    """Active goods from Invio, the products stock can be kept for"""
    async with await Invio.create() as invio:
        products = await invio.get_products()
    return {
        p["id"]: p
        for p in products
        if p.get("category") == "goods" and p.get("isActive", True)
    }


async def _shipped_and_reserved() -> tuple[dict[str, int], dict[str, int]] | None:
    """Pieces of the booked invoices per product: shipped once the invoice
    is marked complete in Invio, reserved (subtracted, but still on the
    shelf) until then. None when Invio's database can't be read."""
    try:
        async with InvioDB() as invio_db:
            statuses = await invio_db.invoice_statuses()
    except Exception as e:  # noqa: BLE001 - the stock is shown without them
        logging.error(f"Invoice statuses for the stock failed: {e}")
        return None
    shipped: dict[str, int] = {}
    reserved: dict[str, int] = {}
    for item in stock.booked_items():
        complete = statuses.get(item["invoice_id"]) == "complete"
        target = shipped if complete else reserved
        target[item["product_id"]] = (
            target.get(item["product_id"], 0) + item["quantity"]
        )
    return shipped, reserved


async def _stock_response(goods: dict) -> dict:
    levels = stock.levels()
    expected = stock.expected()
    shipped, reserved = await _shipped_and_reserved() or (None, None)
    return {
        "products": [
            {
                "id": p["id"],
                "name": p.get("name"),
                # None: not tracked, unlimited
                "stock": levels.get(p["id"]),
                # None: no delivery expected
                "expected": expected.get(p["id"]),
                # None: Invio's invoice statuses unavailable
                "shipped": shipped.get(p["id"], 0) if shipped is not None else None,
                "reserved": reserved.get(p["id"], 0) if reserved is not None else None,
            }
            for p in goods.values()
        ],
        "history": stock.history(200),
    }


@app.get("/api/stock")
async def get_stock():
    return await _stock_response(await _goods())


def _stock_request(data: dict, goods: dict, allow_none: bool) -> tuple:
    product = goods.get(data.get("productId"))
    if product is None:
        raise stock.StockError("Unknown product")
    quantity = data.get("quantity")
    if quantity is None and allow_none:
        return product, None, str(data.get("note") or "")[:200]
    try:
        quantity = int(quantity)
    except (TypeError, ValueError):
        raise stock.StockError("Invalid quantity") from None
    return product, quantity, str(data.get("note") or "")[:200]


@app.post("/api/stock/receive")
async def stock_receive(data: dict):
    """Book in newly arrived goods"""
    goods = await _goods()
    try:
        product, quantity, note = _stock_request(data, goods, allow_none=False)
        async with stock.lock:
            stock.receive(product["id"], product["name"], quantity, note)
    except stock.StockError as e:
        return JSONResponse({"success": False, "msg": e.user_message}, status_code=400)
    payments.mark_changed()
    return await _stock_response(goods)


@app.post("/api/stock/expect")
async def stock_expect(data: dict):
    """Set the expected delivery of a product, quantity null removes it"""
    goods = await _goods()
    try:
        product, quantity, note = _stock_request(data, goods, allow_none=True)
        due = data.get("due") or None
        if due is not None:
            try:
                due = date.fromisoformat(due).isoformat()
            except (TypeError, ValueError):
                raise stock.StockError("Invalid date") from None
        async with stock.lock:
            stock.expect(product["id"], quantity, due, note)
    except stock.StockError as e:
        return JSONResponse({"success": False, "msg": e.user_message}, status_code=400)
    payments.mark_changed()
    return await _stock_response(goods)


@app.post("/api/stock/correct")
async def stock_correct(data: dict):
    """Set the stock after counting, quantity null stops tracking"""
    goods = await _goods()
    try:
        product, quantity, note = _stock_request(data, goods, allow_none=True)
        async with stock.lock:
            stock.correct(product["id"], product["name"], quantity, note)
    except stock.StockError as e:
        return JSONResponse({"success": False, "msg": e.user_message}, status_code=400)
    payments.mark_changed()
    return await _stock_response(goods)


def _bookkeeping_error(e: bookkeeping.BookkeepingError) -> JSONResponse:
    return JSONResponse({"success": False, "msg": e.user_message}, status_code=400)


def _year(year: int | None) -> int:
    if year is None:
        return date.today().year
    if not 2000 <= year <= 2100:
        raise HTTPException(status_code=400, detail="Invalid year")
    return year


@app.get("/api/bookkeeping")
async def get_bookkeeping(year: int | None = None):
    return await bookkeeping.overview(_year(year))


@app.post("/api/bookkeeping/entries")
async def create_bookkeeping_entry(data: dict):
    try:
        return bookkeeping.create(data)
    except bookkeeping.BookkeepingError as e:
        return _bookkeeping_error(e)


@app.put("/api/bookkeeping/entries/{entry_id}")
async def update_bookkeeping_entry(entry_id: int, data: dict):
    try:
        return bookkeeping.update(entry_id, data)
    except bookkeeping.BookkeepingError as e:
        return _bookkeeping_error(e)


@app.delete("/api/bookkeeping/entries/{entry_id}")
async def delete_bookkeeping_entry(entry_id: int):
    try:
        bookkeeping.delete(entry_id)
    except bookkeeping.BookkeepingError as e:
        return _bookkeeping_error(e)
    return {"success": True}


@app.post("/api/bookkeeping/entries/{entry_id}/receipt")
async def upload_bookkeeping_receipt(entry_id: int, file: UploadFile):
    content = await file.read(bookkeeping.MAX_RECEIPT_BYTES + 1)
    try:
        return bookkeeping.attach_receipt(entry_id, file.filename or "", content)
    except bookkeeping.BookkeepingError as e:
        return _bookkeeping_error(e)


@app.delete("/api/bookkeeping/entries/{entry_id}/receipt")
async def delete_bookkeeping_receipt(entry_id: int):
    try:
        return bookkeeping.remove_receipt(entry_id)
    except bookkeeping.BookkeepingError as e:
        return _bookkeeping_error(e)


@app.get("/api/bookkeeping/entries/{entry_id}/receipt")
async def get_bookkeeping_receipt(entry_id: int):
    found = bookkeeping.receipt(entry_id)
    if found is None:
        raise HTTPException(status_code=404, detail="No receipt")
    path, media_type, name = found
    # Inline, so PDFs and images open in the browser instead of downloading
    return FileResponse(
        path, media_type=media_type, filename=name, content_disposition_type="inline"
    )


@app.get("/api/bookkeeping/report")
async def bookkeeping_report(year: int | None = None, receipts: bool = True):
    year = _year(year)
    pdf = await bookkeeping.report(year, receipts)
    return Response(
        pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="Buchhaltung-{year}.pdf"'
        },
    )


@app.get("/api/order/products")
async def get_products():
    # Public (order.bouni.de): only active products and only the fields the
    # order form needs
    async with await Invio.create() as invio:
        products = await invio.get_products()
    levels = stock.levels()
    expected = stock.expected()
    return [
        {
            **{k: p.get(k) for k in ("id", "name", "unitPrice", "category", "weightG")},
            # None: stock not tracked, unlimited
            "stock": levels.get(p.get("id")),
            # Only that more is on the way and when, quantity and note
            # (supplier) are internal. None: nothing expected or not tracked
            "restock": (
                {"due": expected[p.get("id")]["due"]}
                if p.get("id") in expected and p.get("id") in levels
                else None
            ),
        }
        for p in products
        if p.get("isActive", True)
    ]


@app.get("/api/order/shipping")
async def order_shipping(country: str, goods_g: float = 0, postcode: str = ""):
    # Only for the price shown in the form, submitting recalculates the weight
    # from the product data
    if not order.valid_country(country):
        return JSONResponse({"success": False, "msg": "Invalid country"})
    if not 0 <= goods_g <= order.MAX_GOODS_G:
        return JSONResponse({"success": False, "msg": "Invalid weight"})
    if len(postcode) > 20:
        return JSONResponse({"success": False, "msg": "Invalid postal code"})
    country = destination(country, postcode)
    try:
        quote = await order.shipping_quote(country, goods_g)
    except (SendcloudError, ValueError) as e:
        logging.error(f"Shipping quote for {country} failed: {e}")
        return JSONResponse({"success": False, "msg": "No shipping price available"})
    return JSONResponse(
        {"success": True, "name": quote["name"], "price": quote["price_rounded"]}
    )


@app.get("/api/order/regions")
async def order_regions(country: str):
    return JSONResponse({"regions": order.regions(country)})


@app.post("/api/order/submit")
async def submit_order(data: dict, request: Request):
    # Bots fill in the hidden "website" field, pretend everything worked
    if data.get("website"):
        logging.info("Order dropped by honeypot")
        return JSONResponse({"success": True})

    # Caddy appends the real client IP as the last X-Forwarded-For entry,
    # everything before it is client controlled
    client_ip = (
        request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
        or request.client.host
    )
    if order.rate_limited(client_ip):
        logging.info(f"Order rate limit hit by {client_ip}")
        return JSONResponse(
            {"success": False, "msg": "Too many orders, please try again later."},
            status_code=429,
        )

    async with await Invio.create() as invio:
        products = await invio.get_products()
        try:
            values, items = order.validate(data, products)
            quote = await order.shipping_quote(
                values["country"], order.goods_weight(items, products)
            )
        except order.OrderError as e:
            return JSONResponse(
                {"success": False, "msg": e.user_message}, status_code=400
            )
        except (SendcloudError, ValueError) as e:
            logging.error(f"Shipping quote failed: {e}")
            return JSONResponse(
                {"success": False, "msg": "Could not calculate the shipping costs."},
                status_code=502,
            )

        items.append(order.shipping_item(products, values["country"], quote))
        customer_data = {
            "name": f"{values['firstname']} {values['lastname']}",
            "contactName": values["contact"],
            "email": values["email"],
            "phone": values["phone"],
            "address": values["address"],
            "postalCode": values["postalcode"],
            "city": values["city"],
            # Ignored by Invio versions without the region field
            "region": values["region"],
            "countryCode": values["country"],
        }
        total = sum(i["unitPrice"] * i["quantity"] for i in items)
        summary = "\n".join(f"{i['quantity']} x {i['description']}" for i in items)

        # The lock keeps two orders from selling the same last piece
        async with stock.lock:
            try:
                stock.check_available(items)
            except stock.StockError as e:
                return JSONResponse(
                    {"success": False, "msg": e.user_message}, status_code=409
                )

            if DEBUG:
                logging.info(
                    f"DEBUG active, no invoice created: {customer_data} {items}"
                )
                return JSONResponse({"success": True, "debug": True, "total": total})

            customer = order.find_customer(await invio.get_customers(), customer_data)
            if customer is None:
                customer = await invio.create_customer(customer_data)
            invoice = await invio.create_invoice(
                {"customerId": customer["id"], "status": "draft", "items": items}
            )
            stock_before = stock.book_order(invoice, items)
        await stock.notify_out_of_stock(stock_before)

    logging.info(f"Order {invoice.get('invoiceNumber')} from {customer_data['email']}")
    try:
        await send_notification(
            title=f"New order {invoice.get('invoiceNumber')}",
            message=f"{customer_data['name']} ({customer_data['countryCode']}), "
            f"{total:.2f} EUR\n{summary}",
            tags=["package"],
            priority=4,
        )
    except Exception as e:  # noqa: BLE001 - the order itself already worked
        logging.error(f"ntfy notification failed: {e}")

    return JSONResponse({"success": True, "total": total})


@app.post("/paypal/ipn")
async def paypal_ipn_listener(request: Request):

    form_data = await request.form()
    payload = dict(form_data)

    if not payload:
        raise HTTPException(status_code=400, detail="Empty payload")

    verify_payload = {"cmd": "_notify-validate", **payload}

    async with httpx.AsyncClient() as client:
        response = await client.post(
            "https://ipnpb.paypal.com/cgi-bin/webscr", data=verify_payload
        )

    if response.text.strip() != "VERIFIED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid IPN signature"
        )

    payment_status = payload.get("payment_status")

    if payment_status == "Completed":
        amount = payload.get("mc_gross")
        currency = payload.get("mc_currency")
        first_name = payload.get("first_name", "")
        last_name = payload.get("last_name", "")
        full_name = f"{first_name} {last_name}".strip()

        note = payload.get("memo") or payload.get("custom", "")

        logging.info(
            f"Direct Payment Received: {amount} {currency} from {full_name}. Note: {note}"
        )

        async with await Invio.create() as invio:
            raw_invoices = await invio.get_invoices()

            for i in raw_invoices:
                if i.get("status") == "sent":
                    inv_num = str(i.get("invoiceNumber"))
                    if inv_num in note:
                        invoice_data = await invio.get_invoice_data(i.get("id"))
                        result = payments.evaluate_payments(
                            [{"amount": amount, "method": "PayPal"}],
                            float(invoice_data.get("total") or 0),
                        )
                        # Partial payments are added up by the payment check,
                        # which also sends the notification for them
                        if invoice_data.get("total") is None or not result["paid"]:
                            logging.info(
                                f"{inv_num}: {amount} {currency} via PayPal (IPN) "
                                "doesn't cover the invoice, left to the payment check"
                            )
                            continue
                        logging.info(f"Match found: {inv_num} via PayPal (IPN)")
                        await invio.set_status_paid(i.get("id"), "PayPal")
                        payments.mark_changed()
                        await send_notification(
                            title="PayPal Payment received",
                            message=f"{amount} {currency} from {full_name}. Note: {note}",
                            tags=["money_with_wings"],
                            priority=5,
                        )

    return {"status": "ok"}


STATIC_DIR = os.path.realpath("static")

app.mount("/assets", StaticFiles(directory="static/assets"), name="assets")


@app.get("/{full_path:path}")
async def serve_frontend(full_path: str):
    # Serve the file only if it really is inside the static folder, so paths
    # like "../../invio.db" can't read anything else
    file_path = os.path.normpath(os.path.join(STATIC_DIR, full_path))
    if file_path.startswith(STATIC_DIR + os.sep) and os.path.isfile(file_path):
        return FileResponse(file_path)
    # Otherwise, return index.html to let Vue Router handle it
    return FileResponse("static/index.html")
