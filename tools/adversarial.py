"""Adversarial cases: the prototype must FLAG these, not guess. Each case states the behaviour that counts as a pass.

Run: python tools/adversarial.py     (writes the broken documents to samples/adversarial/)
"""
from __future__ import annotations

import csv
import io
import sys
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import openpyxl
from payrollsplit import BankTxn, extract_file, run
from payrollsplit.readers import ReadError

OUT = Path(__file__).resolve().parent.parent / "samples" / "adversarial"
OUT.mkdir(parents=True, exist_ok=True)

HDR = ["Employee", "Gross pay", "Federal income tax", "Social Security", "Medicare", "State income tax", "401(k)", "Net pay"]
EMPS = [["Priya Raman", "4000.00", "400.00", "248.00", "58.00", "160.00", "200.00", "2934.00"],
        ["James Carter", "3200.00", "280.00", "198.40", "46.40", "128.00", "0.00", "2547.20"],
        ["Sofia Martinez", "2500.00", "190.00", "155.00", "36.25", "100.00", "125.00", "1893.75"]]
TOT = ["Total", "9700.00", "870.00", "601.40", "140.65", "388.00", "325.00", "7374.95"]
ER = [["Employer tax", "Amount"], ["Employer Social Security", "601.40"], ["Employer Medicare", "140.65"],
      ["Federal Unemployment (FUTA)", "58.20"], ["State Unemployment (SUTA)", "261.90"], ["Total", "1062.15"]]
NET = BankTxn("T1", "2026-12-18", "PAYPRO NET PAY", D("-7374.95"))
TAX = BankTxn("T2", "2026-12-18", "PAYPRO TAX", D("-3062.20"))
K401 = BankTxn("T3", "2026-12-22", "RETIRE401 CONTRIBUTION", D("-325.00"))


def to_csv(rows) -> bytes:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    return buf.getvalue().encode()


def doc(emps=EMPS, tot=TOT, er=ER, hdr=HDR):
    return to_csv([hdr] + emps + [tot] + [[]] + er)


def status(res, txn_id):
    return next(r for r in res.results if r.txn.id == txn_id)


def has_msg(tr, *words):
    text = " ".join(m for _, m in tr.messages).lower()
    return all(w.lower() in text for w in words)


def case_net_off(): # one employee's net is wrong by 10 cents; totals row consistent with the rows
    e = [r[:] for r in EMPS]
    e[1][7] = "2547.30"
    tot = TOT[:]
    tot[7] = "7375.05"
    return "A1_net_off_by_10_cents.csv", doc(e, tot), [BankTxn("T1", "2026-12-18", "PAYPRO NET PAY", D("-7375.05"))], \
        lambda res: status(res, "T1").status != "VERIFIED" and any("do not add up" in c.title or "does NOT equal" in c.title for c in res.analysis.blocking)


def case_unknown_deduction():
    hdr = HDR[:7] + ["Wellness Clawback"] + HDR[7:]
    e = [r[:7] + ["10.00"] + r[7:] for r in EMPS]
    e = [r[:] for r in e]
    tot = TOT[:7] + ["30.00"] + TOT[7:]
    return "A2_unknown_deduction_column.csv", doc(e, tot, ER, hdr), [NET], \
        lambda res: status(res, "T1").status != "VERIFIED" and any(l == "Wellness Clawback" for l, _, _ in res.extraction.unrecognised)


def case_unknown_deduction_reduces_net():
    """The unknown column really was taken out of pay, so net = gross - known deductions - clawback."""
    hdr = HDR[:7] + ["Wellness Clawback"] + HDR[7:]
    e = [r[:7] + ["10.00"] + r[7:] for r in EMPS]
    for r in e:
        r[8] = f"{D(r[8]) - D('10.00'):.2f}"
    tot = TOT[:7] + ["30.00", f"{D(TOT[7]) - D('30.00'):.2f}"]
    return "A2b_unknown_deduction_reduces_net.csv", doc(e, tot, ER, hdr), [BankTxn("T1", "2026-12-18", "PAYPRO NET PAY", D(TOT[7]) - D("30.00") and -(D(TOT[7]) - D("30.00")))], \
        lambda res: status(res, "T1").status != "VERIFIED" and any("does NOT equal" in c.title for c in res.analysis.blocking)


def case_total_wrong():
    tot = TOT[:]
    tot[1] = "9800.00"
    return "A3_totals_row_does_not_match_rows.csv", doc(tot=tot), [NET], \
        lambda res: any("totals" in c.title.lower() and not c.ok for c in res.analysis.checks) and status(res, "T1").status != "VERIFIED"


def case_ambiguous():
    rows = [["Employee", "Gross pay", "Federal income tax", "Social Security", "Medicare", "State income tax", "Net pay"],
            ["Alex Doe", "5000.00", "500.00", "310.00", "72.50", "200.00", "3917.50"],
            ["Total", "5000.00", "500.00", "310.00", "72.50", "200.00", "3917.50"], [],
            ["Employer tax", "Amount"], ["Employer Social Security", "310.00"], ["Employer Medicare", "72.50"], ["FUTA", "30.00"], ["SUTA", "670.00"]]
    t = BankTxn("T1", "2026-12-18", "PAYROLL", D("-1082.50"))
    return "A4_ambiguous_amount.csv", to_csv(rows), [t], \
        lambda res: status(res, "T1").status == "REVIEW" and len(status(res, "T1").candidates) >= 2


