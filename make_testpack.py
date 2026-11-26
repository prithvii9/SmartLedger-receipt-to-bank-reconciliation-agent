"""Generate the synthetic SmartLedger test pack.

Creates testpack/receipts/ (5 JPG photos, 4 text PDFs, 1 scanned image-only PDF)
and testpack/bank_statement.csv (50 rows) with a known answer key in
testpack/expected.json. Every vendor is fictional.

    python make_testpack.py            # regenerate everything (deterministic)

Scenarios covered:
  exact match, processor prefixes in bank text, posting lag, tip on top of the
  bill, partial payment, cheque cleared late, image-only PDF needing OCR, a
  receipt with no bank line, a same-amount decoy from another vendor, and two
  same-vendor bank lines where only one amount is right.
"""
from __future__ import annotations

import csv
import json
import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent
PACK = ROOT / "testpack"
RECEIPTS = PACK / "receipts"
D = Decimal
W = 34  # receipt line width in characters


@dataclass
class Receipt:
    file: str
    vendor: str
    address: list[str]
    doc_title: str
    number_label: str
    number: str
    when: date
    items: list[tuple[str, Decimal]]
    gst_rate: Decimal
    extra_lines: list[str]
    # bank side
    bank_desc: str | None
    bank_date: date | None
    bank_amount_fn: object  # callable(total) -> Decimal
    expected: str
    note: str

    @property
    def subtotal(self) -> Decimal:
        return sum((a for _, a in self.items), D(0))

    @property
    def tax(self) -> Decimal:
        return (self.subtotal * self.gst_rate / 100).quantize(D("0.01"))

    @property
    def total(self) -> Decimal:
        return self.subtotal + self.tax


def money(d: Decimal) -> str:
    return f"{d:,.2f}"


def row(label: str, value: str, width: int = W) -> str:
    return label + " " * max(1, width - len(label) - len(value)) + value


def receipt_lines(r: Receipt) -> list[str]:
    half = (r.tax / 2).quantize(D("0.01"))
    lines = [r.vendor.upper(), *r.address, "GSTIN: 27AAAAA0000A1Z5", "-" * W, r.doc_title.center(W).rstrip(),
             f"{r.number_label}: {r.number}", f"Date: {r.when:%d/%m/%Y}", *r.extra_lines, "-" * W]
    for name, amt in r.items:
        lines.append(row(name, money(amt)))
    lines += ["-" * W, row("Sub Total", money(r.subtotal))]
    if r.tax:
        lines += [row(f"CGST {r.gst_rate / 2}%", money(half)), row(f"SGST {r.gst_rate / 2}%", money(r.tax - half))]
    lines += ["=" * W, row("GRAND TOTAL Rs.", money(r.total)), "=" * W, "Thank you! Visit again."]
    return lines


# ------------------------------------------------------------------ scenarios

