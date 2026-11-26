"""Receipt / invoice / bill  ->  schema.Transaction.

Pipeline per file:
  1. Get text. PDFs: pdfplumber text layer; pages with too little text are
     rendered and OCR'd. Images: cleaned up with Pillow, then Tesseract.
  2. Parse fields with deterministic rules (keyword-anchored regexes, ranked
     fallbacks). No model, no network.
  3. Validate through the Pydantic model. Anything missing is reported as a
     warning so a human can fix it in the UI instead of the run failing.

Run on its own:
    python extractor.py testpack/receipts/*.jpg testpack/receipts/*.pdf
"""
from __future__ import annotations

import io
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable, Optional

from pydantic import ValidationError

from schema import Transaction
from settings import load_config

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}
PDF_EXT = {".pdf"}


@dataclass
class ExtractionResult:
    source_file: str
    transaction: Optional[Transaction]
    raw_text: str
    method: str  # "pdf-text", "pdf-ocr", "image-ocr"
    warnings: list[str] = field(default_factory=list)
    fields: dict = field(default_factory=dict)  # best-effort values, even if invalid

    @property
    def ok(self) -> bool:
        return self.transaction is not None


# --------------------------------------------------------------------------- text

def _ocr_image(img, cfg: dict) -> str:
    import pytesseract
    from PIL import Image, ImageOps

    if cfg["extraction"].get("tesseract_cmd"):
        pytesseract.pytesseract.tesseract_cmd = cfg["extraction"]["tesseract_cmd"]

    img = ImageOps.exif_transpose(img).convert("L")
    if img.width < 1400:  # Tesseract likes ~300 dpi glyphs; 2x minimum fixes 0/2 confusions
        scale = max(2.0, 1400 / img.width)
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    img = ImageOps.autocontrast(img, cutoff=1)
    # Binarise: kills paper texture and thermal-print fade.
    img = img.point(lambda p: 255 if p > 150 else 0)
    return pytesseract.image_to_string(
        img, lang=cfg["extraction"].get("ocr_language", "eng"), config="--psm 6"
    )


def get_text(path: str | Path, data: bytes | None = None, cfg: dict | None = None) -> tuple[str, str]:
    """Return (text, method). `data` lets the UI pass uploaded bytes directly."""
    from PIL import Image

    cfg = cfg or load_config()
    path = Path(path)
    ext = path.suffix.lower()
    blob = data if data is not None else path.read_bytes()

    if ext in PDF_EXT:
        import pdfplumber

        min_chars = cfg["extraction"].get("min_pdf_text_chars", 25)
        dpi = cfg["extraction"].get("ocr_dpi", 300)
        parts, used_ocr = [], False
        with pdfplumber.open(io.BytesIO(blob)) as pdf:
            for page in pdf.pages:
                txt = page.extract_text() or ""
                if len(txt.strip()) < min_chars:
                    txt = _ocr_image(page.to_image(resolution=dpi).original, cfg)
                    used_ocr = True
                parts.append(txt)
        return "\n".join(parts), ("pdf-ocr" if used_ocr else "pdf-text")

    if ext in IMAGE_EXT:
        return _ocr_image(Image.open(io.BytesIO(blob)), cfg), "image-ocr"

    raise ValueError(f"Unsupported file type: {ext}")


# -------------------------------------------------------------------------- parse

MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec"
DATE_PATTERNS = [
    (re.compile(r"\b(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})\b"), "ymd"),
    (re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})\b"), "xxy"),
    (re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?[\s\-/.]*({MONTHS})[a-z]*[\s\-/.,]*(\d{{4}})\b", re.I), "dmy_name"),
    (re.compile(rf"\b({MONTHS})[a-z]*[\s\-/.]*(\d{{1,2}})(?:st|nd|rd|th)?,?[\s\-/.]*(\d{{4}})\b", re.I), "mdy_name"),
]
MONTH_INDEX = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}

AMOUNT_RE = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)(?![\d])")
# Ranked: the first keyword that appears on a line with an amount wins.
TOTAL_KEYWORDS = [
    r"grand\s*total", r"total\s*amount\s*due", r"amount\s*due", r"total\s*due", r"balance\s*due",
    r"net\s*payable", r"amount\s*payable", r"total\s*payable", r"invoice\s*total", r"total\s*amount",
    r"(?<!sub)(?<!sub\s)total",
]
TAX_KEYWORDS = r"\b(?:gst|cgst|sgst|igst|vat|tax)\b"
DATE_KEYWORDS = re.compile(r"(invoice|bill|receipt|txn|transaction)?\s*date|dated|issued", re.I)
SKIP_DATE_KEYWORDS = re.compile(r"due\s*date|due\s*by|period|from|to\s*:|valid|expiry|next", re.I)
INVOICE_NO_RE = re.compile(
    r"(?:invoice|inv|bill|receipt|rcpt|txn|transaction)\s*(?:no\.?|number|num|#)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9\-/]{2,})", re.I
)
CURRENCY_HINTS = [
    (re.compile(r"₹|\bRs\.?\b|\bINR\b", re.I), "INR"),
    (re.compile(r"\bUSD\b|US\$|\$"), "USD"),
    (re.compile(r"€|\bEUR\b"), "EUR"),
    (re.compile(r"£|\bGBP\b"), "GBP"),
    (re.compile(r"\bAED\b"), "AED"),
]
VENDOR_SKIP = re.compile(
    r"^(tax\s+invoice|invoice|receipt|cash\s+memo|bill|original|duplicate|copy|welcome|thank|"
    r"gstin|gst|pan|phone|ph|tel|mob|email|www|http|date|time|address)\b",
    re.I,
)
# Characters Tesseract commonly swaps inside numbers.
OCR_DIGIT_FIX = str.maketrans({"O": "0", "o": "0", "S": "5", "l": "1", "I": "1", "B": "8"})