def case_no_match():
    return "A5_bank_amount_matches_nothing.csv", doc(), [BankTxn("T1", "2026-12-18", "PAYPRO NET PAY", D("-4000.01"))], \
        lambda res: status(res, "T1").status == "FAILED" and status(res, "T1").split is None and has_msg(status(res, "T1"), "does not equal")


def case_hint_mismatch():
    t = BankTxn("T1", "2026-12-22", "RETIRE401 CONTRIBUTION", D("-3062.20"))   # tax amount, 401k wording
    return "A6_description_contradicts_amount.csv", doc(), [t], \
        lambda res: status(res, "T1").status == "REVIEW" and has_msg(status(res, "T1"), "suggests a different kind")


def case_deposit():
    t = BankTxn("T1", "2026-12-18", "PAYPRO NET PAY", D("7374.95"))
    return "A7_positive_bank_amount.csv", doc(), [t], \
        lambda res: status(res, "T1").status == "REVIEW" and has_msg(status(res, "T1"), "positive")


def case_float_noise():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(HDR)
    for r in EMPS:
        ws.append([r[0]] + [float(v) for v in r[1:]])
    ws.append(["Total", 9700.0, 870.0000000000002, 601.4, 140.65, 388.0, 325.0, 7374.95])
    ws.append([])
    for r in ER:
        ws.append([r[0], r[1] if r[1] == "Amount" else float(r[1])])
    b = io.BytesIO()
    wb.save(b)
    return "A8_float_noise_in_xlsx.xlsx", b.getvalue(), [NET, TAX, K401], \
        lambda res: all(r.status == "VERIFIED" for r in res.results) and res.extraction.amount("ee.fit") == D("870.00")


def case_cell_hidden_decimals():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(HDR)
    for r in EMPS:
        ws.append([r[0]] + [float(v) for v in r[1:]])
    ws.append(["Total", 9700.0, 870.004, 601.4, 140.65, 388.0, 325.0, 7374.95])
    b = io.BytesIO()
    wb.save(b)
    return "A9_cell_with_hidden_third_decimal.xlsx", b.getvalue(), [NET], \
        lambda res: any("displays as" in n or "rounded" in n for _, n in res.extraction.parse_notes)


def case_not_payroll():
    return "A10_not_a_payroll_document.csv", to_csv([["Item", "Qty", "Price"], ["Widget", "3", "4.50"], ["Gadget", "1", "19.99"]]), [BankTxn("T1", "2026-12-18", "PAYROLL", D("-100.00"))], \
        lambda res: not res.extraction.items or status(res, "T1").status != "VERIFIED"


CASES = [case_net_off, case_unknown_deduction, case_unknown_deduction_reduces_net, case_total_wrong, case_ambiguous, case_no_match, case_hint_mismatch, case_deposit,
         case_float_noise, case_cell_hidden_decimals, case_not_payroll]


def scanned_pdf() -> bytes:
    """A PDF that contains only a picture of text (no text layer), like a phone photo or scan."""
    from PIL import Image, ImageDraw
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    img = Image.new("RGB", (900, 400), "white")
    d = ImageDraw.Draw(img)
    d.text((20, 20), "Payroll Register   Gross 9,700.00   Net 7,374.95", fill="black")
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawImage(ImageReader(img), 40, 400, width=500, height=222)
    c.save()
    return buf.getvalue()


def main():
    passed = 0
    rows = []
    for fn in CASES:
        name, data, bank, check = fn()
        (OUT / name).write_bytes(data)
        # sidecar so the app loads this case's own bank rows when the sample is picked
        import json as _json
        (OUT / (Path(name).stem + ".truth.json")).write_text(_json.dumps(
            {"bank": [{"date": b.date, "description": b.description, "amount": f"{b.amount:.2f}"} for b in bank]}))
        try:
            ex = extract_file(data, name)
            txns = [BankTxn(f"T{i}", b.date, b.description, b.amount) for i, b in enumerate(bank, 1)]
            res = run(ex, txns)
            ok = bool(check(res))
            detail = "; ".join(f"{r.txn.id}:{r.status}" for r in res.results)
        except ReadError as e:
            ok, detail = False, f"ReadError: {e}"
        rows.append((name, ok, detail))
        passed += ok
    # scanned document: must give a clear error, never numbers
    data = scanned_pdf()
    (OUT / "A11_scanned_image_only.pdf").write_bytes(data)
    try:
        ex = extract_file(data, "A11_scanned_image_only.pdf")
        res = run(ex, [BankTxn("T1", "2026-12-18", "PAYPRO NET PAY", D("-7374.95"))])
        ok = ex.ocr and all(r.status != "VERIFIED" for r in res.results)
        rows.append(("A11_scanned_image_only.pdf", ok, f"read by OCR, never verified: {[r.status for r in res.results]}"))
        passed += ok
    except ReadError as e:
        ok = "scan" in str(e).lower() or "recogni" in str(e).lower()
        rows.append(("A11_scanned_image_only.pdf", ok, "clear error: " + str(e)[:70]))
        passed += ok
    for name, ok, detail in rows:
        print(f"{'PASS' if ok else 'FAIL'}  {name:46s} {detail[:80]}")
    print(f"\n{passed}/{len(rows)} adversarial cases behaved correctly")
    return passed == len(rows)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
