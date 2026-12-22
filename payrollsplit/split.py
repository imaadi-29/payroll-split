"""Build the accounting lines for one bank withdrawal, and prove they add up."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from . import lexicon as L
from .bank import BankTxn, Candidate
from .checks import Analysis
from .extract import Extraction, Item
from .money import ZERO, cents, fmt

DEFAULT_ACCOUNTS = {
    "gross": "Wages Expense",
    "reimb": "Employee Reimbursements",
    "ee.fit": "Federal Income Tax Payable",
    "ee.ss": "Social Security Payable",
    "ee.medicare": "Medicare Payable",
    "ee.medicare_add": "Medicare Payable",
    "ee.fica": "FICA Payable",
    "ee.sit": "State Income Tax Payable",
    "ee.sdi": "State Disability Insurance Payable",
    "ee.local": "Local Income Tax Payable",
    "ee.k401": "401(k) Payable",
    "er.ss": "Employer Social Security Tax Expense",
    "er.medicare": "Employer Medicare Tax Expense",
    "er.futa": "FUTA Tax Expense",
    "er.suta": "SUTA Tax Expense",
    "er.ett": "Employment Training Tax Expense",
    "er.k401": "Employer 401(k) Match Expense",
    "agg.ee_taxes": "Payroll Taxes Withheld Payable (combined)",
    "agg.ee_other": "Employee Deductions Payable (combined)",
    "agg.ee_total": "Employee Deductions Payable (combined)",
    "agg.er_total": "Employer Payroll Tax Expense (combined)",
}


def account_for(item: Item, mapping: dict[str, str] | None = None) -> str:
    mapping = mapping or {}
    if item.cid in mapping and mapping[item.cid]:
        return mapping[item.cid]
    if item.cid in DEFAULT_ACCOUNTS:
        return DEFAULT_ACCOUNTS[item.cid]
    name = item.label.strip().title() if item.label else item.cid
    if item.cid.startswith("ee.other."):
        return f"{name} Payable"
    if item.cid.startswith("er."):
        return f"Employer {name} Expense"
    return name


@dataclass
class Line:
    account: str
    amount: Decimal
    why: str
    cid: str
    source: str
    confidence: str

    @property
    def side(self) -> str:
        return "debit" if self.amount > 0 else "credit"


@dataclass
class Split:
    txn_id: str
    kind: str
    name: str
    lines: list[Line] = field(default_factory=list)
    bank_amount: Decimal = ZERO       # absolute value of the withdrawal

    @property
    def total(self) -> Decimal:
        return sum((l.amount for l in self.lines), ZERO)

    @property
    def balanced(self) -> bool:
        return cents(self.total) == cents(self.bank_amount)

    @property
    def difference(self) -> Decimal:
        return self.total - self.bank_amount


_RANK = {"high": 0, "medium": 1, "low": 2}


def _worse(a: str, b: str) -> str:
    return a if _RANK[a] >= _RANK[b] else b


def _tax_name(it: Item) -> str:
    return L.DISPLAY.get(it.cid, it.label).replace(" (employee)", "").replace(" (employer)", "")


def _agency(it: Item) -> str:
    return {"ee.fit": "the IRS", "ee.ss": "the IRS", "ee.medicare": "the IRS", "ee.medicare_add": "the IRS", "ee.fica": "the IRS",
            "ee.sit": "the state", "ee.sdi": "the state", "ee.local": "the local tax office", "ee.k401": "the 401(k) provider"
            }.get(it.cid, "the provider")


def _why_net(it: Item) -> str:
    if it.cid == "gross":
        return "Total gross pay earned by all employees. This is what the company owes in wages, so it is the expense."
    if it.cid == "reimb":
        return "Expense reimbursements paid out to employees together with their pay."
    if it.cid.startswith("agg."):
        return "Combined amount held back from employees (the document gives no breakdown). Recorded as owed, so negative."
    return (f"Held back from employees' pay for {_tax_name(it) if it.group == L.G_EE_TAX else it.display}. "
            f"The company still has to pay it to {_agency(it)} later, so it is recorded as money owed (negative).")


def _why_payment(it: Item) -> str:
    if it.group == L.G_EE_TAX or it.cid == "agg.ee_taxes":
        return (f"Pays the {_tax_name(it)} that was held back from employees. This clears the amount owed that was recorded "
                "when net pay was processed (positive amount).")
    if it.cid == "ee.k401":
        return "Sends the 401(k) contributions held back from employees to the retirement provider. Clears 401(k) Payable."
    if it.group == L.G_EE_DED or it.cid.startswith("agg.ee"):
        return f"Pays the {it.display} held back from employees. Clears the matching amount owed."
    if it.cid == "er.k401":
        return "The employer's own matching contribution. It is a company cost, so it is an expense."
    if it.group == L.G_ER_TAX or it.cid == "agg.er_total":
        return f"The employer's own {_tax_name(it)}. It is not taken from employees: it is a company cost, so it is an expense."
    return "Part of this payment."


def build_split(ex: Extraction, an: Analysis, cand: Candidate, txn: BankTxn,
                mapping: dict[str, str] | None = None, merge: bool = False) -> Split:
    sp = Split(txn.id, cand.kind, cand.name, bank_amount=abs(txn.amount))
    mapping = mapping or {}

    def add(it: Item, amount: Decimal, why: str):
        sp.lines.append(Line(account_for(it, mapping), amount, why, it.cid, it.source, it.confidence))

    if cand.kind == "net" and cand.key == "net":
        g, r = ex.items.get("gross"), ex.items.get("reimb")
        if g and g.amount is not None:
            add(g, g.amount, _why_net(g))
        if r and r.amount:
            add(r, r.amount, _why_net(r))
        for it in an.ee_components:
            add(it, -it.amount, _why_net(it))
    else:
        by_cid = {i.cid: i for i in list(an.ee_components) + list(an.er_components) + list(an.er_benefit)}
        for cid in cand.cids:
            it = by_cid.get(cid)
            if it is not None and it.amount is not None:
                add(it, it.amount, _why_payment(it))
    if merge:
        merged: dict[str, Line] = {}
        for l in sp.lines:
            if l.account in merged:
                m = merged[l.account]
                merged[l.account] = Line(m.account, m.amount + l.amount, m.why + " + " + l.why, m.cid + "+" + l.cid, m.source, _worse(m.confidence, l.confidence))
            else:
                merged[l.account] = l
        sp.lines = list(merged.values())
    return sp
