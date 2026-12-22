"""Generate the BLIND test set. Written after the dev set was frozen; deliberately different layouts,
abbreviations and number styles. It is run ONCE before any tuning (see TEST_REPORT.md for the first-run result).

'Blind' is relative: the same person wrote the engine and these files. They avoid reusing dev structures,
but they are not documents from outside.
"""
from __future__ import annotations

import csv
import json
import sys
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import openpyxl
from openpyxl.styles import Font
from reportlab.lib.pagesizes import letter, landscape
from reportlab.pdfgen import canvas

from gen_common import expected_bank, make_model, money, q, write_truth

OUT = Path(__file__).resolve().parent.parent / "samples" / "blind"
OUT.mkdir(parents=True, exist_ok=True)


# B1: tall CSV, "Current / YTD" columns, $ signs and (parenthesis) negatives, reimbursements, bi-weekly
def b1():
    m = make_model(901, 5, health=True, reimb=True)
    t = m["totals"]
    ytd = lambda v: v * D("24") + D("97.13")
    rows = [["Payroll Summary Report", "", ""], ["Employer: Northwind Cycles Co.", "Pay Date: 12/24/2026", ""], ["", "Current", "YTD"],
            ["EARNINGS", "", ""],
            ["Total Gross Wages", money(t["gross"], "usd"), money(ytd(t["gross"]), "usd")],
            ["Expense Reimbursements", money(t["reimb"], "usd"), money(ytd(t["reimb"]), "usd")],
            ["EMPLOYEE WITHHOLDINGS", "", ""]]
    for lab, k in [("Federal Income Tax", "ee.fit"), ("Social Security Tax", "ee.ss"), ("Medicare Tax", "ee.medicare"), ("State Income Tax", "ee.sit"),
                   ("401(k) Employee Contribution", "ee.k401"), ("Health Insurance Premium", "ee.other.health_insurance")]:
        rows.append([lab, f"(${t[k]:,.2f})", f"(${ytd(t[k]):,.2f})"])
    rows += [["NET PAY", "", ""], ["Net Pay (Checks and Direct Deposit)", money(t["net"], "usd"), money(ytd(t["net"]), "usd")],
             ["EMPLOYER COSTS", "", ""]]
    for lab, k in [("Employer Social Security", "er.ss"), ("Employer Medicare", "er.medicare"), ("Federal Unemployment Tax", "er.futa"),
                   ("State Unemployment Tax", "er.suta"), ("Employer 401(k) Match", "er.k401")]:
        rows.append([lab, money(t[k], "usd"), money(ytd(t[k]), "usd")])
    with open(OUT / "B1_tall_csv_current_ytd.csv", "w", newline="") as f:
        csv.writer(f).writerows(rows)
    write_truth(OUT / "B1_tall_csv_current_ytd.truth.json", {"provider": "Blind B1 - generic summary CSV (Current/YTD, $ and parentheses)", "files": ["B1_tall_csv_current_ytd.csv"]},
                m, expected_bank(m, include_match=True, date="2026-12-24"))


# B2: PDF, dotted leaders, pre-/post-tax sections
def b2():
    m = make_model(902, 6, sdi=True, health=True)
    t = m["totals"]
    c = canvas.Canvas(str(OUT / "B2_pdf_dotted_leaders.pdf"), pagesize=letter)
    W, H = letter
    c.setFont("Helvetica-Bold", 13)
    c.drawString(60, H - 60, "Payroll Journal")
    c.setFont("Helvetica", 9)
    c.drawString(60, H - 76, "Cedar & Pine Furniture   |   Pay Period 12/16/2026 - 12/31/2026   |   Pay Date 12/31/2026")
    y = H - 110

    def sec(title):
        nonlocal y
        y -= 6
        c.setFont("Helvetica-Bold", 10)
        c.drawString(60, y, title)
        y -= 15

    def ln(label, v):
        nonlocal y
        c.setFont("Helvetica", 9)
        c.drawString(70, y, label + " " + "." * max(3, 62 - len(label)))
        c.drawRightString(500, y, money(v))
        y -= 13

    sec("Gross Earnings")
    ln("Total Gross Earnings", t["gross"])
    sec("Pre-Tax Deductions")
    ln("401(k) Employee Contribution", t["ee.k401"])
    ln("Health Insurance Premium", t["ee.other.health_insurance"])
    sec("Taxes Withheld From Employees")
    ln("Federal Income Tax", t["ee.fit"])
    ln("Social Security", t["ee.ss"])
    ln("Medicare", t["ee.medicare"])
    ln("State Income Tax", t["ee.sit"])
    ln("State Disability Insurance", t["ee.sdi"])
    sec("Net Pay")
    ln("Total Net Pay", t["net"])
    sec("Employer Taxes")
    ln("Social Security (Employer)", t["er.ss"])
    ln("Medicare (Employer)", t["er.medicare"])
    ln("Federal Unemployment (FUTA)", t["er.futa"])
    ln("State Unemployment Insurance", t["er.suta"])
    sec("Employer Contributions")
    ln("401(k) Employer Match", t["er.k401"])
    c.save()
    write_truth(OUT / "B2_pdf_dotted_leaders.truth.json", {"provider": "Blind B2 - generic PDF journal (dotted leaders)", "files": ["B2_pdf_dotted_leaders.pdf"]},
                m, expected_bank(m, include_match=False, date="2026-12-31"))


