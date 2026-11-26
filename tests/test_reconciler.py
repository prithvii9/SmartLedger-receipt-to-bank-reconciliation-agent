"""Unit + end-to-end tests. Unit tests need no Tesseract; the end-to-end test
is skipped automatically when Tesseract is not installed.

    pytest -q
"""
from __future__ import annotations

import json
import shutil
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from extractor import parse_date, parse_text  # noqa: E402
from reconciler import load_bank_csv, normalize_vendor, reconcile, vendor_similarity  # noqa: E402
from schema import BankLine, Bucket, Transaction  # noqa: E402
from settings import load_config  # noqa: E402

CFG = load_config()


def T(vendor, d, amt, **kw):
    return Transaction(vendor_name=vendor, invoice_date=d, total_amount=amt, **kw)


def B(i, d, desc, amt, direction="debit"):
    return BankLine(row_id=i, posted_date=d, description=desc, amount=amt, direction=direction)


# ------------------------------------------------------------------ schema

def test_schema_rejects_negative_and_extra_fields():
    with pytest.raises(Exception):
        T("Acme", date(2026, 1, 1), "-1")
    with pytest.raises(Exception):
        Transaction(vendor_name="Acme", invoice_date=date(2026, 1, 1), total_amount=1, colour="red")


def test_schema_money_is_quantised():
    assert T("Acme", date(2026, 1, 1), "1,234.5").total_amount == Decimal("1234.50")


# ------------------------------------------------------------------ vendor normalisation

@pytest.mark.parametrize("receipt,bank", [
    ("Brewhaus Coffee Co.", "SQ *BREWHAUS COFFEE"),
    ("Skyline Electricity Board", "BILLPAY SKYLINE ELEC BRD"),
    ("Urban Fuel Station", "UPI/URBAN FUEL STN"),
    ("TechMart Electronics", "TECHMART ELECTRONICS CHQ 004512"),
])
def test_vendor_variants_match(receipt, bank):
    assert vendor_similarity(receipt, bank, CFG) >= CFG["reconciliation"]["vendor_match_threshold"]


def test_different_vendors_do_not_match():
    assert vendor_similarity("PrintPro Stationers", "FOODIEGO ORDER 88123", CFG) < 60


def test_normalize_strips_prefix_numbers_and_noise():
    assert normalize_vendor("POS METRO OFFICE SUPP 99812", CFG) == "metro office supplies"


# ------------------------------------------------------------------ engine

def test_exact_match():
    rep = reconcile([T("Lotus Restaurant", date(2026, 10, 9), "2047.50")],
                    [B(1, date(2026, 10, 9), "LOTUS RESTAURANT", "2047.50")], CFG)
    assert [r.bucket for r in rep.results] == [Bucket.MATCHED]
    assert rep.results[0].match_stage == "exact"


def test_posting_lag_within_window_is_matched():
    rep = reconcile([T("Acme Traders", date(2026, 10, 1), "100")],
                    [B(1, date(2026, 10, 4), "ACME TRADERS", "100")], CFG)
    assert rep.results[0].bucket == Bucket.MATCHED


def test_tip_is_discrepancy_with_reason():
    rep = reconcile([T("Lotus Restaurant", date(2026, 10, 9), "2000")],
                    [B(1, date(2026, 10, 9), "LOTUS RESTAURANT", "2200")], CFG)
    r = rep.results[0]
    assert r.bucket == Bucket.DISCREPANCY and r.amount_diff == Decimal("200.00")
    assert "more than the receipt" in r.reasons[0]


def test_late_cheque_is_discrepancy():
    rep = reconcile([T("Acme Traders", date(2026, 10, 1), "500")],
                    [B(1, date(2026, 10, 15), "ACME TRADERS CHQ 1234", "500")], CFG)
    assert rep.results[0].bucket == Bucket.DISCREPANCY
    assert "days after" in rep.results[0].reasons[0]


def test_same_amount_other_vendor_is_not_matched():
    rep = reconcile([T("PrintPro Stationers", date(2026, 10, 18), "650")],
                    [B(1, date(2026, 10, 18), "FOODIEGO ORDER", "650")], CFG)
    buckets = sorted((r.bucket.value, r.side) for r in rep.results)
    assert buckets == [("Unreconciled", "bank only"), ("Unreconciled", "receipt only")]