def _fix_ocr_numbers(line: str) -> str:
    """Repair tokens like '1,2O4.5O' that are clearly meant to be numbers."""
    def repl(m: re.Match) -> str:
        tok = m.group(0)
        digits = sum(c.isdigit() for c in tok)
        return tok.translate(OCR_DIGIT_FIX) if digits >= max(2, len(tok) // 2) else tok

    return re.sub(r"[0-9OolISB][0-9OolISB,.]*[0-9OolISB]", repl, line)


def _to_decimal(s: str) -> Optional[Decimal]:
    try:
        return Decimal(s.replace(",", ""))
    except InvalidOperation:
        return None


def _amounts_in(line: str) -> list[Decimal]:
    # Drop dates and percentages so "GST 18%" or "12/10/2026" are not amounts.
    clean = re.sub(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{2,4}", " ", line)
    clean = re.sub(r"\d+(?:\.\d+)?\s*%", " ", clean)
    out = []
    for m in AMOUNT_RE.finditer(clean):
        d = _to_decimal(m.group(1))
        if d is not None and d > 0:
            out.append(d)
    return out


def parse_date(text: str, dayfirst: bool = True) -> Optional[date]:
    for rx, kind in DATE_PATTERNS:
        for m in rx.finditer(text):
            try:
                a, b, c = m.groups()
                if kind == "ymd":
                    y, mo, d = int(a), int(b), int(c)
                elif kind == "xxy":
                    y = int(c) + (2000 if len(c) == 2 else 0)
                    x1, x2 = int(a), int(b)
                    if x1 > 12:
                        d, mo = x1, x2
                    elif x2 > 12:
                        mo, d = x1, x2
                    else:
                        d, mo = (x1, x2) if dayfirst else (x2, x1)
                elif kind == "dmy_name":
                    d, mo, y = int(a), MONTH_INDEX[b.lower()[:3]], int(c)
                else:
                    mo, d, y = MONTH_INDEX[a.lower()[:3]], int(b), int(c)
                return date(y, mo, d)
            except (ValueError, KeyError):
                continue
    return None


def find_date(lines: list[str], dayfirst: bool) -> tuple[Optional[date], bool]:
    """Return (date, anchored) where anchored means a 'Date' label was found."""
    for line in lines:
        if DATE_KEYWORDS.search(line) and not SKIP_DATE_KEYWORDS.search(line):
            d = parse_date(line, dayfirst)
            if d:
                return d, True
    for line in lines:
        if SKIP_DATE_KEYWORDS.search(line):
            continue
        d = parse_date(line, dayfirst)
        if d:
            return d, False
    return None, False


def find_total(lines: list[str]) -> tuple[Optional[Decimal], bool]:
    for kw in TOTAL_KEYWORDS:
        rx = re.compile(kw, re.I)
        # Bottom-up: the final total on a receipt is the one that is paid.
        for i in range(len(lines) - 1, -1, -1):
            line = lines[i]
            if rx.search(line) and not re.search(
                r"sub\s*-?\s*total|items?\s*total|qty|total\s*(?:tax|gst|cgst|sgst|igst|vat|savings|discount)",
                line, re.I,
            ):
                amts = _amounts_in(line)
                if not amts and i + 1 < len(lines):  # value printed on the next line
                    amts = _amounts_in(lines[i + 1])
                if amts:
                    return amts[-1], True
    every = [a for line in lines for a in _amounts_in(line) if a < Decimal("10000000")]
    return (max(every), False) if every else (None, False)


def find_subtotal(lines: list[str]) -> Optional[Decimal]:
    for line in lines:
        if re.search(r"sub\s*-?\s*total", line, re.I):
            amts = _amounts_in(line)
            if amts:
                return amts[-1]
    return None


def find_tax(lines: list[str]) -> Optional[Decimal]:
    total = Decimal(0)
    found = False
    for line in lines:
        if re.search(TAX_KEYWORDS, line, re.I) and not re.search(r"gstin|incl|total", line, re.I):
            amts = _amounts_in(line)
            if amts:
                total += amts[-1]
                found = True
    return total if found else None


def find_vendor(lines: list[str]) -> tuple[Optional[str], bool]:
    for line in lines[:8]:
        s = re.sub(r"[^\w&.,'\- ]", " ", line).strip(" .,-'")
        s = re.sub(r"\s{2,}", " ", s)
        letters = sum(c.isalpha() for c in s)
        if len(s) < 3 or letters < 3 or letters / max(len(s), 1) < 0.6:
            continue
        if VENDOR_SKIP.match(s) or parse_date(s) or DATE_KEYWORDS.search(s):
            continue
        return s.title() if s.isupper() else s, True
    return None, False


def find_currency(text: str, default: str) -> str:
    for rx, code in CURRENCY_HINTS:
        if rx.search(text):
            return code
    return default


def parse_text(text: str, source_file: str = "", cfg: dict | None = None, method: str = "") -> ExtractionResult:
    cfg = cfg or load_config()
    defaults = cfg["defaults"]
    lines = [_fix_ocr_numbers(l.strip()) for l in text.splitlines() if l.strip()]
    # Vendor detection must see the original letters, not digit-repaired ones.
    raw_lines = [l.strip() for l in text.splitlines() if l.strip()]

    vendor, v_anchor = find_vendor(raw_lines)
    inv_date, d_anchor = find_date(lines, defaults.get("dayfirst", True))
    total, t_anchor = find_total(lines)
    tax = find_tax(lines)
    m = INVOICE_NO_RE.search(text)
    invoice_no = m.group(1) if m else None
    currency = find_currency(text, defaults.get("currency", "INR"))

    warnings = []
    if not vendor:
        warnings.append("Vendor name not found")
    if not inv_date:
        warnings.append("Invoice date not found")
    elif not d_anchor:
        warnings.append("Date guessed (no 'Date' label next to it)")
    if total is None:
        warnings.append("Total amount not found")
    elif not t_anchor:
        warnings.append("Total guessed as the largest amount on the page")
    if tax is not None and total is not None and tax >= total:
        tax = None

    confidence = round((v_anchor + d_anchor + t_anchor) / 3 * (0.9 if "ocr" in method else 1.0), 2)
    subtotal = find_subtotal(lines)
    if subtotal is not None and total is not None:
        expected = subtotal + (tax or 0)
        if abs(expected - total) > Decimal("0.01") and abs(expected - total) / total < Decimal("0.05"):
            warnings.append(
                f"Totals don't add up: {subtotal} + tax {tax or 0} = {expected}, but total reads {total}. "
                "Likely an OCR digit error - please check."
            )
            confidence = round(confidence * 0.6, 2)
    fields = dict(
        vendor_name=vendor, invoice_date=inv_date, total_amount=total, currency=currency,
        invoice_number=invoice_no, tax_amount=tax, source_file=source_file, confidence=confidence,
    )
    txn = None
    try:
        txn = Transaction(**fields)
    except ValidationError as exc:
        for err in exc.errors():
            loc = ".".join(str(p) for p in err["loc"])
            msg = f"{loc}: {err['msg']}"
            if not any(loc.split("_")[0] in w.lower() for w in warnings):
                warnings.append(msg)
    return ExtractionResult(source_file, txn, text, method, warnings, fields)


def extract(path: str | Path, data: bytes | None = None, cfg: dict | None = None) -> ExtractionResult:
    cfg = cfg or load_config()
    name = Path(path).name
    try:
        text, method = get_text(path, data, cfg)
    except Exception as exc:  # noqa: BLE001 - surface any OCR/PDF failure to the user
        return ExtractionResult(name, None, "", "error", [f"Could not read file: {exc}"])
    return parse_text(text, name, cfg, method)


def extract_many(paths: Iterable[str | Path], cfg: dict | None = None) -> list[ExtractionResult]:
    cfg = cfg or load_config()
    return [extract(p, cfg=cfg) for p in paths]


def transaction_from_row(row: dict, cfg: dict | None = None) -> Transaction:
    """Build a Transaction from a (possibly user-edited) table row."""
    cfg = cfg or load_config()
    d = row["invoice_date"]
    if isinstance(d, str):
        d = parse_date(d, cfg["defaults"].get("dayfirst", True)) or datetime.fromisoformat(d).date()
    elif isinstance(d, datetime):
        d = d.date()
    elif hasattr(d, "date") and not isinstance(d, date):  # pandas Timestamp
        d = d.date()
    tax = row.get("tax_amount")
    return Transaction(
        vendor_name=str(row["vendor_name"]),
        invoice_date=d,
        total_amount=row["total_amount"],
        currency=row.get("currency") or cfg["defaults"].get("currency", "INR"),
        invoice_number=row.get("invoice_number") or None,
        tax_amount=None if tax in (None, "") or tax != tax else tax,  # tax != tax catches NaN
        source_file=row.get("source_file"),
        confidence=float(row.get("confidence") or 1.0),
    )


if __name__ == "__main__":
    targets = sys.argv[1:] or sorted(str(p) for p in (Path(__file__).parent / "testpack" / "receipts").glob("*"))
    for res in extract_many(targets):
        print(f"\n== {res.source_file}  [{res.method}]")
        if res.ok:
            print(json.dumps(res.transaction.model_dump(mode="json"), indent=2))
        else:
            print("  partial:", {k: str(v) for k, v in res.fields.items()})
        for w in res.warnings:
            print("  ! " + w)
