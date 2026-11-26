"""Pydantic v2 models shared by every SmartLedger module.

Run on its own to see validation in action:
    python schema.py
"""
from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

TWO_PLACES = Decimal("0.01")
ISO_CURRENCIES = {"INR", "USD", "EUR", "GBP", "AED", "SGD", "AUD", "CAD", "JPY"}


def _money(value: Decimal) -> Decimal:
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


class Transaction(BaseModel):
    """One receipt, invoice or bill after extraction."""

    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, validate_assignment=True, frozen=False
    )

    vendor_name: str = Field(min_length=1, max_length=120)
    invoice_date: date
    total_amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    currency: str = Field(default="INR", min_length=3, max_length=3)

    invoice_number: Optional[str] = Field(default=None, max_length=60)
    tax_amount: Optional[Decimal] = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    source_file: Optional[str] = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)

    @field_validator("total_amount", "tax_amount", mode="before")
    @classmethod
    def _coerce_money(cls, v):
        if v is None or isinstance(v, Decimal):
            return _money(v) if isinstance(v, Decimal) else v
        if isinstance(v, float):
            v = repr(v)  # avoid binary float artefacts
        if isinstance(v, str):
            v = v.replace(",", "").strip()
        return _money(Decimal(str(v)))

    @field_validator("currency", mode="before")
    @classmethod
    def _upper_currency(cls, v):
        v = (v or "INR").strip().upper()
        if v not in ISO_CURRENCIES:
            raise ValueError(f"unsupported currency {v!r}")
        return v

    @field_validator("invoice_date")
    @classmethod
    def _sane_date(cls, v: date):
        if not (date(2000, 1, 1) <= v <= date(2100, 1, 1)):
            raise ValueError("invoice_date outside 2000-2100")
        return v


class BankLine(BaseModel):
    """One debit row from the bank statement."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    row_id: int
    posted_date: date
    description: str
    amount: Decimal = Field(gt=0)
    direction: str = Field(default="debit", pattern="^(debit|credit)$")

    @field_validator("amount", mode="before")
    @classmethod
    def _coerce(cls, v):
        return Transaction._coerce_money(v)


class Bucket(str, Enum):
    MATCHED = "Matched"
    DISCREPANCY = "Discrepancy"
    UNRECONCILED = "Unreconciled"


class MatchResult(BaseModel):
    """A receipt, a bank line, or a pair of both, assigned to one bucket."""

    model_config = ConfigDict(extra="forbid")

    bucket: Bucket
    transaction: Optional[Transaction] = None
    bank_line: Optional[BankLine] = None
    score: float = Field(default=0.0, ge=0.0, le=1.0)
    vendor_score: float = 0.0
    amount_diff: Optional[Decimal] = None
    days_diff: Optional[int] = None
    reasons: list[str] = Field(default_factory=list)
    match_stage: str = ""  # "exact", "fuzzy" or ""

    @property
    def side(self) -> str:
        if self.transaction and self.bank_line:
            return "pair"
        return "receipt only" if self.transaction else "bank only"


if __name__ == "__main__":
    t = Transaction(vendor_name="  Brewhaus Coffee Co. ", invoice_date="2026-10-03", total_amount="1,240.5")
    print(t.model_dump_json(indent=2))
    try:
        Transaction(vendor_name="x", invoice_date="2026-10-03", total_amount=-5)
    except Exception as exc:  # noqa: BLE001
        print("Rejected as expected:", exc.errors()[0]["msg"])
