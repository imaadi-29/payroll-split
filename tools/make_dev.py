"""Generate the DEV test set (used while building/tuning the prototype).

Provider layouts are recreated from public descriptions (Gusto payroll journal, ADP payroll register,
Paychex payroll journal, QuickBooks Payroll Summary, Rippling payroll register). They are approximations,
not real exports - see TEST_REPORT.md for that caveat.
"""
from __future__ import annotations

import csv
import sys
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import openpyxl
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfgen import canvas
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak

from gen_common import expected_bank, make_model, money, q, write_truth

OUT = Path(__file__).resolve().parent.parent / "samples" / "dev"
OUT.mkdir(parents=True, exist_ok=True)
ST = getSampleStyleSheet()


def num(x):  # float cell for xlsx
    return float(x)


# ---------------------------------------------------------------- 0. Assignment sample (exact figures from the brief)
def assignment_sample():
    emps = [("Priya Raman", "4000.00", "400.00", "248.00", "58.00", "160.00", "200.00", "2934.00"),
            ("James Carter", "3200.00", "280.00", "198.40", "46.40", "128.00", "0.00", "2547.20"),
            ("Sofia Martinez", "2500.00", "190.00", "155.00", "36.25", "100.00", "125.00", "1893.75")]
    hdr = ["Employee", "Gross pay", "Federal income tax", "Social Security", "Medicare", "State income tax", "401(k)", "Net pay"]
    tot = ["Total", "9,700.00", "870.00", "601.40", "140.65", "388.00", "325.00", "7,374.95"]
    er = [("Employer Social Security", "601.40"), ("Employer Medicare", "140.65"),
          ("Federal Unemployment (FUTA)", "58.20"), ("State Unemployment (SUTA)", "261.90")]
    # PDF with ruled tables, like the brief
    doc = SimpleDocTemplate(str(OUT / "01_assignment_sample.pdf"), pagesize=letter)
    story = [Paragraph("<b>Company:</b> Maple Street Bakery LLC | <b>Pay period:</b> Dec 1 to Dec 15, 2026 | <b>Pay date:</b> Dec 18, 2026", ST["Normal"]),
             Spacer(1, 10), Paragraph("Payroll register: employees (USD)", ST["Heading3"])]
    rows = [[Paragraph(h, ST["Normal"]) for h in hdr]] + [[e[0]] + [money(D(v)) for v in e[1:]] for e in emps] + [tot]
    t = Table(rows, colWidths=[85] + [60] * 7)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("FONTSIZE", (0, 0), (-1, -1), 8),
                           ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold")]))
    story += [t, Spacer(1, 14), Paragraph("Payroll register: employer taxes (USD)", ST["Heading3"])]
    t2 = Table([["Employer tax", "Amount"]] + [[a, b] for a, b in er] + [["Total", "1,062.15"]], colWidths=[180, 70])
    t2.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
    story.append(t2)
    doc.build(story)
    # xlsx + csv copies
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Company: Maple Street Bakery LLC", "", "Pay period: Dec 1 to Dec 15, 2026", "", "Pay date: Dec 18, 2026"])
    ws.append([])
    ws.append(hdr)
    for e in emps:
        ws.append([e[0]] + [float(v) for v in e[1:]])
    ws.append(["Total"] + [float(v.replace(",", "")) for v in tot[1:]])
    ws.append([])
    ws.append(["Employer tax", "Amount"])
    for a, b in er:
        ws.append([a, float(b)])
    ws.append(["Total", 1062.15])
    wb.save(OUT / "01_assignment_sample.xlsx")
    with open(OUT / "01_assignment_sample.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Company: Maple Street Bakery LLC", "Pay period: Dec 1 to Dec 15, 2026", "Pay date: Dec 18, 2026"])
        w.writerow(hdr)
        for e in emps:
            w.writerow(e)
        w.writerow(tot)
        w.writerow([])
        w.writerow(["Employer tax", "Amount"])
        for a, b in er:
            w.writerow([a, b])
        w.writerow(["Total", "1,062.15"])
    truth = {"provider": "Assignment sample (Maple Street Bakery)", "files": ["01_assignment_sample.pdf", "01_assignment_sample.xlsx", "01_assignment_sample.csv"],
             "expected_values": {"gross": "9700.00", "ee.fit": "870.00", "ee.ss": "601.40", "ee.medicare": "140.65", "ee.sit": "388.00",
                                 "ee.k401": "325.00", "net": "7374.95", "er.ss": "601.40", "er.medicare": "140.65", "er.futa": "58.20", "er.suta": "261.90"},
             "bank": [{"date": "2026-12-22", "description": "RETIRE401 CONTRIBUTION", "amount": "-325.00", "kind": "k401"},
                      {"date": "2026-12-18", "description": "PAYPRO TAX", "amount": "-3062.20", "kind": "tax_all"},
                      {"date": "2026-12-18", "description": "PAYPRO NET PAY", "amount": "-7374.95", "kind": "net"}]}
    import json
    (OUT / "01_assignment_sample.truth.json").write_text(json.dumps(truth, indent=2))


