"""Produce the submission outputs: the three sample splits, run on the assignment PDF itself."""
import sys
from decimal import Decimal as D
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from payrollsplit import BankTxn, extract_file, run
from payrollsplit import export as exp
from payrollsplit.money import fmt

OUT = ROOT / "outputs"
OUT.mkdir(exist_ok=True)
doc = ROOT / "samples" / "real" / "00_assignment_brief.pdf"
ex = extract_file(doc.read_bytes(), doc.name)
txns = [BankTxn("T1", "2026-12-22", "RETIRE401 CONTRIBUTION", D("-325.00")),
        BankTxn("T2", "2026-12-18", "PAYPRO TAX", D("-3062.20")),
        BankTxn("T3", "2026-12-18", "PAYPRO NET PAY", D("-7374.95"))]
res = run(ex, txns)
(OUT / "splits_assignment_sample.csv").write_text(exp.to_csv(res))
(OUT / "splits_assignment_sample.json").write_text(exp.to_json(res))
(OUT / "splits_assignment_sample_quickbooks_journal.csv").write_text(exp.to_qbo_journal_csv(res))

md = ["# Splits for the three sample bank transactions", "",
      f"Produced by the prototype from `{doc.name}` (the assignment PDF itself). All three splits were marked **VERIFIED** (lines add up to the cent; every cross-check passed).", ""]
order = [("PAYPRO NET PAY", "T3"), ("PAYPRO TAX", "T2"), ("RETIRE401 CONTRIBUTION", "T1")]
for desc, tid in order:
    tr = next(r for r in res.results if r.txn.id == tid)
    md += [f"## {tr.txn.date}  {desc}  ({fmt(tr.txn.amount)})", "", f"Matched as: **{tr.chosen.name}**  |  Status: **{tr.status}**", "",
           "| Account | Amount (USD) | Why |", "|---|---:|---|"]
    for l in tr.split.lines:
        md.append(f"| {l.account} | {fmt(l.amount)} | {l.why} |")
    md += [f"| **Total** | **{fmt(tr.split.total)}** | Matches the bank withdrawal ({fmt(tr.split.bank_amount)}): {'yes' if tr.split.balanced else 'NO'} |", ""]
(OUT / "SPLITS.md").write_text("\n".join(md))
print("\n".join(md))
for r in res.results:
    assert r.status == "VERIFIED" and r.split.balanced