# B3: XLSX, employees across columns with spacer columns, merged title, abbreviations
def b3():
    m = make_model(903, 4, health=True)
    emps, t = m["employees"], m["totals"]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Run 12-17"
    ws["A1"] = "Ironbridge Machining - Payroll Register"
    ws["A1"].font = Font(bold=True, size=14)
    ws.merge_cells("A1:H1")
    ws["A2"] = "Pay period ending 12/15/2026   Check date 12/17/2026"
    ws.append([])
    hdr = ["Line item", None] + [e["name"] for e in emps] + [None, "Company Total"]
    ws.append(hdr)

    def row(label, key, neg=False):
        vals = [e[key] for e in emps]
        tot = t[key]
        ws.append([label, None] + [num(-v if neg else v) for v in vals] + [None, num(-tot if neg else tot)])

    num = float
    row("Gross Wages", "gross")
    row("FWH", "ee.fit", True)
    row("FICA-SS", "ee.ss", True)
    row("FICA-MED", "ee.medicare", True)
    row("SWH (CA)", "ee.sit", True)
    row("401k EE", "ee.k401", True)
    row("Medical", "ee.other.health_insurance", True)
    ws.append(["Net Pay", None] + [num(e["net"]) for e in emps] + [None, num(t["net"])])
    ws.append([])
    ws.append(["Employer-side costs"])
    row("ER FICA-SS", "er.ss")
    row("ER FICA-MED", "er.medicare")
    row("FUTA", "er.futa")
    row("SUTA", "er.suta")
    row("ER 401k", "er.k401")
    wb.save(OUT / "B3_xlsx_transposed_abbrev.xlsx")
    write_truth(OUT / "B3_xlsx_transposed_abbrev.truth.json", {"provider": "Blind B3 - generic XLSX (transposed, abbreviations, spacer columns)", "files": ["B3_xlsx_transposed_abbrev.xlsx"]},
                m, expected_bank(m, include_match=False, date="2026-12-17"))


# B4: landscape PDF, 12 employees over two pages, employer taxes as columns of the same table, "Grand Totals"
def b4():
    m = make_model(904, 12, health=False, match=False)
    cols = [("Reg Pay", "reg"), ("OT Pay", "ot"), ("Gross", "gross"), ("Fed WH", "ee.fit"), ("SS", "ee.ss"), ("MED", "ee.medicare"), ("St WH", "ee.sit"),
            ("401k", "ee.k401"), ("Net", "net"), ("ER SS", "er.ss"), ("ER MED", "er.medicare"), ("FUTA", "er.futa"), ("SUTA", "er.suta")]
    for e in m["employees"]:
        e["reg"] = q(e["gross"] * D("0.9"))
        e["ot"] = e["gross"] - e["reg"]
    m["totals"]["reg"] = sum((e["reg"] for e in m["employees"]), D(0))
    m["totals"]["ot"] = sum((e["ot"] for e in m["employees"]), D(0))
    c = canvas.Canvas(str(OUT / "B4_pdf_landscape_two_pages.pdf"), pagesize=landscape(letter))
    W, H = landscape(letter)
    xr = [165 + 46 * i + 40 for i in range(len(cols))]

    def header(page):
        c.setFont("Helvetica-Bold", 10)
        c.drawString(36, H - 36, "Quarry Hill Landscaping - Payroll Register   12/01/2026 - 12/15/2026   Pay date 12/18/2026")
        c.setFont("Helvetica", 7)
        c.drawRightString(W - 36, H - 36, f"Page {page}")
        c.setFont("Helvetica-Bold", 7.5)
        c.drawString(36, H - 62, "Employee")
        for (lab, _), x in zip(cols, xr):
            c.drawRightString(x, H - 62, lab)
        c.line(36, H - 66, W - 36, H - 66)

    def row(y, label, d, bold=False):
        c.setFont("Helvetica-Bold" if bold else "Helvetica", 7.5)
        c.drawString(36, y, label)
        for (_, k), x in zip(cols, xr):
            c.drawRightString(x, y, money(d[k]))

    header(1)
    y = H - 80
    for i, e in enumerate(m["employees"]):
        if i == 7:
            c.showPage()
            header(2)
            y = H - 80
        row(y, e["name"], e)
        y -= 13
    row(y - 6, "Grand Totals", m["totals"], True)
    c.save()
    write_truth(OUT / "B4_pdf_landscape_two_pages.truth.json", {"provider": "Blind B4 - generic PDF register (12 employees, 2 pages, employer columns inline)", "files": ["B4_pdf_landscape_two_pages.pdf"]},
                m, expected_bank(m, include_match=False), exclude=("er.k401",))