# ---------------------------------------------------------------- 1. Gusto-style payroll journal (CSV + XLSX), grouped two-row header
def gusto():
    m = make_model(101, 6, sdi=True, ett=True, health=True)
    cols = [("Gross earnings", "gross"),
            ("Federal Income Tax", "ee.fit"), ("Social Security", "ee.ss"), ("Medicare", "ee.medicare"), ("CA State Income Tax", "ee.sit"), ("CA SDI", "ee.sdi"),
            ("401(k) Employee", "ee.k401"), ("Health Insurance", "ee.other.health_insurance"),
            ("Net pay", "net"),
            ("Employer Social Security", "er.ss"), ("Employer Medicare", "er.medicare"), ("FUTA", "er.futa"), ("CA UI", "er.suta"), ("CA ETT", "er.ett"),
            ("401(k) Employer Match", "er.k401")]
    groups = {0: "Earnings", 1: "Employee taxes", 6: "Employee deductions", 8: "Net pay", 9: "Employer taxes", 14: "Company contributions"}
    g_row = [""] + [groups.get(i, "") for i in range(len(cols))]
    h_row = ["Employee"] + [c[0] for c in cols]
    body = [[e["name"]] + [money(e[k], "raw") for _, k in cols] for e in m["employees"]]
    tot = ["Totals"] + [money(m["totals"][k], "raw") for _, k in cols]
    pre = [["Payroll journal"], ["Company: Harbor Coffee Roasters Inc."], ["Pay period: 12/01/2026 - 12/15/2026", "Check date: 12/18/2026"], []]
    with open(OUT / "02_gusto_style_payroll_journal.csv", "w", newline="") as f:
        w = csv.writer(f)
        for r in pre + [g_row, h_row] + body + [tot]:
            w.writerow(r)
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in pre + [g_row, h_row]:
        ws.append(r)
    for e in m["employees"]:
        ws.append([e["name"]] + [num(e[k]) for _, k in cols])
    ws.append(["Totals"] + [num(m["totals"][k]) for _, k in cols])
    wb.save(OUT / "02_gusto_style_payroll_journal.xlsx")
    write_truth(OUT / "02_gusto_style_payroll_journal.truth.json",
                {"provider": "Gusto (recreated payroll journal)", "files": ["02_gusto_style_payroll_journal.csv", "02_gusto_style_payroll_journal.xlsx"]},
                m, expected_bank(m, include_match=True))


# ---------------------------------------------------------------- 2. ADP-style payroll register (PDF, no grid lines, abbreviations, departments)
def adp():
    m = make_model(202, 7, health=True, dept=True)
    cols = [("Gross Pay", "gross"), ("Fed Tax", "ee.fit"), ("SS Tax", "ee.ss"), ("Med Tax", "ee.medicare"), ("State Tax", "ee.sit"),
            ("401K", "ee.k401"), ("Health Ins", "ee.other.health_insurance"), ("Net Pay", "net")]
    path = OUT / "03_adp_style_payroll_register.pdf"
    c = canvas.Canvas(str(path), pagesize=landscape(letter))
    W, H = landscape(letter)
    xs = [40, 190, 255, 320, 385, 450, 515, 580, 650]   # name x, then right edges of 8 numeric cols

    def header(y, page):
        c.setFont("Helvetica-Bold", 11)
        c.drawString(40, H - 40, "Payroll Register Report")
        c.setFont("Helvetica", 8)
        c.drawString(40, H - 54, "Company Code: 4XQ  |  Blue Ridge Dental Group  |  Pay Period: 12/01/2026 to 12/15/2026  |  Pay Date: 12/18/2026")
        c.drawRightString(W - 40, H - 40, f"Page {page}")
        c.setFont("Helvetica-Bold", 8)
        c.drawString(xs[0], y, "Employee Name")
        for (lab, _), xr in zip(cols, xs[1:]):
            c.drawRightString(xr, y, lab)
        c.line(40, y - 3, 660, y - 3)

    def row(y, label, vals, bold=False):
        c.setFont("Helvetica-Bold" if bold else "Helvetica", 8)
        c.drawString(xs[0], y, label)
        for v, xr in zip(vals, xs[1:]):
            c.drawRightString(xr, y, v)

    page, y = 1, H - 90
    header(y, page)
    y -= 16
    for dept in ("Kitchen", "Front of house"):
        emps = [e for e in m["employees"] if e["dept"] == dept]
        c.setFont("Helvetica-Bold", 8)
        c.drawString(xs[0], y, f"Department: {dept}")
        y -= 13
        for e in emps:
            row(y, e["name"], [money(e[k]) for _, k in cols])
            y -= 12
        sub = {k: sum((e[k] for e in emps), D(0)) for _, k in cols}
        row(y, f"Subtotal: {dept[:5]}", [money(sub[k]) for _, k in cols], True)
        y -= 20
        if dept == "Kitchen":
            c.showPage()
            page += 1
            y = H - 90
            header(y, page)
            y -= 16
    row(y, "Company Total", [money(m["totals"][k]) for _, k in cols], True)
    y -= 34
    c.setFont("Helvetica-Bold", 9)
    c.drawString(40, y, "Employer Liabilities")
    y -= 14
    for lab, k in [("ER Social Security", "er.ss"), ("ER Medicare", "er.medicare"), ("FUTA", "er.futa"), ("State Unemployment (SUI)", "er.suta"), ("401K Employer Match", "er.k401")]:
        c.setFont("Helvetica", 8)
        c.drawString(40, y, lab)
        c.drawRightString(300, y, money(m["totals"][k]))
        y -= 12
    c.save()
    write_truth(OUT / "03_adp_style_payroll_register.truth.json",
                {"provider": "ADP (recreated payroll register)", "files": ["03_adp_style_payroll_register.pdf"]}, m, expected_bank(m, include_match=False))


