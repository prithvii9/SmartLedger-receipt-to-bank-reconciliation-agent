"""Turn a ReconciliationReport into tables and CSV / Excel files.

Run on its own for the full pipeline (extract -> reconcile -> export):
    python report.py                                   # uses the test pack
    python report.py path/to/receipts bank.csv -o out
"""
from __future__ import annotations

import argparse
import io
from pathlib import Path

import pandas as pd

from reconciler import ReconciliationReport
from schema import Bucket

COLUMNS = [
    "bucket", "side", "receipt_file", "vendor_name", "invoice_date", "receipt_amount", "currency",
    "invoice_number", "bank_row", "bank_date", "bank_description", "bank_amount", "amount_diff",
    "days_diff", "vendor_similarity", "match_score", "match_stage", "reasons",
]


def to_dataframe(report: ReconciliationReport) -> pd.DataFrame:
    rows = []
    for r in report.results:
        t, b = r.transaction, r.bank_line
        rows.append({
            "bucket": r.bucket.value,
            "side": r.side,
            "receipt_file": t.source_file if t else None,
            "vendor_name": t.vendor_name if t else None,
            "invoice_date": t.invoice_date if t else None,
            "receipt_amount": float(t.total_amount) if t else None,
            "currency": t.currency if t else None,
            "invoice_number": t.invoice_number if t else None,
            "bank_row": b.row_id if b else None,
            "bank_date": b.posted_date if b else None,
            "bank_description": b.description if b else None,
            "bank_amount": float(b.amount) if b else None,
            "amount_diff": float(r.amount_diff) if r.amount_diff is not None else None,
            "days_diff": r.days_diff,
            "vendor_similarity": r.vendor_score if (t and b) else None,
            "match_score": round(r.score, 3) if (t and b) else None,
            "match_stage": r.match_stage or None,
            "reasons": "; ".join(r.reasons),
        })
    df = pd.DataFrame(rows, columns=COLUMNS)
    order = {Bucket.MATCHED.value: 0, Bucket.DISCREPANCY.value: 1, Bucket.UNRECONCILED.value: 2}
    side_order = {"pair": 0, "receipt only": 1, "bank only": 2}
    return (df.assign(_b=df["bucket"].map(order), _s=df["side"].map(side_order))
              .sort_values(["_b", "_s", "invoice_date", "bank_date"], na_position="last")
              .drop(columns=["_b", "_s"]).reset_index(drop=True))


def summary_frame(report: ReconciliationReport) -> pd.DataFrame:
    labels = {
        "receipts": "Receipts processed", "matched": "Matched", "discrepancy": "Discrepancies",
        "unreconciled_receipts": "Receipts with no bank line", "unreconciled_bank_lines": "Bank debits with no receipt",
        "credits_ignored": "Bank credits (not matched)", "match_rate": "Match rate (%)",
        "matched_value": "Matched value", "discrepancy_value": "Value at stake in discrepancies",
        "unreconciled_value": "Unreconciled receipt value", "unmatched_bank_value": "Unexplained bank debits",
        "total_receipt_value": "Total receipt value",
    }
    s = report.summary()
    return pd.DataFrame([{"metric": labels[k], "value": float(v) if not isinstance(v, int) else v}
                         for k, v in s.items()], dtype=object)


def to_csv_bytes(report: ReconciliationReport) -> bytes:
    return to_dataframe(report).to_csv(index=False).encode("utf-8")


def to_excel_bytes(report: ReconciliationReport) -> bytes:
    df = to_dataframe(report)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        summary_frame(report).to_excel(xw, sheet_name="Summary", index=False)
        for b in Bucket:
            df[df["bucket"] == b.value].to_excel(xw, sheet_name=b.value, index=False)
        ev = pd.DataFrame(report.events)
        if not ev.empty:
            ev.to_excel(xw, sheet_name="Run log", index=False)
        for ws in xw.book.worksheets:  # readable column widths
            for col in ws.columns:
                width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
                ws.column_dimensions[col[0].column_letter].width = min(60, width + 2)
            ws.freeze_panes = "A2"
    return buf.getvalue()


def export(report: ReconciliationReport, out_dir: str | Path) -> tuple[Path, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    csv_p, xlsx_p = out / "reconciliation_report.csv", out / "reconciliation_report.xlsx"
    csv_p.write_bytes(to_csv_bytes(report))
    xlsx_p.write_bytes(to_excel_bytes(report))
    return csv_p, xlsx_p


def main(argv: list[str] | None = None) -> None:
    from extractor import extract_many
    from reconciler import load_bank_csv, reconcile
    from settings import load_config

    here = Path(__file__).parent
    ap = argparse.ArgumentParser(description="SmartLedger: receipts -> bank reconciliation report")
    ap.add_argument("receipts", nargs="?", default=str(here / "testpack" / "receipts"))
    ap.add_argument("bank_csv", nargs="?", default=str(here / "testpack" / "bank_statement.csv"))
    ap.add_argument("-o", "--out", default=None)
    args = ap.parse_args(argv)
    cfg = load_config()

    files = sorted(p for p in Path(args.receipts).glob("*") if p.is_file() and not p.name.startswith("."))
    results = extract_many(files, cfg)
    for r in results:
        flag = "ok " if r.ok else "ERR"
        print(f"[{flag}] {r.source_file}: {'; '.join(r.warnings) or 'clean'}")
    rep = reconcile([r.transaction for r in results if r.ok], load_bank_csv(args.bank_csv, cfg), cfg)
    csv_p, xlsx_p = export(rep, args.out or here / cfg["report"]["output_dir"])
    print(summary_frame(rep).to_string(index=False))
    print(f"\nWrote {csv_p}\nWrote {xlsx_p}")


if __name__ == "__main__":
    main()
