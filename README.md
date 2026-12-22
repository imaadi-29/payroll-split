# Payroll Split (prototype)

Upload a payroll register or journal (PDF, Excel, CSV, or a scan/photo) and one or more bank withdrawals. The app works out what each withdrawal pays for (net pay, taxes, 401(k)), splits it into accounting lines, and proves that the lines add up to the bank amount to the cent. When something does not add up it says so in plain words instead of guessing.

## Run it

Needs Python 3.10 or newer.

```bash
pip install -r requirements.txt
streamlit run app.py          # opens http://localhost:8501
```

Try it without any files: in Step 1 pick a sample document from the drop-down (start with `real/00_assignment_brief.pdf`, the assignment itself), and in Step 2 press **Load the 3 sample withdrawals**.

Scanned documents also need the Tesseract program (`apt install tesseract-ocr` / `brew install tesseract`). Everything else works without it.

## What you can do in the app

1. **Upload** a payroll document, or pick a sample.
2. **Enter bank withdrawals**: type or paste rows, or upload a bank CSV (Date, Description, Amount).
3. **See what was read**: every figure with where it came from and how sure the tool is. Click any amount to correct it; everything recalculates.
4. **Check the arithmetic**: gross - deductions = net (overall and per employee), column totals match rows, stated subtotals match their lines.
5. **Review each split**: status badge (Verified / Needs your review / Could not split), the lines with a plain-English reason each, and a total that must equal the bank amount. If an amount fits two kinds of payment you choose which. Rename accounts to match your chart of accounts.
6. **Export** CSV, JSON, or a QuickBooks Online journal-import CSV.

## How it works (short)

```
file -> readers.py   rows of cells (CSV/XLSX columns, PDF word positions, OCR for scans)
     -> extract.py   find column tables and label/amount lists, map labels to payroll concepts (lexicon.py)
     -> checks.py    exact Decimal cross-checks; choose the reading that reconciles; flag the rest
     -> bank.py      which group of figures equals the withdrawal to the cent? (description only breaks ties)
     -> split.py     build signed lines, prove they sum to the bank amount
     -> export.py    CSV / JSON / QuickBooks journal
```

No layout, provider name or amount is hard-coded in the engine (`payrollsplit/`); the only sample figures anywhere are the three demo withdrawals behind the "Load the 3 sample withdrawals" button in `app.py`. No AI model is called (see WRITEUP.md for why). Money is `Decimal` everywhere, never floating point.

## Tests

```bash
python -m pytest -q                       # 52 tests
python tools/evaluate.py samples/dev      # per-document accuracy
python tools/evaluate.py samples/blind
python tools/adversarial.py               # broken inputs must be flagged
python tools/make_report.py               # rebuilds TEST_REPORT.md from real runs
```

## Folder map

| Path | What |
|---|---|
| `app.py` | the interface |
| `payrollsplit/` | the engine |
| `samples/dev`, `samples/blind`, `samples/scans`, `samples/adversarial`, `samples/real` | test documents, each with a `.truth.json` answer key |
| `outputs/` | the three required splits (`SPLITS.md`, CSV, JSON, QuickBooks file) |
| `TEST_REPORT.md` | which provider each test file imitates and how accurately it was handled |
| `WRITEUP.md` | understanding, approach, accuracy, decisions, blockers, next steps |

## Important limits

* Test documents are recreated, not real exports (see TEST_REPORT.md).
* OCR of scans is unreliable; scan results are always marked "needs review".
* US payroll only.
