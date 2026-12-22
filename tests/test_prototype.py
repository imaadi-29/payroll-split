"""Run with:  python -m pytest -q"""
import csv
import io
import json
import sys
from decimal import Decimal as D
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from payrollsplit import BankTxn, apply_overrides, extract_file, run  # noqa: E402
from payrollsplit import export as exp  # noqa: E402
from payrollsplit import lexicon as L  # noqa: E402
from payrollsplit.money import parse_money  # noqa: E402
import evaluate  # noqa: E402

SAMPLES = ROOT / "samples"
NET = BankTxn("T1", "2026-12-18", "PAYPRO NET PAY", D("-7374.95"))
TAX = BankTxn("T2", "2026-12-18", "PAYPRO TAX", D("-3062.20"))
K401 = BankTxn("T3", "2026-12-22", "RETIRE401 CONTRIBUTION", D("-325.00"))

# Hard-coded from the assignment PDF (page 1 worked example; tax and 401(k) derived from the hint)
EXPECT_NET = {"Wages Expense": D("9700.00"), "Federal Income Tax Payable": D("-870.00"), "Social Security Payable": D("-601.40"),
              "Medicare Payable": D("-140.65"), "State Income Tax Payable": D("-388.00"), "401(k) Payable": D("-325.00")}
EXPECT_TAX = {"Federal Income Tax Payable": D("870.00"), "Social Security Payable": D("601.40"), "Medicare Payable": D("140.65"),
              "State Income Tax Payable": D("388.00"), "Employer Social Security Tax Expense": D("601.40"),
              "Employer Medicare Tax Expense": D("140.65"), "FUTA Tax Expense": D("58.20"), "SUTA Tax Expense": D("261.90")}
EXPECT_401 = {"401(k) Payable": D("325.00")}


# ---------------------------------------------------------------- money
@pytest.mark.parametrize("text,want", [("9,700.00", "9700.00"), ("$1,234.56", "1234.56"), ("(870.00)", "-870.00"), ("-870.00", "-870.00"),
                                       ("870.00-", "-870.00"), ("1.234,56", "1234.56"), ("0.00", "0.00")])
def test_money_parses(text, want):
    assert parse_money(text).value == D(want)


@pytest.mark.parametrize("text", ["12/18/2026", "6.2%", "Priya", "", "1,23", "401(k)", "2026-12-18"])
def test_money_rejects_non_amounts(text):
    assert parse_money(text) is None


def test_bare_integers_are_not_money_by_default():
    assert parse_money("4000") is None
    assert parse_money("4000", allow_int=True).value == D("4000")


# ---------------------------------------------------------------- vocabulary
@pytest.mark.parametrize("label,cid", [
    ("Federal Income Tax", "ee.fit"), ("FWH", "ee.fit"), ("Social Security (Employee)", "ee.ss"), ("Employer Social Security", "er.ss"),
    ("Social Security Company", "er.ss"), ("OASDI (ER)", "er.ss"), ("Medicare Employee", "ee.medicare"), ("FUTA", "er.futa"),
    ("CA SUI", "er.suta"), ("NJ Unemployment Company", "er.suta"), ("CA PIT", "ee.sit"), ("NJ Income Tax", "ee.sit"), ("401(k) Employee", "ee.k401"),
    ("401(k) Match", "er.k401"), ("Employer 401k Match", "er.k401"), ("Gross Pay", "gross"), ("Net Pay", "net"), ("Total Earnings", "gross")])
def test_label_mapping(label, cid):
    assert L.classify(label).cid == cid


@pytest.mark.parametrize("label", ["Federal Taxable Wages", "Reg Hours", "YTD Gross", "Direct Deposit", "Reg Pay"])
def test_labels_that_are_not_payroll_amounts_are_ignored(label):
    assert L.classify(label).cid is None


# ---------------------------------------------------------------- the assignment's own sample, in every format
def by_account(sp):
    out = {}
    for l in sp.lines:
        out[l.account] = out.get(l.account, D(0)) + l.amount
    return out


@pytest.mark.parametrize("fname", ["01_assignment_sample.pdf", "01_assignment_sample.xlsx", "01_assignment_sample.csv"])
def test_assignment_sample_splits(fname):
    ex = extract_file((SAMPLES / "dev" / fname).read_bytes(), fname)
    res = run(ex, [K401, TAX, NET])
    r401, rtax, rnet = res.results
    assert by_account(rnet.split) == EXPECT_NET and rnet.split.total == D("7374.95")
    assert by_account(rtax.split) == EXPECT_TAX and rtax.split.total == D("3062.20")
    assert by_account(r401.split) == EXPECT_401 and r401.split.total == D("325.00")
    assert all(r.status == "VERIFIED" and r.split.balanced for r in res.results)
    assert not res.analysis.blocking