# ---------------------------------------------------------------- 3. Paychex-style payroll journal (PDF, vertical sections, Current + YTD)
def paychex():
    m = make_model(303, 9, health=True, reimb=False)
    t = m["totals"]
    ytd = lambda v: v * D("23") + D("311.17")
    path = OUT / "04_paychex_style_payroll_journal.pdf"
    c = canvas.Canvas(str(path), pagesize=letter)
    W, H = letter
    c.setFont("Helvetica-Bold", 12)
    c.drawString(50, H - 50, "Payroll Journal - Company Summary")
    c.setFont("Helvetica", 8)
    c.drawString(50, H - 64, "Client: Lakeside Pet Clinic PC    Period: 12/01/2026 - 12/15/2026    Check Date: 12/18/2026")
    y = H - 95

    def head(title):
        nonlocal y
        c.setFont("Helvetica-Bold", 9)
        c.drawString(50, y, title)
        c.drawRightString(420, y, "Current")
        c.drawRightString(520, y, "Year to Date")
        c.line(50, y - 3, 530, y - 3)
        y -= 15

    def line(label, v, bold=False, dots=True):
        nonlocal y
        c.setFont("Helvetica-Bold" if bold else "Helvetica", 8.5)
        c.drawString(58, y, label)
        c.drawRightString(420, y, money(v))
        c.drawRightString(520, y, money(ytd(v)))
        y -= 12

    head("EARNINGS")
    reg = q(t["gross"] * D("0.9"))
    line("Regular Pay", reg)
    line("Overtime Pay", t["gross"] - reg)
    line("Total Earnings", t["gross"], True)
    y -= 8
    head("EMPLOYEE TAXES WITHHELD")
    for lab, k in [("Federal Withholding", "ee.fit"), ("Social Security Tax", "ee.ss"), ("Medicare Tax", "ee.medicare"), ("State Withholding", "ee.sit")]:
        line(lab, t[k])
    line("Total Taxes Withheld", t["ee.fit"] + t["ee.ss"] + t["ee.medicare"] + t["ee.sit"], True)
    y -= 8
    head("EMPLOYEE DEDUCTIONS")
    line("401(k) Employee Deferral", t["ee.k401"])
    line("Medical Insurance", t["ee.other.health_insurance"])
    line("Total Deductions", t["ee.k401"] + t["ee.other.health_insurance"], True)
    y -= 8
    head("EMPLOYER TAXES AND CONTRIBUTIONS")
    for lab, k in [("Employer Social Security", "er.ss"), ("Employer Medicare", "er.medicare"), ("Federal Unemployment (FUTA)", "er.futa"), ("State Unemployment (SUI)", "er.suta"), ("Employer 401(k) Match", "er.k401")]:
        line(lab, t[k])
    y -= 8
    head("NET PAY")
    line("Direct Deposit", t["net"])
    line("Total Net Pay", t["net"], True)
    c.save()
    write_truth(OUT / "04_paychex_style_payroll_journal.truth.json",
                {"provider": "Paychex (recreated payroll journal)", "files": ["04_paychex_style_payroll_journal.pdf"]}, m, expected_bank(m, include_match=True))