def build_receipts() -> list[Receipt]:
    same = lambda t: t  # noqa: E731
    return [
        Receipt("r01_brewhaus_coffee.jpg", "Brewhaus Coffee Co.", ["12 Linking Road, Bandra West", "Mumbai 400050"],
                "RECEIPT", "Receipt No", "BH-88213", date(2026, 10, 3),
                [("Cappuccino x2", D("480.00")), ("Almond Croissant x2", D("420.00")), ("Cold Brew", D("281.00"))],
                D("5"), ["Time: 09:42  Table: 4"],
                "SQ *BREWHAUS COFFEE", date(2026, 10, 3), same, "Matched", "exact match behind a Square prefix"),
        Receipt("r02_metro_office_supplies.pdf", "Metro Office Supplies Pvt Ltd", ["Unit 7, Andheri MIDC", "Mumbai 400093"],
                "TAX INVOICE", "Invoice No", "INV-20431", date(2026, 10, 5),
                [("A4 Paper Ream x10", D("3200.00")), ("Toner Cartridge", D("3000.00")),
                 ("Desk Organiser x2", D("1000.00"))],
                D("18"), ["Payment Terms: Net 15"],
                "POS METRO OFFICE SUPP", date(2026, 10, 7), same, "Matched", "2-day posting lag, abbreviated vendor"),
        Receipt("r03_skyline_electricity.pdf", "Skyline Electricity Board", ["Consumer No: 1100293847", "Ward 14, Thane"],
                "ELECTRICITY BILL", "Bill No", "SEB-2026-10-55821", date(2026, 10, 8),
                [("Energy Charges 412 kWh", D("2946.00")), ("Fixed Charges", D("200.00")),
                 ("Electricity Duty", D("146.25"))],
                D("0"), ["Billing Period: 01/09/2026 to 30/09/2026", "Due Date: 22/10/2026"],
                "BILLPAY SKYLINE ELEC BRD", date(2026, 10, 10), same, "Matched", "utility bill paid 2 days later"),
        Receipt("r04_lotus_restaurant.jpg", "Lotus Restaurant", ["3 Church Street", "Bengaluru 560001"],
                "BILL", "Bill No", "LR-5521", date(2026, 10, 9),
                [("Paneer Tikka", D("450.00")), ("Veg Biryani x2", D("760.00")), ("Butter Naan x4", D("320.00")),
                 ("Mango Lassi x3", D("420.00"))],
                D("5"), ["Covers: 4  Server: Anil"],
                "LOTUS RESTAURANT BLR", date(2026, 10, 10), lambda t: (t * D("1.10")).quantize(D("0.01")),
                "Discrepancy", "card charged 10% more (tip added)"),
        Receipt("r05_cloudnest_hosting.pdf", "CloudNest Hosting", ["Plot 22, HITEC City", "Hyderabad 500081"],
                "TAX INVOICE", "Invoice No", "CN-INV-7781", date(2026, 10, 12),
                [("Business VPS - 12 months", D("4200.00")), ("Managed Backups", D("800.00"))],
                D("18"), ["Customer ID: SME-30021"],
                "NEFT/CLOUDNEST HOSTING", date(2026, 10, 13), lambda t: D("5000.00"),
                "Discrepancy", "partial payment of the invoice"),
        Receipt("r06_urban_fuel.jpg", "Urban Fuel Station", ["NH-48, Km 32", "Gurugram 122001"],
                "CASH MEMO", "Txn No", "UF-990431", date(2026, 10, 14),
                [("Diesel 42.3 L", D("3904.76"))],
                D("5"), ["Pump: 3  Vehicle: MH01AB1234"],
                "UPI/URBAN FUEL STN", date(2026, 10, 14), same, "Matched", "UPI prefix and abbreviation"),
        Receipt("r07_greenleaf_grocers_scan.pdf", "Greenleaf Grocers", ["45 MG Road", "Pune 411001"],
                "RECEIPT", "Receipt No", "GG-11872", date(2026, 10, 16),
                [("Basmati Rice 5kg", D("725.00")), ("Olive Oil 1L", D("690.00")), ("Tea 500g", D("371.81"))],
                D("5"), ["Cashier: 02"],
                "GREENLEAF GROCERS", date(2026, 10, 17), same, "Matched", "scanned image-only PDF -> OCR fallback"),
        Receipt("r08_printpro_stationers.jpg", "PrintPro Stationers", ["8 Station Road", "Nashik 422001"],
                "RECEIPT", "Receipt No", "PP-3390", date(2026, 10, 18),
                [("Business Cards x500", D("550.00")), ("Lamination", D("69.05"))],
                D("5"), [],
                None, None, same, "Unreconciled", "paid in cash - no bank line; a same-amount decoy exists"),
        Receipt("r09_techmart_electronics.pdf", "TechMart Electronics", ["Shop 4, Lamington Road", "Mumbai 400007"],
                "TAX INVOICE", "Invoice No", "TM-2026-0912", date(2026, 10, 2),
                [("27in Monitor", D("16100.85"))],
                D("18"), ["Paid by: Cheque 004512"],
                "TECHMART ELECTRONICS CHQ 004512", date(2026, 10, 15), same,
                "Discrepancy", "cheque cleared 13 days after the invoice"),
        Receipt("r10_quickcab_rides.jpg", "QuickCab Rides", ["Trip ID: QC-7XK29", "Airport T2 -> Lower Parel"],
                "RIDE RECEIPT", "Receipt No", "QC-55120", date(2026, 10, 20),
                [("Base Fare", D("150.00")), ("Distance 18.4 km", D("216.38")), ("Tolls", D("26.00"))],
                D("5"), ["Driver: Sunil"],
                "QUICKCAB RIDES", date(2026, 10, 20), same, "Matched", "two QuickCab bank lines, only one amount fits"),
    ]


# ------------------------------------------------------------------ renderers

def _font(size: int):
    for path in ("/System/Library/Fonts/Menlo.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
                 "C:/Windows/Fonts/consola.ttf", "DejaVuSansMono.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def render_image(lines: list[str], seed: int, scan: bool = False) -> Image.Image:
    rnd = random.Random(seed)
    font = _font(26)
    pad, lh = 40, 36
    img = Image.new("L", (W * 16 + pad * 2, lh * len(lines) + pad * 2), 255 if scan else rnd.randint(232, 246))
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        ink = rnd.randint(20, 70)
        draw.text((pad + rnd.randint(-2, 2), pad + i * lh), line, fill=ink, font=font)
    # Messiness: paper speckle, slight blur, small skew.
    px = img.load()
    for _ in range(img.width * img.height // 120):
        x, y = rnd.randrange(img.width), rnd.randrange(img.height)
        px[x, y] = max(0, px[x, y] - rnd.randint(30, 90))
    img = img.filter(ImageFilter.GaussianBlur(0.6))
    img = img.rotate(rnd.uniform(-1.2, 1.2), expand=True, fillcolor=255, resample=Image.BICUBIC)
    return img.convert("RGB")


def _pdf_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_text_pdf(lines: list[str], path: Path) -> None:
    """Minimal single-page PDF with a real text layer (Courier), no extra deps."""
    size, lead, top = 11, 15, 800
    body = ["BT", f"/F1 {size} Tf", f"{lead} TL", f"60 {top} Td"]
    body += [f"({_pdf_escape(l)}) Tj T*" for l in lines]
    body.append("ET")
    stream = "\n".join(body).encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))