# B5: semicolon CSV, only COMBINED employee taxes and COMBINED employer taxes
def b5():
    m = make_model(905, 5, health=True)
    t = m["totals"]
    ee_comb = lambda e: e["ee.fit"] + e["ee.ss"] + e["ee.medicare"] + e["ee.sit"]
    er_comb = lambda e: e["er.ss"] + e["er.medicare"] + e["er.futa"] + e["er.suta"]
    rows = [["Gross Pay", "Employee Taxes", "401(k)", "Health Insurance", "Net Pay", "Employer Taxes"]]
    hdr = ["Employee"] + rows[0]
    out = [["Studio Nine Creative LLC"], ["Pay date: 2026-12-18"], hdr]
    for e in m["employees"]:
        out.append([e["name"], f"{e['gross']:.2f}", f"{ee_comb(e):.2f}", f"{e['ee.k401']:.2f}", f"{e['ee.other.health_insurance']:.2f}", f"{e['net']:.2f}", f"{er_comb(e):.2f}"])
    ee_t = sum((ee_comb(e) for e in m["employees"]), D(0))
    er_t = sum((er_comb(e) for e in m["employees"]), D(0))
    out.append(["TOTAL", f"{t['gross']:.2f}", f"{ee_t:.2f}", f"{t['ee.k401']:.2f}", f"{t['ee.other.health_insurance']:.2f}", f"{t['net']:.2f}", f"{er_t:.2f}"])
    with open(OUT / "B5_semicolon_combined_taxes.csv", "w", newline="") as f:
        csv.writer(f, delimiter=";").writerows(out)
    truth = {"provider": "Blind B5 - generic CSV (semicolon, ONLY combined tax totals)", "files": ["B5_semicolon_combined_taxes.csv"],
             "expected_values": {"gross": f"{t['gross']:.2f}", "agg.ee_taxes": f"{ee_t:.2f}", "ee.k401": f"{t['ee.k401']:.2f}",
                                 "ee.other.health_insurance": f"{t['ee.other.health_insurance']:.2f}", "net": f"{t['net']:.2f}", "agg.er_total": f"{er_t:.2f}"},
             "bank": [{"date": "2026-12-18", "description": "PAYROLL NET", "amount": f"{-t['net']:.2f}", "kind": "net"},
                      {"date": "2026-12-18", "description": "TAX PAYMENT", "amount": f"{-(ee_t + er_t):.2f}", "kind": "tax_all"},
                      {"date": "2026-12-22", "description": "401K", "amount": f"{-t['ee.k401']:.2f}", "kind": "k401"}]}
    (OUT / "B5_semicolon_combined_taxes.truth.json").write_text(json.dumps(truth, indent=2))


# B6: XLSX with Summary + Detail + Notes sheets (same totals repeated)
def b6():
    m = make_model(906, 6, sdi=False, ett=False, health=True)
    emps, t = m["employees"], m["totals"]
    wb = openpyxl.Workbook()
    s = wb.active
    s.title = "Summary"
    s.append(["Payroll summary - Tidewater Print Shop"])
    s.append(["Pay date", "2026-12-18"])
    s.append([])
    for lab, k in [("Gross pay", "gross"), ("Federal income tax", "ee.fit"), ("Social Security", "ee.ss"), ("Medicare", "ee.medicare"), ("State income tax", "ee.sit"),
                   ("401(k)", "ee.k401"), ("Health insurance", "ee.other.health_insurance"), ("Net pay", "net")]:
        s.append([lab, float(t[k])])
    s.append([])
    s.append(["Employer taxes", "Amount"])
    for lab, k in [("Employer Social Security", "er.ss"), ("Employer Medicare", "er.medicare"), ("FUTA", "er.futa"), ("SUTA", "er.suta")]:
        s.append([lab, float(t[k])])
    d = wb.create_sheet("Detail")
    cols = [("Gross pay", "gross"), ("Federal income tax", "ee.fit"), ("Social Security", "ee.ss"), ("Medicare", "ee.medicare"), ("State income tax", "ee.sit"),
            ("401(k)", "ee.k401"), ("Health insurance", "ee.other.health_insurance"), ("Net pay", "net")]
    d.append(["Employee"] + [c[0] for c in cols])
    for e in emps:
        d.append([e["name"]] + [float(e[k]) for _, k in cols])
    d.append(["Total"] + [float(t[k]) for _, k in cols])
    n = wb.create_sheet("Notes")
    n.append(["Prepared by payroll admin. Net pay includes one off-cycle bonus."])
    wb.save(OUT / "B6_xlsx_multi_sheet.xlsx")
    write_truth(OUT / "B6_xlsx_multi_sheet.truth.json", {"provider": "Blind B6 - generic XLSX (Summary + Detail + Notes sheets)", "files": ["B6_xlsx_multi_sheet.xlsx"]},
                m, expected_bank(m, include_match=False), exclude=("er.k401",))


if __name__ == "__main__":
    for f in (b1, b2, b3, b4, b5, b6):
        f()
    print("blind set written to", OUT)