def test_one_to_one_assignment_picks_right_amount():
    rep = reconcile([T("QuickCab Rides", date(2026, 10, 20), "412")],
                    [B(1, date(2026, 10, 19), "QUICKCAB RIDES", "389"),
                     B(2, date(2026, 10, 20), "QUICKCAB RIDES", "412")], CFG)
    pair = next(r for r in rep.results if r.transaction)
    assert pair.bucket == Bucket.MATCHED and pair.bank_line.row_id == 2


def test_two_receipts_cannot_share_one_bank_line():
    rep = reconcile([T("Acme", date(2026, 10, 1), "100", source_file="a"),
                     T("Acme", date(2026, 10, 1), "100", source_file="b")],
                    [B(1, date(2026, 10, 1), "ACME", "100")], CFG)
    s = rep.summary()
    assert s["matched"] == 1 and s["unreconciled_receipts"] == 1
    assert any("duplicate" in x for r in rep.results for x in r.reasons)


def test_credits_are_never_matched():
    rep = reconcile([T("Acme", date(2026, 10, 1), "100")],
                    [B(1, date(2026, 10, 1), "ACME", "100", direction="credit")], CFG)
    assert rep.results[0].bucket == Bucket.UNRECONCILED and rep.credits_ignored == 1


def test_deterministic_output():
    txns = [T("Acme", date(2026, 10, 1), "100"), T("Beta", date(2026, 10, 2), "200")]
    lines = [B(1, date(2026, 10, 1), "ACME", "100"), B(2, date(2026, 10, 2), "BETA", "205")]
    a = [r.model_dump() for r in reconcile(txns, lines, CFG).results]
    b = [r.model_dump() for r in reconcile(txns, lines, CFG).results]
    assert a == b


# ------------------------------------------------------------------ parsing (no OCR needed)

def test_parse_text_receipt():
    text = """GREENLEAF GROCERS
45 MG Road
Receipt No: GG-11872
Date: 16/10/2026
Tea 500g 371.81
Sub Total 1,786.81
CGST 2.5% 44.67
SGST 2.5% 44.67
GRAND TOTAL Rs. 1,876.15"""
    r = parse_text(text)
    assert r.ok
    t = r.transaction
    assert (t.vendor_name, t.invoice_date, t.total_amount, t.currency) == \
        ("Greenleaf Grocers", date(2026, 10, 16), Decimal("1876.15"), "INR")
    assert t.invoice_number == "GG-11872"


def test_due_date_is_not_invoice_date():
    r = parse_text("SKYLINE ELECTRICITY BOARD\nDue Date: 22/10/2026\nBill Date: 08/10/2026\nAmount Payable 3,292.25")
    assert r.transaction.invoice_date == date(2026, 10, 8)


@pytest.mark.parametrize("s,expected", [
    ("2026-10-03", date(2026, 10, 3)), ("03/10/2026", date(2026, 10, 3)), ("3 Oct 2026", date(2026, 10, 3)),
    ("October 3, 2026", date(2026, 10, 3)), ("25/12/26", date(2026, 12, 25)),
])
def test_date_formats(s, expected):
    assert parse_date(s, dayfirst=True) == expected


def test_bank_csv_loader(tmp_path):
    p = tmp_path / "b.csv"
    p.write_text('Date,Description,Debit,Credit,Balance\n03/10/2026,SQ *X,"1,240.05",,1\n04/10/2026,SALE,,500.00,2\n')
    lines = load_bank_csv(p, CFG)
    assert [(l.direction, l.amount) for l in lines] == [("debit", Decimal("1240.05")), ("credit", Decimal("500.00"))]
    assert lines[0].posted_date == date(2026, 10, 3)


# ------------------------------------------------------------------ end to end on the test pack

@pytest.mark.skipif(shutil.which("tesseract") is None, reason="Tesseract not installed")
def test_testpack_matches_answer_key():
    from extractor import extract_many

    pack = ROOT / "testpack"
    expected = json.loads((pack / "expected.json").read_text())
    results = extract_many(sorted((pack / "receipts").glob("*")), CFG)
    assert all(r.ok for r in results), [r.warnings for r in results if not r.ok]
    rep = reconcile([r.transaction for r in results], load_bank_csv(pack / "bank_statement.csv", CFG), CFG)
    for r in rep.results:
        if r.transaction:
            exp = expected[r.transaction.source_file]
            assert r.bucket.value == exp["bucket"], r.transaction.source_file
            assert (r.bank_line.row_id if r.bank_line else None) == exp["bank_row"]