# ------------------------------------------------------------------ bank CSV

NOISE_VENDORS = [
    "AMZN MKTP IN", "SWIGGY INSTAMART", "AIRTEL POSTPAID", "JIO FIBER", "GOOGLE WORKSPACE", "ZOHO BOOKS SUBSCR",
    "IRCTC TICKET", "HP PETROL PUMP", "DMART STORE", "BLUE DART COURIER", "MSEDCL ELECTRICITY", "LINKEDIN PREMIUM",
    "CANVA PRO", "OLA RIDES", "INDIGO AIRLINES", "MAKEMYTRIP", "OFFICE CHAI POINT", "URBAN COMPANY",
    "BOOKMYSHOW", "CROMA RETAIL",
]


def build_bank(receipts: list[Receipt]) -> tuple[list[dict], dict]:
    rnd = random.Random(42)
    rows: list[dict] = []
    answer = {}

    for r in receipts:
        if r.bank_desc:
            amt = r.bank_amount_fn(r.total)
            rows.append(dict(date=r.bank_date, desc=r.bank_desc, debit=amt, credit=None, tag=r.file))
    # Decoy: same amount as the PrintPro cash receipt, different vendor, same day.
    printpro = next(r for r in receipts if r.file.startswith("r08"))
    rows.append(dict(date=printpro.when, desc="FOODIEGO ORDER 88123", debit=printpro.total, credit=None, tag="decoy"))
    # Second QuickCab line on the previous day with a different fare.
    rows.append(dict(date=date(2026, 10, 19), desc="QUICKCAB RIDES", debit=D("389.00"), credit=None, tag="quickcab-other"))

    receipt_amounts = {r.total for r in receipts}
    rows.append(dict(date=date(2026, 10, 1), desc="NEFT/ACME RETAIL LLP SALES", debit=None, credit=D("185000.00"), tag="noise"))
    rows.append(dict(date=date(2026, 10, 15), desc="IMPS/CLIENT PAYMENT ORION", debit=None, credit=D("64250.00"), tag="noise"))
    rows.append(dict(date=date(2026, 10, 1), desc="OFFICE RENT OCT", debit=D("45000.00"), credit=None, tag="noise"))
    rows.append(dict(date=date(2026, 10, 7), desc="SALARY BATCH OCT", debit=D("96000.00"), credit=None, tag="noise"))
    rows.append(dict(date=date(2026, 10, 20), desc="GST PAYMENT CHALLAN", debit=D("18430.00"), credit=None, tag="noise"))
    rows.append(dict(date=date(2026, 10, 31), desc="BANK CHARGES SMS ALERT", debit=D("17.70"), credit=None, tag="noise"))
    while len(rows) < 50:
        amt = D(rnd.randint(9900, 950000)) / 100
        if amt in receipt_amounts:
            continue
        d = date(2026, 10, 1) + timedelta(days=rnd.randint(0, 30))
        rows.append(dict(date=d, desc=rnd.choice(NOISE_VENDORS), debit=amt, credit=None, tag="noise"))

    rows.sort(key=lambda x: (x["date"], x["desc"]))
    bal = D("250000.00")
    for i, rw in enumerate(rows, 1):
        bal += (rw["credit"] or 0) - (rw["debit"] or 0)
        rw["balance"] = bal
        rw["row_id"] = i
        if rw["tag"] not in ("noise",):
            answer.setdefault(rw["tag"], []).append(i)
    return rows, answer


def main() -> None:
    RECEIPTS.mkdir(parents=True, exist_ok=True)
    for old in RECEIPTS.glob("*"):
        old.unlink()
    receipts = build_receipts()
    for i, r in enumerate(receipts):
        lines = receipt_lines(r)
        out = RECEIPTS / r.file
        if r.file.endswith(".jpg"):
            render_image(lines, seed=i).save(out, "JPEG", quality=72)
        elif "_scan" in r.file:
            render_image(lines, seed=i, scan=True).save(out, "PDF", resolution=150)
        else:
            write_text_pdf(lines, out)

    rows, answer = build_bank(receipts)
    with open(PACK / "bank_statement.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Date", "Description", "Debit", "Credit", "Balance"])
        for rw in rows:
            w.writerow([rw["date"].strftime("%d/%m/%Y"), rw["desc"],
                        money(rw["debit"]) if rw["debit"] else "", money(rw["credit"]) if rw["credit"] else "",
                        money(rw["balance"])])

    expected = {
        r.file: dict(vendor=r.vendor, date=r.when.isoformat(), total=str(r.total), bucket=r.expected,
                     bank_row=(answer.get(r.file) or [None])[0], note=r.note)
        for r in receipts
    }
    expected["_bank_only_rows"] = answer.get("decoy", []) + answer.get("quickcab-other", [])
    (PACK / "expected.json").write_text(json.dumps(expected, indent=2))
    print(f"Wrote {len(receipts)} receipts to {RECEIPTS} and {len(rows)} bank rows.")
    for r in receipts:
        print(f"  {r.file:36s} {money(r.total):>10s}  -> {r.expected:12s} ({r.note})")


if __name__ == "__main__":
    main()
