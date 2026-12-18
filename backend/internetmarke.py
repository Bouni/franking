import logging
import os
import zipfile
from pathlib import Path

import inema.rest as ir
from dotenv import load_dotenv
from inema.data import products

from models import Address

load_dotenv()

DHL_API_KEY = os.getenv("DHL_API_KEY")
DHL_API_SECRET = os.getenv("DHL_API_SECRET")
PORTOKASSE_USER = os.getenv("PORTOKASSE_USER")
PORTOKASSE_PASS = os.getenv("PORTOKASSE_PASS")

SENDER_NAME = os.getenv("SENDER_NAME")
SENDER_ADDRESS = os.getenv("SENDER_ADDRESS")
SENDER_POSTCODE = os.getenv("SENDER_POSTCODE")
SENDER_CITY = os.getenv("SENDER_CITY")
SENDER_COUNTRY = os.getenv("SENDER_COUNTRY")

LABEL_PATH = os.getenv("LABEL_PATH", default="/opt/docker/invio/labels")

# Notes:
# Format 216 = Brother DK-22225 Endlos-Etikett 38mm
# Product 21 = Großbrief
# Product 10051 = Großbrief Intern. GK

# Großbrief, 1.80 €, Germany only, up to 500g
PRODUCT_GROSSBRIEF = 21


class Internetmarke:
    def __init__(self):
        self.sender = Address(
            name=SENDER_NAME,
            address=SENDER_ADDRESS,
            city=SENDER_CITY,
            postcode=SENDER_POSTCODE,
            country=SENDER_COUNTRY,
        )
        self.session = ir.Session(
            client=DHL_API_KEY,
            secret=DHL_API_SECRET,
            user=PORTOKASSE_USER,
            password=PORTOKASSE_PASS,
        )

    def get_balance(self):
        return self.session.balance

    def get_formats(self):
        return [
            format
            for format in self.session.get_formats()
            if "brother" in format["name"].lower()
        ]

    def get_products(self):
        return products.items()

    def is_purchased(self, invoice_number: str) -> bool:
        label_file = Path(LABEL_PATH) / f"{invoice_number}.png"
        return label_file.is_file()

    def check_health(self):
        return ir.check_health()

    def user_profile(self):
        return self.session.profile()

    def _extract_zip(self, path: Path, filename: str):
        fp = path / f"{filename}.zip"
        if not fp.is_file():
            logging.error(f"Zipfile {fp} not found!")
            return
        with zipfile.ZipFile(path / f"{filename}.zip", "r") as zip_ref:
            zip_ref.extract("0.png", path)
            os.rename(path / "0.png", path / f"{filename}.png")

    def order(
        self,
        path: Path,
        invoice_number: str,
        receiver: Address,
        product: int,
        dryrun: bool = False,
    ):
        oid = self.session.create_order()
        if receiver.phone:
            r = ir.mk_addr(
                name=receiver.name,
                line=receiver.address,
                postcode=receiver.postcode,
                city=receiver.city,
                country=receiver.country,
                line2=receiver.phone,
            )
        else:
            r = ir.mk_addr(
                name=receiver.name,
                line=receiver.address,
                postcode=receiver.postcode,
                city=receiver.city,
                country=receiver.country,
            )
        p = ir.mk_png_pos(
            product,
            sender=ir.mk_addr(
                name=self.sender.name,
                line=self.sender.address,
                postcode=self.sender.postcode,
                city=self.sender.city,
                country=self.sender.country,
            ),
            receiver=r,
        )
        t = ir.calc_total(p)
        body = ir.mk_png_req(oid, p, t)
        fn = str(path / f"{invoice_number}.zip")
        if not dryrun:
            logging.info("Checkout Internetmarke")
            d = self.session.checkout_png(body, fn)
            logging.info("Extract Internetmarke")
            self._extract_zip(path, invoice_number)
        else:
            logging.info("Dryrun, skip checkout Internetmarke")
            d = None
            logging.info("Dryrun, extract dummy Internetmarke")
            self._extract_zip(path, "label")
        return {"oid": oid, "p": p, "t": t, "fn": fn, "d": d}