# ---------------------------------------------------------------- 4. QuickBooks-style Payroll Summary (XLSX; employees across, Total column last)
def quickbooks():
    m = make_model(404, 4, health=True)
    emps, t = m["employees"], m["totals"]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Payroll Summary"
    ws.append(["Redwood Landscaping LLC"])
    ws.append(["Payroll Summary"])
    ws.append(["December 1-15, 2026"])
    ws.append([])
    ws.append([""] + [e["name"] for e in emps] + ["Total"])

    def add(label, key, neg=False, section=False):
        vals = [e[key] for e in emps] + [t[key]]
        ws.append([label] + [num(-v if neg else v) for v in vals])

    ws.append(["Employee Gross Pay"] + [""] * (len(emps) + 1))
    add("Total Pay", "gross")
    ws.append(["Employee Taxes and Deductions"])
    add("Federal Withholding", "ee.fit", True)
    add("Social Security Employee", "ee.ss", True)
    add("Medicare Employee", "ee.medicare", True)
    add("NJ Income Tax", "ee.sit", True)
    add("401(k) Employee", "ee.k401", True)
    add("Health Insurance", "ee.other.health_insurance", True)
    ws.append(["Net Pay"] + [num(e["net"]) for e in emps] + [num(t["net"])])
    ws.append([])
    ws.append(["Company Taxes and Contributions"])
    add("Social Security Company", "er.ss")
    add("Medicare Company", "er.medicare")
    add("Federal Unemployment", "er.futa")
    add("NJ Unemployment Company", "er.suta")
    add("401(k) Company Match", "er.k401")
    wb.save(OUT / "05_quickbooks_style_payroll_summary.xlsx")
    write_truth(OUT / "05_quickbooks_style_payroll_summary.truth.json",
                {"provider": "QuickBooks Payroll (recreated payroll summary)", "files": ["05_quickbooks_style_payroll_summary.xlsx"]}, m, expected_bank(m, include_match=False))


# ---------------------------------------------------------------- 5. Rippling-style register (XLSX; many columns, hours/rate/taxable wages, zeros, floats)
def rippling():
    m = make_model(505, 8, sdi=True, ett=True, health=True, reimb=True)
    cols = [("Hours", None), ("Hourly Rate", None), ("Gross Wages", "gross"), ("Reimbursements", "reimb"),
            ("Federal Taxable Wages", None), ("Federal Withholding", "ee.fit"), ("OASDI (EE)", "ee.ss"), ("Medicare (EE)", "ee.medicare"),
            ("CA PIT", "ee.sit"), ("CA SDI", "ee.sdi"), ("Employee 401k", "ee.k401"), ("Health Insurance - Pre-tax", "ee.other.health_insurance"),
            ("Net Pay", "net"), ("OASDI (ER)", "er.ss"), ("Medicare (ER)", "er.medicare"), ("FUTA", "er.futa"), ("CA SUI", "er.suta"),
            ("CA ETT", "er.ett"), ("Employer 401k Match", "er.k401")]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Payroll Register"
    ws.append(["Pay run: Regular payroll", "", "Pay date: 2026-12-18"])
    ws.append(["Pay period: 2026-12-01 to 2026-12-15"])
    ws.append([])
    ws.append(["Employee"] + [c[0] for c in cols])
    for i, e in enumerate(m["employees"]):
        gross = e["gross"]
        row = [e["name"]]
        for lab, k in cols:
            if lab == "Hours":
                row.append(80.0)
            elif lab == "Hourly Rate":
                row.append(num(q(gross / 80)))
            elif lab == "Federal Taxable Wages":
                row.append(num(gross - e["ee.other.health_insurance"] - e["ee.k401"]))
            else:
                row.append(num(e[k]))
        ws.append(row)
    tot = ["Total"]
    for lab, k in cols:
        if lab in ("Hours",):
            tot.append(640.0)
        elif lab in ("Hourly Rate",):
            tot.append(None)
        elif lab == "Federal Taxable Wages":
            tot.append(num(sum(e["gross"] - e["ee.other.health_insurance"] - e["ee.k401"] for e in m["employees"])))
        else:
            tot.append(num(m["totals"][k]))
    ws.append(tot)
    wb.save(OUT / "06_rippling_style_payroll_register.xlsx")
    write_truth(OUT / "06_rippling_style_payroll_register.truth.json",
                {"provider": "Rippling (recreated payroll register)", "files": ["06_rippling_style_payroll_register.xlsx"]}, m, expected_bank(m, include_match=False))


if __name__ == "__main__":
    assignment_sample()
    gusto()
    adp()
    paychex()
    quickbooks()
    rippling()
    print("dev set written to", OUT)
