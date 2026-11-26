"""SmartLedger Streamlit UI.

    streamlit run app.py
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pandas as pd
import streamlit as st
from pydantic import ValidationError

import ui_components as ui
from assistant import bot
from extractor import extract, transaction_from_row
from reconciler import load_bank_csv, reconcile
from report import to_csv_bytes, to_dataframe, to_excel_bytes
from schema import ISO_CURRENCIES
from settings import load_config

ROOT = Path(__file__).resolve().parent
PACK = ROOT / "testpack"
STEPS = [("Upload", "receipts + bank CSV"), ("Extract", "OCR & PDF text"), ("Review", "fix any misreads"),
         ("Reconcile", "match & classify"), ("Export", "CSV / Excel")]

st.set_page_config(page_title="SmartLedger", page_icon="📒", layout="wide", initial_sidebar_state="expanded")
st.html(ui.CSS)

# ------------------------------------------------------------------ session state
# Everything lives in st.session_state only: it disappears when the tab closes.
ss = st.session_state
ss.setdefault("files", {})          # name -> bytes
ss.setdefault("bank", None)         # (name, bytes)
ss.setdefault("extracted", None)    # list[ExtractionResult]
ss.setdefault("review_df", None)
ss.setdefault("report", None)
ss.setdefault("exported", False)
ss.setdefault("chat", [{"role": "assistant", "content": bot.GREETING, "time": ui.now()}])
ss.setdefault("upload_gen", 0)


def reset_downstream(from_stage: str) -> None:
    order = ["extracted", "report"]
    for k in order[order.index(from_stage):]:
        ss[k] = None
    if from_stage == "extracted":
        ss.review_df = None
    ss.exported = False


def current_step() -> int:
    if not ss.files or not ss.bank:
        return 0
    if ss.extracted is None:
        return 1
    if ss.report is None:
        return 2
    return 4 if ss.exported else 3


# ------------------------------------------------------------------ sidebar: inputs + settings
base_cfg = load_config()
with st.sidebar:
    st.markdown("### Inputs")
    up = st.file_uploader("Receipts, invoices, bills", type=["jpg", "jpeg", "png", "tif", "tiff", "webp", "pdf"],
                          accept_multiple_files=True, key=f"receipts_{ss.upload_gen}",
                          help="Photos or PDFs. Scanned PDFs are OCR'd automatically.")
    bank_up = st.file_uploader("Bank statement (CSV)", type=["csv"], key=f"bank_{ss.upload_gen}")
    if up:
        new = {f.name: f.getvalue() for f in up}
        if new != ss.files:
            ss.files = new
            reset_downstream("extracted")
    if bank_up and (ss.bank is None or ss.bank[0] != bank_up.name):
        ss.bank = (bank_up.name, bank_up.getvalue())
        reset_downstream("report")

    c1, c2 = st.columns(2)
    if c1.button("Sample pack", width="stretch", help="10 synthetic receipts + 50 bank rows"):
        if not (PACK / "bank_statement.csv").exists():
            import make_testpack
            make_testpack.main()
        ss.files = {p.name: p.read_bytes() for p in sorted((PACK / "receipts").glob("*")) if p.is_file()}
        ss.bank = ("bank_statement.csv", (PACK / "bank_statement.csv").read_bytes())
        reset_downstream("extracted")
        st.rerun()
    if c2.button("Reset", width="stretch", help="Clear files, results and chat"):
        for k in list(ss.keys()):
            del ss[k]
        st.rerun()

    st.caption(f"{len(ss.files)} document(s) · bank: {ss.bank[0] if ss.bank else '—'}")

    st.markdown("### Matching settings")
    rc = base_cfg["reconciliation"]
    window = st.slider("Posting window (days)", 0, 10, rc["date_window_days"],
                       help="A bank line this many days from the invoice date can still be a clean match.")
    vthr = st.slider("Vendor similarity to match (%)", 50, 100, rc["vendor_match_threshold"])
    dpct = st.slider("Max amount difference for a Discrepancy (%)", 5, 50, rc["discrepancy_amount_pct"])
    ddays = st.slider("Max days late for a Discrepancy", 5, 60, rc["discrepancy_date_days"])
    ccy = st.selectbox("Statement currency", sorted(ISO_CURRENCIES),
                       index=sorted(ISO_CURRENCIES).index(base_cfg["defaults"]["currency"]))
    st.caption("Settings apply to this session only.")

cfg = load_config()
cfg["reconciliation"].update(date_window_days=window, vendor_match_threshold=vthr,
                             discrepancy_amount_pct=dpct, discrepancy_date_days=ddays,
                             vendor_min_threshold=min(rc["vendor_min_threshold"], vthr))
cfg["defaults"]["currency"] = ccy
SCREEN_NAMES = ["Upload", "Extract", "Review", "Reconcile results", "Export"]


# ------------------------------------------------------------------ chat helpers

def provider_label() -> str:
    p = cfg["assistant"]["provider"]
    return {"offline": "Offline help guide", "ollama": "Local model (Ollama)"}.get(p, f"{p.title()} free tier")


def ask(question: str) -> None:
    question = question.strip()
    if not question:
        return
    history = [m for m in ss.chat if m["role"] in ("user", "assistant")][1:]  # skip greeting
    ss.chat.append({"role": "user", "content": question, "time": ui.now()})
    with st.spinner("Thinking…"):
        a = bot.answer(question, history, cfg, screen=f"step '{SCREEN_NAMES[current_step()]}'")
    text = a.text + (f"\n\n_{a.note}_" if a.note else "")
    ss.chat.append({"role": "assistant", "content": text, "time": ui.now(),
                    "source": ", ".join(a.sources[:1])})


def chat_panel(prefix: str, height: int) -> None:
    st.html(ui.chat_header(provider_label()))
    st.html(ui.chat(ss.chat, height))
    with st.container(key=f"{prefix}chips"):
        cols = st.columns(3)
        for i, q in enumerate(bot.SUGGESTED_QUESTIONS[: 3 if prefix else 6]):
            if cols[i % 3].button(q, key=f"{prefix}sugg_{i}", width="stretch"):
                ask(q)
                st.rerun()
    with st.form(f"{prefix}chat_form", clear_on_submit=True, border=False):
        c1, c2 = st.columns([5, 1])
        q = c1.text_input("Ask a question", placeholder="e.g. Why is my receipt unreconciled?",
                          label_visibility="collapsed", max_chars=cfg["assistant"]["max_input_chars"])
        sent = c2.form_submit_button("Send", type="primary", width="stretch")
    if sent and q:
        ask(q)
        st.rerun()
    if st.button("Clear chat", key=f"{prefix}clear", help="Erase this conversation now"):
        ss.chat = [{"role": "assistant", "content": bot.GREETING, "time": ui.now()}]
        st.rerun()


# ------------------------------------------------------------------ header + tabs
st.html(ui.site_header())
tab_rec, tab_chat, tab_how = st.tabs(["📒  Reconcile", "💬  Assistant", "ⓘ  How matching works"])

with tab_rec:
    step = current_step()
    st.html(ui.steps(STEPS, step))

    # ---- step 1: upload
    if step == 0:
        missing = [n for n, ok in (("receipts", ss.files), ("a bank statement CSV", ss.bank)) if not ok]
        st.html(ui.alert("info", "Start by adding your documents",
                         f" Use the sidebar to upload {' and '.join(missing)}, or click Sample pack to try "
                         "SmartLedger with 10 synthetic receipts and a 50-row statement."))
        st.html(ui.callout("<b>What happens next:</b> SmartLedger reads each document with OCR, lets you correct "
                           "anything it misread, then matches every receipt to a bank debit and sorts the results "
                           "into <b>Matched</b>, <b>Discrepancy</b> and <b>Unreconciled</b>. Files stay in memory "
                           "and are discarded when you close this tab."))

    # ---- step 2: extract
    if ss.files and ss.bank:
        if ss.extracted is None:
            st.html(ui.section("Documents ready", len(ss.files)))
            st.caption(", ".join(ss.files.keys()))
            if st.button("Extract receipts", type="primary"):
                ring = st.empty()
                results = []
                names = list(ss.files)
                for i, name in enumerate(names):
                    ring.html(ui.progress_ring(i, len(names), "Reading documents", f"now: {name}"))
                    results.append(extract(name, ss.files[name], cfg))
                ring.html(ui.progress_ring(len(names), len(names), "Extraction complete", "ready for review"))
                ss.extracted = results
                ss.review_df = pd.DataFrame([{
                    "source_file": r.source_file,
                    "vendor_name": r.fields.get("vendor_name") or "",
                    "invoice_date": r.fields.get("invoice_date"),
                    "total_amount": float(r.fields["total_amount"]) if r.fields.get("total_amount") else None,
                    "currency": r.fields.get("currency") or cfg["defaults"]["currency"],
                    "invoice_number": r.fields.get("invoice_number") or "",
                    "confidence": r.fields.get("confidence", 0.0) if r.ok else 0.0,
                    "method": r.method,
                } for r in results])
                st.rerun()

    # ---- step 3: review
    if ss.extracted is not None:
        flagged = [r for r in ss.extracted if r.warnings]
        st.html(ui.section("Review extracted data", len(ss.extracted)))
        if flagged:
            st.html("".join(ui.alert("warning" if r.ok else "error", r.source_file, " — " + "; ".join(r.warnings))
                            for r in flagged))
        else:
            st.html(ui.alert("success", "All documents read cleanly",
                             " Every vendor, date and total was found next to its label. Spot-check and continue."))
        edited = st.data_editor(
            ss.review_df, num_rows="dynamic", width="stretch", hide_index=True, key="review_editor",
            column_config={
                "source_file": st.column_config.TextColumn("File", disabled=True),
                "vendor_name": st.column_config.TextColumn("Vendor", required=True),
                "invoice_date": st.column_config.DateColumn("Invoice date", format="DD MMM YYYY", required=True),
                "total_amount": st.column_config.NumberColumn("Total", min_value=0.01, format="%.2f", required=True),
                "currency": st.column_config.SelectboxColumn("Ccy", options=sorted(ISO_CURRENCIES), width="small"),
                "invoice_number": st.column_config.TextColumn("Invoice #"),
                "confidence": st.column_config.ProgressColumn("Confidence", min_value=0, max_value=1, format="%.2f"),
                "method": st.column_config.TextColumn("Read via", disabled=True, width="small"),
            },
        )

        if st.button("Run reconciliation", type="primary"):
            txns, errors = [], []
            for i, row in edited.iterrows():
                if all(pd.isna(row.get(c)) or row.get(c) == "" for c in ("vendor_name", "total_amount")):
                    continue
                try:
                    d = row.to_dict()
                    d["source_file"] = d.get("source_file") or f"manual row {i + 1}"
                    if isinstance(d.get("invoice_date"), pd.Timestamp):
                        d["invoice_date"] = d["invoice_date"].date()
                    txns.append(transaction_from_row(d, cfg))
                except (ValidationError, ValueError, TypeError, KeyError) as exc:
                    errors.append(f"{row.get('source_file') or f'row {i + 1}'}: {exc}".split("\n")[0])
            if errors:
                st.html("".join(ui.alert("error", "Fix these rows first", " " + m) for m in errors))
            else:
                try:
                    bank_lines = load_bank_csv(ss.bank[1], cfg)
                except ValueError as exc:
                    st.html(ui.alert("error", "Could not read the bank statement", f" {exc}"))
                else:
                    ss.review_df = edited
                    ss.report = reconcile(txns, bank_lines, cfg)
                    st.rerun()

    # ---- step 4 + 5: results and export
    if ss.report is not None:
        rep = ss.report
        s = rep.summary()
        st.html(ui.section("Reconciliation results"))
        st.html(ui.bento(s, ccy))

        df = to_dataframe(rep)
        money_cols = {c: st.column_config.NumberColumn(format="%.2f") for c in ("receipt_amount", "bank_amount", "amount_diff")}
        labels = {"receipt_file": "File", "vendor_name": "Vendor", "receipt_amount": "Receipt amt", "bank_row": "Bank row",
                  "bank_description": "Bank description", "bank_amount": "Bank amt", "days_diff": "Days",
                  "vendor_similarity": "Vendor %", "amount_diff": "Difference", "reasons": "Reasons"}
        money_cols = {c: st.column_config.NumberColumn(labels[c], format="%.2f")
                      for c in ("receipt_amount", "bank_amount", "amount_diff")}
        base_cols = dict({k: v for k, v in labels.items() if k not in money_cols}, **money_cols,
                         invoice_date=st.column_config.DateColumn("Invoice date", format="DD MMM YYYY"),
                         bank_date=st.column_config.DateColumn("Bank date", format="DD MMM YYYY"),
                         match_score=st.column_config.ProgressColumn("Score", min_value=0, max_value=1, format="%.2f"))

        left, right = st.columns([3, 1.15], gap="large")
        with left:
            t_m, t_d, t_u = st.tabs([f"Matched ({s['matched']})", f"Discrepancy ({s['discrepancy']})",
                                     f"Unreconciled ({s['unreconciled_receipts'] + s['unreconciled_bank_lines']})"])
            pair_cols = ["receipt_file", "vendor_name", "invoice_date", "receipt_amount", "bank_row", "bank_date",
                         "bank_description", "bank_amount", "days_diff", "vendor_similarity", "match_score"]
            with t_m:
                st.dataframe(df[df.bucket == "Matched"][pair_cols], hide_index=True, width="stretch",
                             column_config=base_cols)
            with t_d:
                dd = df[df.bucket == "Discrepancy"]
                if dd.empty:
                    st.html(ui.alert("success", "No discrepancies", " Every paired receipt matched exactly."))
                for _, r in dd.iterrows():
                    st.html(ui.alert("warning", f"{r.vendor_name} · {ui.money(r.receipt_amount, ccy)} vs "
                                     f"{ui.money(r.bank_amount, ccy)} (bank row {int(r.bank_row)})", " — " + r.reasons))
                if not dd.empty:
                    st.dataframe(dd[pair_cols + ["amount_diff", "reasons"]], hide_index=True,
                                 width="stretch", column_config=base_cols)
            with t_u:
                ur = df[(df.bucket == "Unreconciled") & (df.side == "receipt only")]
                ub = df[(df.bucket == "Unreconciled") & (df.side == "bank only")]
                st.markdown(f"**Receipts with no bank line ({len(ur)})**")
                for _, r in ur.iterrows():
                    st.html(ui.alert("error", f"{r.receipt_file} · {r.vendor_name} · {ui.money(r.receipt_amount, ccy)}",
                                     " — " + r.reasons))
                st.markdown(f"**Bank debits with no receipt ({len(ub)})**")
                st.dataframe(ub[["bank_row", "bank_date", "bank_description", "bank_amount"]], hide_index=True,
                             width="stretch", column_config=base_cols, height=280)
        with right:
            st.html(ui.section("Run log"))
            st.html(ui.timeline(rep.events))
            st.html(ui.section("Export"))
            stamp = date.today().isoformat()
            if st.download_button("Download Excel", to_excel_bytes(rep), f"smartledger_{stamp}.xlsx",
                                  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                  type="primary", width="stretch"):
                ss.exported = True
            if st.download_button("Download CSV", to_csv_bytes(rep), f"smartledger_{stamp}.csv", "text/csv",
                                  width="stretch"):
                ss.exported = True

with tab_chat:
    c_main, c_side = st.columns([2.2, 1], gap="large")
    with c_main:
        chat_panel("", height=440)
    with c_side:
        st.html(ui.callout(
            "<b>Private by design</b><br>The assistant only sees your question and SmartLedger's help guide. "
            "It never sees your receipts, bank lines or report.<br><br>This conversation is held in memory only "
            "and is erased on <i>Clear chat</i>, reload or closing the tab."))
        st.html(ui.alert("info", "Answers come from", f" {provider_label()}. "
                         "Your administrator can switch to a local or free hosted model in config.yaml."))

with tab_how:
    rc2 = cfg["reconciliation"]
    st.html(ui.section("How SmartLedger decides"))
    st.html(ui.timeline([
        {"time": "Step 1", "title": "Read", "kind": "info",
         "detail": "PDF text layer via pdfplumber; images and scanned pages via Tesseract OCR."},
        {"time": "Step 2", "title": "Extract", "kind": "info",
         "detail": "Vendor from the header, date next to a 'Date' label (due dates ignored), total from the "
                   "Grand Total / Amount Due line, checked against subtotal + tax."},
        {"time": "Step 3", "title": "Exact pass", "kind": "success",
         "detail": f"Same amount (±{rc2['amount_tolerance_abs']}), posted within {rc2['date_window_days']} days, "
                   f"vendor ≥ {rc2['vendor_match_threshold']}% similar → Matched."},
        {"time": "Step 4", "title": "Fuzzy pass", "kind": "warning",
         "detail": f"Vendor ≥ {rc2['vendor_min_threshold']}%, amount within {rc2['discrepancy_amount_pct']}%, "
                   f"date within {rc2['discrepancy_date_days']} days → Discrepancy, with the reason."},
        {"time": "Step 5", "title": "Leftovers", "kind": "error",
         "detail": "Receipts with no plausible bank line, and bank debits with no receipt → Unreconciled."},
    ]))
    st.html(ui.callout("Each receipt and each bank line is used at most once. Candidates are ranked by "
                       f"{int(rc2['weights']['vendor']*100)}% vendor, {int(rc2['weights']['amount']*100)}% amount and "
                       f"{int(rc2['weights']['date']*100)}% date, so the same inputs always give the same report."))

# ------------------------------------------------------------------ floating chat launcher (every screen)
with st.container(key="chat_fab"):
    with st.popover("💬  Help", help="Ask the SmartLedger assistant"):
        chat_panel("fab_", height=300)
