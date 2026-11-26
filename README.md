# SmartLedger

Reconciles receipts, invoices and utility bills (photos or PDFs) against a bank statement CSV and sorts everything into **Matched**, **Discrepancy** and **Unreconciled**. It uses OCR and deterministic rules only: no paid APIs, no fine-tuning, and nothing is stored.

## Setup

```bash
brew install tesseract              # or: sudo apt-get install tesseract-ocr
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python make_testpack.py             # 10 synthetic receipts + 50-row statement + answer key
streamlit run app.py
```

## Every module runs on its own

| Command | What it does |
|---|---|
| `python schema.py` | Validates a sample `Transaction` and rejects a negative amount |
| `python extractor.py [files…]` | OCR/PDF → JSON for each file (defaults to the test pack) |
| `python reconciler.py` | Extracts the test pack and prints each receipt's bucket and reason |
| `python report.py [receipts_dir] [bank.csv] -o out` | Full pipeline → `out/reconciliation_report.{csv,xlsx}` |
| `python -m assistant.bot "what is a discrepancy?"` | Asks the help assistant from the terminal |
| `python ui_components.py` | Writes `out/ui_preview.html` with every UI component |
| `pytest -q` | 26 tests, including an end-to-end check against `testpack/expected.json` |

## Test pack scenarios

| File | Type | Expected | Scenario |
|---|---|---|---|
| r01_brewhaus_coffee | JPG | Matched | `SQ *` processor prefix in the bank text |
| r02_metro_office_supplies | PDF | Matched | 2-day posting lag, `SUPP` abbreviation |
| r03_skyline_electricity | PDF bill | Matched | Due date must not be read as the bill date |
| r04_lotus_restaurant | JPG | Discrepancy | Card charged 10% more (tip) |
| r05_cloudnest_hosting | PDF | Discrepancy | Partial payment |
| r06_urban_fuel | JPG | Matched | `UPI/` prefix, `STN` abbreviation |
| r07_greenleaf_grocers_scan | Scanned PDF | Matched | No text layer, so the page is OCR'd |
| r08_printpro_stationers | JPG | Unreconciled | Paid in cash; a same-amount decoy from another vendor must **not** match |
| r09_techmart_electronics | PDF | Discrepancy | Cheque cleared 13 days later |
| r10_quickcab_rides | JPG | Matched | Two QuickCab debits; only one has the right amount |

## How matching works

1. **Exact pass:** the amount is within ±0.01, the date is within 4 days and the vendor similarity is at least 80 → **Matched**.
2. **Fuzzy pass:** the vendor similarity is at least 60, the amount is within 25% and the date is within 21 days → **Discrepancy**. Each failed check is written into the `reasons` column.
3. Anything left over on either side → **Unreconciled**.

Vendor similarity is `thefuzz.token_sort_ratio`, measured after removing processor prefixes, reference numbers and noise words and expanding bank abbreviations (see `config.yaml`). Within each pass, pairs are ranked by a weighted score and assigned one-to-one, so the same input always gives the same report. During extraction, the subtotal plus tax is also checked against the printed total, which catches OCR digit misreads.

## Help assistant (chatbot)

The assistant appears as a floating **Help** button on every screen and as a full **Assistant** tab.

**How it knows the app:** it never reads your code or your data. [assistant/knowledge_base.md](assistant/knowledge_base.md) is a plain help guide with one `##` section per topic. For each question, the 3 best-matching sections are retrieved with BM25 keyword search and given to the model as its only context. To teach it something new, add or edit a section.

**Providers** (set `assistant.provider` in `config.yaml`, or the `SMARTLEDGER_ASSISTANT_PROVIDER` env var):

| Provider | Cost | Privacy | Setup |
|---|---|---|---|
| `offline` (default) | free | nothing leaves the machine | none: answers with the matching help section |
| `ollama` | free | local model, nothing leaves the machine | `brew install ollama && ollama pull llama3.2:3b` |
| `groq` | free tier, rate-limited | hosted | `export GROQ_API_KEY=…` |
| `gemini` | free tier | hosted; **free-tier prompts may be used by Google to improve products** | `export GEMINI_API_KEY=…` |
| `openrouter` | `:free` models | hosted; depends on the routed provider | `export OPENROUTER_API_KEY=…` |

Model names change often. Update `model:` in `config.yaml` if a provider retires one. If a call fails, the assistant falls back to `offline`.

**Privacy controls built in:**
- Chat history lives only in Streamlit session memory. It is never written to disk and disappears on *Clear chat*, a reload or closing the tab.
- Only the question, the last 6 turns and the help-guide text are sent to a model. Receipts, bank lines and the report are never sent.
- Before any hosted call, card/account numbers, PAN, GSTIN, IFSC, emails, phone numbers and `password: …` strings are redacted.
- The system prompt limits the assistant to SmartLedger topics and tells it not to ask for financial data.
- `gatherUsageStats = false` in `.streamlit/config.toml`, and the UI loads no external fonts or CDNs.
