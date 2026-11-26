# SmartLedger help knowledge base
<!--
This file is the ONLY thing the assistant knows about SmartLedger.
Rules for editing it:
  * Describe what the user sees and does. Never paste code, file paths on the
    server, API keys, customer names, real amounts or internal URLs here.
  * One topic per "## " heading. Keep sections short; the assistant retrieves
    the 3 best-matching sections per question.
-->

## What SmartLedger does
SmartLedger reconciles your receipts, invoices and utility bills against your bank statement. You upload the documents and a bank statement CSV; SmartLedger reads each document, finds its matching bank line and sorts everything into three buckets: Matched, Discrepancy and Unreconciled. It runs fully on your own machine with OCR and rules, no paid AI services.

## Getting started workflow steps
The workflow has five steps shown in the progress bar at the top of the Reconcile tab:
1. Upload: add receipts (JPG, PNG or PDF) and one bank statement CSV in the left sidebar, or click "Sample pack" to try it with demo data.
2. Extract: click "Extract receipts". A progress ring shows how many files are done.
3. Review: check the extracted table. Fix any vendor, date or amount the OCR got wrong directly in the table. Rows with warnings are listed above the table.
4. Reconcile: click "Run reconciliation".
5. Export: download the report as CSV or Excel.

## Supported file types upload
Receipts: JPG, JPEG, PNG, TIFF, WEBP images and PDF files. PDFs with a text layer are read directly; scanned PDFs are OCR'd automatically. Photos work best when flat, well lit and not cropped. The bank statement must be a CSV export from your bank.

## Bank statement CSV format columns
By default SmartLedger expects the columns Date, Description, Debit, Credit (Balance is optional). Amounts can contain commas, like 1,240.05. If your bank uses one signed Amount column instead, or different column names, your administrator can change the bank_csv section of config.yaml. Dates are read day-first (03/10/2026 is 3 October) unless configured otherwise. Only debits (money out) are matched to receipts; credits are set aside.

## Matched bucket meaning
A receipt is Matched when a bank debit has the same amount (within 0.01), was posted within the date window (4 days by default, to allow for card and UPI posting delays) and the vendor name is at least 80% similar after cleaning. Cleaning removes prefixes such as "SQ *", "POS", "UPI/", reference numbers and words like Pvt Ltd, and expands abbreviations like ELEC to electricity.

## Discrepancy bucket meaning
A Discrepancy is a receipt paired with a bank line that is very likely the same payment but fails one check. The Reasons column explains which: the bank charged more or less (for example a tip, a late fee or a partial payment), the payment posted outside the date window (for example a cheque that cleared late), or the vendor name is only partly similar. Review each one; it usually needs a note or an adjusting entry in your books.

## Unreconciled bucket meaning
Unreconciled has two kinds of rows. "Receipt only" means no bank line could explain the receipt: it may have been paid in cash, from another account, or not paid yet. "Bank only" means a bank debit has no receipt: you may be missing a document. If a bank line has the same amount but a very different vendor, SmartLedger deliberately does not match it and says so in the Reasons column.

## Fixing OCR mistakes review step
If a value is wrong, edit it in the Review table before running reconciliation. Watch rows with a low confidence score or a warning such as "Totals don't add up", which means subtotal plus tax does not equal the total and a digit was probably misread. You can also delete a row or add a missing receipt manually as a new row.

## Settings thresholds tuning
The sidebar Settings panel lets you change, for the current session only: the date window in days, the vendor similarity threshold, the maximum percentage difference still treated as a Discrepancy, and the default currency. Lower the vendor threshold if your bank shortens names heavily; widen the date window if your bank posts slowly.

## Dashboard summary cards
After reconciliation the dashboard shows the match rate in the donut chart, how many receipts are Matched, in Discrepancy and Unreconciled, the value at stake in discrepancies, and bank debits that have no receipt. The Run log timeline lists what the engine did in order.

## Exporting the report
Use "Download Excel" for a workbook with Summary, Matched, Discrepancy, Unreconciled and Run log sheets, or "Download CSV" for one flat table. Every row includes the reasons and scores so an accountant can audit the decision.

## Privacy and data handling
Receipts and bank statements are processed in memory on the machine running SmartLedger and are not uploaded to any external service. Nothing is saved between sessions unless you download the report. The help assistant never sees your receipts, bank lines or report; it only sees your question and this help guide. Chat history is kept only while the page is open and is erased when you click Clear chat, reload or close the tab.

## Assistant limits
The assistant can explain how to use SmartLedger and what the buckets and settings mean. It cannot see your data, change your books, give tax or legal advice, or answer questions unrelated to SmartLedger.

## Troubleshooting common errors
"Could not read file": the file is corrupt, password protected or not a supported type. "Tesseract not found": the OCR engine is not installed on the server; ask your administrator. "Bank CSV needs a Date column": your CSV headers differ from the expected ones, see the bank statement format section. If everything lands in Unreconciled, check that the bank CSV covers the same dates as the receipts and that dates are read in the right day/month order.

## Duplicate receipts
If two receipts have the same vendor, date and amount, SmartLedger flags the second as a possible duplicate in the Reasons column. Only one of them can match a given bank line.
