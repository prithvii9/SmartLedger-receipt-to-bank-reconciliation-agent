"""Match extracted receipts against bank statement lines.

Two passes, both deterministic (same input -> same output, no randomness):

  Pass 1  exact     amount within tolerance, date within the posting window,
                    vendor similarity >= vendor_match_threshold.
  Pass 2  fuzzy     anything still unpaired that is plausibly the same payment
                    (vendor >= vendor_min_threshold, amount within
                    discrepancy_amount_pct, date within discrepancy_date_days).
                    The pair is kept and every failed check becomes a reason.

Within each pass, candidate pairs are ranked by a weighted score (vendor,
amount, date) and assigned greedily so each receipt and each bank line is used
at most once. Leftovers on either side are Unreconciled.

Vendor similarity is thefuzz token_sort_ratio on normalised names: processor
prefixes ("SQ *", "UPI/"), numbers and noise words are removed and bank
abbreviations are expanded via config aliases.

Run on its own (needs the test pack):
    python reconciler.py
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Iterable

import pandas as pd
from thefuzz import fuzz

from schema import BankLine, Bucket, MatchResult, Transaction
from settings import load_config

# ------------------------------------------------------------------ bank CSV


def _find_col(df: pd.DataFrame, name: str | None) -> str | None:
    if not name:
        return None
    for c in df.columns:
        if c.strip().lower() == name.strip().lower():
            return c
    return None


def _num(v) -> Decimal | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    s = re.sub(r"[^\d.\-()]", "", str(v))
    if not s or s in {"-", "."}:
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    try:
        d = Decimal(s)
    except Exception:  # noqa: BLE001
        return None
    return -d if neg else d


def load_bank_csv(source, cfg: dict | None = None) -> list[BankLine]:
    """Read a raw bank export (path, bytes or file-like) into BankLine objects."""
    cfg = cfg or load_config()
    bc = cfg["bank_csv"]
    if isinstance(source, (bytes, bytearray)):
        source = io.BytesIO(source)
    df = pd.read_csv(source, dtype=str, skip_blank_lines=True).dropna(how="all")

    date_c = _find_col(df, bc["date_column"])
    desc_c = _find_col(df, bc["description_column"])
    if not date_c or not desc_c:
        raise ValueError(f"Bank CSV needs '{bc['date_column']}' and '{bc['description_column']}' columns; "
                         f"found {list(df.columns)}")
    amount_c = _find_col(df, bc.get("amount_column"))
    debit_c = _find_col(df, bc.get("debit_column"))
    credit_c = _find_col(df, bc.get("credit_column"))
    if not amount_c and not debit_c:
        raise ValueError("Bank CSV needs a Debit column or a signed Amount column (see config.yaml bank_csv).")

    fmt = bc.get("date_format")
    dayfirst = cfg["defaults"].get("dayfirst", True)
    dates = (pd.to_datetime(df[date_c], format=fmt, errors="coerce") if fmt
             else pd.to_datetime(df[date_c], dayfirst=dayfirst, errors="coerce", format="mixed"))

    lines: list[BankLine] = []
    for i, (idx, r) in enumerate(df.iterrows(), start=1):
        if pd.isna(dates[idx]):
            continue
        if amount_c:
            amt = _num(r[amount_c])
            if amt is None or amt == 0:
                continue
            direction, amt = ("debit", -amt) if amt < 0 else ("credit", amt)
        else:
            deb = _num(r[debit_c])
            cred = _num(r[credit_c]) if credit_c else None
            if deb:
                direction, amt = "debit", abs(deb)
            elif cred:
                direction, amt = "credit", abs(cred)
            else:
                continue
        lines.append(BankLine(row_id=i, posted_date=dates[idx].date(), description=str(r[desc_c]),
                              amount=amt, direction=direction))
    return lines


# ------------------------------------------------------------------ vendor names


def normalize_vendor(name: str, cfg: dict) -> str:
    rc = cfg["reconciliation"]
    s = name.strip()
    upper = s.upper()
    for p in sorted(rc.get("strip_prefixes", []), key=len, reverse=True):
        if upper.startswith(p.upper()):
            s = s[len(p):]
            upper = s.upper()
    s = re.sub(r"[^a-z0-9 ]", " ", s.lower())
    aliases = rc.get("aliases", {})
    noise = set(rc.get("noise_tokens", [])) | {"chq", "cheque", "neft", "imps", "upi", "sq", "tst"}
    tokens = []
    for t in s.split():
        if t.isdigit() or (len(t) > 4 and sum(c.isdigit() for c in t) > len(t) / 2):
            continue  # reference numbers
        t = aliases.get(t, t)
        if t not in noise:
            tokens.append(t)
    return " ".join(tokens)


def vendor_similarity(receipt_vendor: str, bank_desc: str, cfg: dict) -> int:
    a, b = normalize_vendor(receipt_vendor, cfg), normalize_vendor(bank_desc, cfg)
    if not a or not b:
        return 0
    return fuzz.token_sort_ratio(a, b)


# ------------------------------------------------------------------ scoring


@dataclass
class Candidate:
    t_idx: int
    b_idx: int
    vendor: int
    amount_diff: Decimal
    amount_pct: float
    days: int
    score: float


def _score(txn: Transaction, line: BankLine, t_idx: int, b_idx: int, cfg: dict) -> Candidate:
    rc = cfg["reconciliation"]
    w = rc["weights"]
    vendor = vendor_similarity(txn.vendor_name, line.description, cfg)
    diff = line.amount - txn.total_amount
    pct = float(abs(diff) / txn.total_amount * 100)
    days = (line.posted_date - txn.invoice_date).days

    if abs(diff) <= Decimal(str(rc["amount_tolerance_abs"])):
        a_score = 1.0
    else:
        a_score = max(0.0, 1 - pct / rc["discrepancy_amount_pct"]) * 0.8
    window, outer = rc["date_window_days"], rc["discrepancy_date_days"]
    if abs(days) <= window:
        d_score = 1 - 0.05 * abs(days)
    else:
        d_score = max(0.0, 1 - abs(days) / (outer + 1)) * 0.7
    score = w["vendor"] * vendor / 100 + w["amount"] * a_score + w["date"] * d_score
    return Candidate(t_idx, b_idx, vendor, diff, pct, days, round(score, 4))


def _reasons(c: Candidate, txn: Transaction, cfg: dict) -> list[str]:
    rc = cfg["reconciliation"]
    out = []
    if abs(c.amount_diff) > Decimal(str(rc["amount_tolerance_abs"])):
        more = "more" if c.amount_diff > 0 else "less"
        out.append(f"Bank charged {abs(c.amount_diff):,.2f} {more} than the receipt ({c.amount_pct:.1f}%)")
    if abs(c.days) > rc["date_window_days"]:
        when = "after" if c.days > 0 else "before"
        out.append(f"Posted {abs(c.days)} days {when} the invoice date (window is {rc['date_window_days']})")
    if c.vendor < rc["vendor_match_threshold"]:
        out.append(f"Vendor name only {c.vendor}% similar")
    statement_ccy = cfg["defaults"].get("currency", "INR")
    if txn.currency != statement_ccy:
        out.append(f"Receipt is in {txn.currency}, statement is in {statement_ccy}")
    return out


# ------------------------------------------------------------------ engine


@dataclass
class ReconciliationReport:
    results: list[MatchResult]
    credits_ignored: int = 0
    events: list[dict] = field(default_factory=list)  # timeline of what the engine did

    def bucket(self, b: Bucket) -> list[MatchResult]:
        return [r for r in self.results if r.bucket == b]

    def summary(self) -> dict:
        receipts = [r for r in self.results if r.transaction]
        matched = [r for r in receipts if r.bucket == Bucket.MATCHED]
        disc = [r for r in receipts if r.bucket == Bucket.DISCREPANCY]
        unrec_r = [r for r in receipts if r.bucket == Bucket.UNRECONCILED]
        unrec_b = [r for r in self.results if r.bucket == Bucket.UNRECONCILED and not r.transaction]
        tot = lambda rs: sum((r.transaction.total_amount for r in rs), Decimal(0))  # noqa: E731
        return {
            "receipts": len(receipts),
            "matched": len(matched),
            "discrepancy": len(disc),
            "unreconciled_receipts": len(unrec_r),
            "unreconciled_bank_lines": len(unrec_b),
            "credits_ignored": self.credits_ignored,
            "match_rate": round(len(matched) / len(receipts) * 100, 1) if receipts else 0.0,
            "matched_value": tot(matched),
            "discrepancy_value": sum((abs(r.amount_diff or 0) for r in disc), Decimal(0)),
            "unreconciled_value": tot(unrec_r),
            "unmatched_bank_value": sum((r.bank_line.amount for r in unrec_b), Decimal(0)),
            "total_receipt_value": tot(receipts),
        }


def _event(events: list, title: str, detail: str = "", kind: str = "info") -> None:
    events.append({"time": datetime.now().strftime("%H:%M:%S"), "title": title, "detail": detail, "kind": kind})


def reconcile(transactions: Iterable[Transaction], bank_lines: Iterable[BankLine],
              cfg: dict | None = None) -> ReconciliationReport:
    cfg = cfg or load_config()
    rc = cfg["reconciliation"]
    txns = list(transactions)
    all_lines = list(bank_lines)
    debits = [b for b in all_lines if b.direction == "debit"]
    events: list[dict] = []
    _event(events, "Inputs loaded", f"{len(txns)} receipts, {len(debits)} bank debits "
           f"({len(all_lines) - len(debits)} credits set aside)")

    cands = [_score(t, b, ti, bi, cfg) for ti, t in enumerate(txns) for bi, b in enumerate(debits)]
    tol = Decimal(str(rc["amount_tolerance_abs"]))
    used_t: set[int] = set()
    used_b: set[int] = set()
    results: list[MatchResult] = []

    def take(pool: list[Candidate], stage: str) -> int:
        n = 0
        # Stable tie-break on indices keeps the output deterministic.
        for c in sorted(pool, key=lambda c: (-c.score, c.t_idx, c.b_idx)):
            if c.t_idx in used_t or c.b_idx in used_b:
                continue
            used_t.add(c.t_idx)
            used_b.add(c.b_idx)
            txn = txns[c.t_idx]
            reasons = _reasons(c, txn, cfg)
            results.append(MatchResult(
                bucket=Bucket.DISCREPANCY if reasons else Bucket.MATCHED,
                transaction=txn, bank_line=debits[c.b_idx], score=min(1.0, c.score),
                vendor_score=c.vendor, amount_diff=c.amount_diff, days_diff=c.days,
                reasons=reasons, match_stage=stage,
            ))
            n += 1
        return n

    exact = [c for c in cands if abs(c.amount_diff) <= tol and abs(c.days) <= rc["date_window_days"]
             and c.vendor >= rc["vendor_match_threshold"]]
    n1 = take(exact, "exact")
    _event(events, "Pass 1 - exact match", f"{n1} receipts matched on amount, date window and vendor", "success")

    fuzzy = [c for c in cands if c.vendor >= rc["vendor_min_threshold"]
             and c.amount_pct <= rc["discrepancy_amount_pct"] and abs(c.days) <= rc["discrepancy_date_days"]]
    n2 = take(fuzzy, "fuzzy")
    _event(events, "Pass 2 - fuzzy match", f"{n2} more receipts paired with tolerances", "warning" if n2 else "info")

    for ti, t in enumerate(txns):
        if ti not in used_t:
            near = [c for c in cands if c.t_idx == ti and abs(c.amount_diff) <= tol and c.b_idx not in used_b]
            why = ["No bank line within tolerances"]
            if near:
                b = debits[near[0].b_idx]
                why.append(f"Same amount on '{b.description}' but vendor only {near[0].vendor}% similar")
            results.append(MatchResult(bucket=Bucket.UNRECONCILED, transaction=t, reasons=why))
    for bi, b in enumerate(debits):
        if bi not in used_b:
            results.append(MatchResult(bucket=Bucket.UNRECONCILED, bank_line=b,
                                       reasons=["No receipt found for this bank debit"]))

    # Duplicate receipts are a classic SME bookkeeping error.
    seen: dict[tuple, str] = {}
    for r in results:
        if r.transaction:
            k = (r.transaction.vendor_name.lower(), r.transaction.invoice_date, r.transaction.total_amount)
            if k in seen:
                r.reasons.append(f"Possible duplicate of {seen[k]}")
            else:
                seen[k] = r.transaction.source_file or r.transaction.vendor_name

    report = ReconciliationReport(results, credits_ignored=len(all_lines) - len(debits), events=events)
    s = report.summary()
    _event(events, "Report ready", f"{s['matched']} matched, {s['discrepancy']} discrepancies, "
           f"{s['unreconciled_receipts']} receipts and {s['unreconciled_bank_lines']} bank lines unreconciled",
           "success")
    return report


if __name__ == "__main__":
    from extractor import extract_many

    here = Path(__file__).parent / "testpack"
    res = extract_many(sorted((here / "receipts").glob("*")))
    txns = [r.transaction for r in res if r.ok]
    rep = reconcile(txns, load_bank_csv(here / "bank_statement.csv"))
    for r in rep.results:
        if r.transaction:
            b = r.bank_line
            print(f"{r.bucket.value:12s} {r.transaction.source_file:34s} -> "
                  f"{(f'row {b.row_id}: {b.description}' if b else '-'):40s} {'; '.join(r.reasons)}")
    print(rep.summary())