def test_runs_directly_on_the_assignment_pdf():
    """The brief itself: sample tables mixed with prose, a worked-example table and the bank table."""
    recs = evaluate.main(str(SAMPLES / "real"))
    assert recs[0]["values_ok"] == recs[0]["values_total"] and recs[0]["splits_ok"] == 3 and recs[0]["trusted_wrong"] == 0


def test_sample_pay_date_and_period_are_read():
    ex = extract_file((SAMPLES / "dev" / "01_assignment_sample.csv").read_bytes(), "x.csv")
    assert ex.pay_date == "2026-12-18"


# ---------------------------------------------------------------- accuracy on each test set (guards against regressions)
@pytest.mark.parametrize("folder", ["dev", "blind"])
def test_every_value_and_split_exact(folder):
    recs = evaluate.main(str(SAMPLES / folder))
    assert sum(r["false_alarms"] for r in recs) == 0      # correct splits must not be sent to review
    assert sum(r["values_ok"] for r in recs) == sum(r["values_total"] for r in recs)
    assert sum(r["splits_ok"] for r in recs) == sum(r["splits_total"] for r in recs)


def test_scans_never_produce_a_trusted_wrong_split():
    recs = evaluate.main(str(SAMPLES / "scans"))
    assert sum(r["trusted_wrong"] for r in recs) == 0


def test_adversarial_cases_are_flagged():
    import adversarial
    assert adversarial.main() is True


# ---------------------------------------------------------------- user corrections
def test_user_correction_fixes_a_misread_value():
    data = (SAMPLES / "adversarial" / "A1_net_off_by_10_cents.csv").read_bytes()
    ex = extract_file(data, "a1.csv")
    bad = run(ex, [BankTxn("T1", "2026-12-18", "PAYPRO NET PAY", D("-7374.95"))])
    assert bad.analysis.blocking and bad.results[0].status != "VERIFIED"
    # the document says 7,375.05 for net, and James Carter's row is the 10-cent slip; correcting the net total alone
    # is NOT enough because the per-employee check still fails: the tool must keep refusing to call it verified.
    fixed = apply_overrides(ex, {"net": D("7374.95")})
    again = run(fixed, [BankTxn("T1", "2026-12-18", "PAYPRO NET PAY", D("-7374.95"))])
    assert again.results[0].split.balanced
    assert again.results[0].status != "VERIFIED"     # per-employee row still disagrees


def test_correction_of_missing_figure_unblocks():
    ex = extract_file((SAMPLES / "dev" / "01_assignment_sample.csv").read_bytes(), "x.csv")
    ex2 = apply_overrides(ex, {"ee.fit": D("871.00")})          # wrong on purpose
    res = run(ex2, [NET])
    assert res.analysis.blocking and res.results[0].status != "VERIFIED"
    ex3 = apply_overrides(ex2, {"ee.fit": D("870.00")})
    assert run(ex3, [NET]).results[0].status == "VERIFIED"


# ---------------------------------------------------------------- exports
def test_exports_are_balanced_and_parseable():
    ex = extract_file((SAMPLES / "dev" / "01_assignment_sample.csv").read_bytes(), "x.csv")
    res = run(ex, [K401, TAX, NET])
    rows = list(csv.DictReader(io.StringIO(exp.to_csv(res))))
    assert len(rows) == 1 + 8 + 6
    doc = json.loads(exp.to_json(res))
    assert [t["status"] for t in doc["transactions"]] == ["VERIFIED"] * 3
    q = list(csv.DictReader(io.StringIO(exp.to_qbo_journal_csv(res, "Checking"))))
    assert list(q[0].keys()) == ["Journal No.", "Journal Date", "Account Name", "Journal/Description", "Debits", "Credits"]
    by_no = {}
    for r in q:
        d, c = by_no.setdefault(r["Journal No."], [D(0), D(0)])
        by_no[r["Journal No."]][0] += D(r["Debits"] or 0)
        by_no[r["Journal No."]][1] += D(r["Credits"] or 0)
    assert len(by_no) == 3 and all(d == c for d, c in by_no.values())


def test_unbalanced_split_is_not_exported_to_quickbooks():
    ex = extract_file((SAMPLES / "dev" / "01_assignment_sample.csv").read_bytes(), "x.csv")
    res = run(ex, [BankTxn("T1", "2026-12-18", "PAYPRO NET PAY", D("-4000.01"))])
    assert res.results[0].split is None
    assert exp.to_qbo_journal_csv(res).count("\n") == 1      # header only


# ---------------------------------------------------------------- bank handling
def test_bank_csv_formats():
    from payrollsplit import parse_bank_csv
    a = parse_bank_csv(b"Date,Description,Amount\n2026-12-18,PAYPRO TAX,-3062.20\n")
    assert a[0].amount == D("-3062.20")
    b = parse_bank_csv(b"Date,Description,Debit,Credit\n2026-12-18,PAYPRO TAX,3062.20,\n")
    assert b[0].amount == D("-3062.20")
