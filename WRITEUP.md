# Write-up: Payroll Split prototype

## 1. Understanding

On payday a company owes its employees their **gross pay**: $9,700.00 in the sample. It does not hand over all of it. It holds back income tax, Social Security, Medicare and 401(k) contributions ($2,325.05) and pays the rest, the **net pay** ($7,374.95), to the employees. The held-back money still belongs to someone else: the tax agencies and the 401(k) provider. Until it is paid, it is a debt of the company, so accountants record it as a **payable**.

The company also owes **its own** payroll taxes on top of wages (employer Social Security and Medicare, FUTA, SUTA: $1,062.15). That is an extra cost to the company, not a deduction from anyone's pay.

The payroll provider usually takes the money from the bank in separate withdrawals, and the bank shows only one number for each. The accountant has to say what is inside each number:

| Withdrawal | What it pays for | Lines |
|---|---|---|
| Net pay, $7,374.95 | Employees' take-home | Wages expense **+9,700.00**, minus each held-back amount (payables, **negative**). 9,700.00 − 2,325.05 = 7,374.95 |
| Tax, $3,062.20 | Held-back taxes (2,000.05) **plus** employer's own taxes (1,062.15) | Each tax payable **positive** (clears the debt recorded at net pay) and each employer tax as an **expense** (positive) |
| 401(k), $325.00 | Employees' retirement money sent on | 401(k) payable **positive** (clears the debt) |

The signs follow one idea: positive means a cost or a debt being paid off, negative means a debt being created. The golden rule (lines sum to the bank amount) is a strong check because a misread number almost always breaks it.

**An assumption I had to make:** the brief's worked example puts employer taxes only in the tax withdrawal, so I book them as expenses when the tax is paid. A stricter accountant would accrue them at payroll time. I followed the brief's pattern and say so here.

## 2. Approach

I split the work into five parts so that each could be tested alone: **read** the file into cells, **understand** the labels, **check** the arithmetic, **match** a withdrawal to a group of figures, **build** the split and prove it sums.

The design rule that shaped everything: *a number is only trusted if the arithmetic agrees.* Reading is allowed to be imperfect because every figure then has to survive exact checks, and anything that fails is shown to a person instead of being fixed quietly.

Matching a withdrawal is arithmetic first, wording second. The tool looks for a group of figures (net pay; all taxes; employee taxes only; employer taxes only; federal only; state only; 401(k); 401(k) plus match) that equals the bank amount to the cent. The bank description is used only to choose between groups that tie, and to warn when it contradicts the amount ("RETIRE401" on an amount that equals the tax total). If nothing matches, it says which figures it did find and why the withdrawal might not belong to this payroll. As a last resort it looks for a combination of figures that adds up and always marks that as needing review.

## 3. Accuracy: how I made sure the numbers are right

* **Exact money.** Everything is `Decimal`. Values are parsed from text ("$1,234.56", "(870.00)", "870.00-"). Spreadsheet float noise (870.0000000000002) is rounded to cents with a note. Bare integers are never treated as money, because in payroll files they are IDs and hours.
* **Cross-checks, all to the cent:** gross + reimbursements − deductions = net, overall and **per employee row**; every totals row = the sum of the rows above; stated subtotals ("Employee taxes", "Total employer taxes") = their components; section totals = their lines; the same figure seen twice must agree. When a document gives only combined deductions, the tool picks the reading that reconciles and says so.
* **Flag, never guess.** Unknown labels, unclassifiable columns, conflicting values, a bank amount that fits two groups or none, a bank date far from the pay date, a deposit instead of a withdrawal, a scan: each downgrades the split to "Needs your review" with a plain-English reason.
* **The user can correct.** Click any extracted amount, retype it, and everything recalculates and re-checks. A wrong correction is caught by the same checks.
* **Measured results** (full detail in TEST_REPORT.md):
  * Blind documents I had not tuned on, **first run:** 67/70 values exact, 14/18 splits correct, **0 wrong splits marked verified**. The misses were three abbreviations for "withholding" (FWH, SWH, St WH); the tool noticed the mismatch and refused to trust those splits.
  * After fixing them: 70/70 and 18/18, but that is tuning on the test, so I treat it as a regression check only.
  * The assignment PDF itself: all values exact, all three splits verified.
  * 12 adversarial documents (a net pay 10 cents off, an unknown deduction column, a wrong totals row, an ambiguous amount, a withdrawal that matches nothing, a deposit, spreadsheet float noise, a non-payroll file, a scan) all behaved correctly.
* **Where it still gets things wrong or is weak:**
  * **Scans.** OCR misread digits (140.65 became 440.65; only 4 of 11 values on a ruled-table scan). The checks caught every error, but the tool cannot read scans well.
  * **Real provider files.** I could only test recreated layouts. A real export may use labels or structures I have not seen; the likely outcome is a flagged document, not a wrong trusted one, but I cannot prove that on files I have not seen.
  * **Unusual deductions with a normal-sounding name** (for example "Support") are mapped by keyword to an "other deduction" at medium confidence. If that is wrong the split is still arithmetically right but could land in a wrong account.

## 4. Decisions

* **Rules and arithmetic, not an AI model.** I considered an LLM to read documents. Reasons against, for *this* problem: it can produce a plausible wrong digit with no warning; results can differ between runs; it needs an API key, costs money per document and sends client payroll data to a third party; and I could not have measured its failure rate honestly in the time. Rules are deterministic, free and explainable ("this came from row 5"). **Where an LLM would help:** classifying a label the lexicon does not know, and reading hard scans. In both cases its output would have to pass the same exact arithmetic checks, so it could never override them.
* **One internal format for all file types.** CSV, Excel and PDF are all turned into rows of positioned cells, so one extractor handles all of them. For PDFs I keep word coordinates so a number is matched to a heading by position even when the PDF has no ruled lines.
* **Concept vocabulary, not provider templates.** A synonym list (FIT, FWT, Fed Tax, Federal Withholding...), employee/employer cues ("Company", "(ER)") and section headings. This is what generalises to documents I have not seen, and it is the part most likely to need additions.
* **Streamlit.** Fastest route to a clear, runnable interface with editable tables. Not deployed.
* **Scans:** built OCR as best effort, always forced to review.

## 5. Blockers and what I did about them

1. **No real provider documents.** Real registers sit behind customer logins. I recreated one for each of five providers from public descriptions. This is the biggest limit on how far my accuracy numbers can be trusted.
2. **My own bugs, found by testing.** A report title line ("Company Code: ...") was read as a column-group heading, so every column flipped to the employer side. Department subtotal rows were counted as employees and doubled the sums. A long label ran into the first number in a PDF and merged with it. A section called "Company Taxes and Contributions" was taken for a column header. "Direct Deposit" under Net Pay became a fake employer tax. I built a scoring tool early so each of these showed up as a specific wrong number.
2b. **The opposite failure: correct answers sent to review.** Looking at the app, three documents with exact values were all marked "needs review". Two bugs in my own checks (a row of group headings was mistaken for the header; the combined-tax column was left out of the per-employee check). My scorer only measured accuracy, so I added a "correct but flagged" measure and a test for it. A tool that cries wolf gets ignored, which is as damaging as one that misses errors.
3. **A trusted-but-wrong risk I almost shipped.** A document with a numeric column I could not classify still came out VERIFIED, because the arithmetic happened to balance without it. I changed the rule so any skipped amount forces review.
4. **The brief itself exposed two bugs.** Running the engine directly on the assignment PDF, a sentence containing a number was read as a deduction, and the bank table rows were read as employer taxes. Fixed.
5. **My own answer key was wrong in four places** on the blind set (figures that were not in the documents). I fixed the key and kept the raw first-run output in the repo.
6. **OCR.** Tesseract misread digits. I tried upscaling, thresholding and removing the ruled lines; every variant did worse, but the experiment was confounded (upscaling broke my cell-gap threshold). I stopped there rather than keep tuning, and kept plain OCR with the always-review rule.
7. **Process:** I started the engine before I had read the PDF line by line, working from the sample figures. They turned out to match, but I then re-read the whole brief, built the interface and tests against its requirements (typing a single transaction, three required splits, per-provider accuracy table), and finally ran the engine directly on the brief PDF, which is where bugs 4 above surfaced.
8. **QuickBooks export is unproven.** The columns match Intuit's help page; I did not test a real import and the page gives no date format.

**What I would do differently:** write the scoring tool and the blind documents *first*, get even two real exports from an accountant before writing any code, and keep the answer key generated from a single source so it cannot disagree with the documents.

## 6. Next steps (another week)

1. Real documents: collect 20 real exports (with client details removed) and measure properly.
2. LLM fallback for unknown labels and hard scans, always gated by the arithmetic checks.
3. A layout-aware OCR or document model in place of plain Tesseract.
4. Remember a firm's account names per client, and suggest the chart-of-accounts mapping automatically.
5. Several pay runs in one file; other tax withdrawals (federal 941 vs each state separately, already partly supported); other countries.
6. Post splits straight to a QuickBooks sandbox; test the import file for real.
7. Batch mode: hundreds of clients, a review queue sorted by risk.
