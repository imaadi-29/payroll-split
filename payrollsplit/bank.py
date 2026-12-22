"""Bank transactions: parsing, and working out WHAT a withdrawal pays for.

Matching is arithmetic first, wording second. A withdrawal is only matched to a 'bundle' of
payroll figures when the amounts agree to the cent; the bank description only helps choose
between bundles that tie (and raises a warning when it disagrees with the arithmetic).
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from decimal import Decimal

from . import lexicon as L
from .checks import Analysis
from .extract import Extraction, Item
from .money import ZERO, cents, fmt, parse_money


@dataclass
class BankTxn:
    id: str
    date: str
    description: str
    amount: Decimal          # as given: negative = money leaving the account


def parse_bank_csv(data: bytes) -> list[BankTxn]:
    text = None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text or not text.strip():
        raise ValueError("The bank file is empty.")
    try:
        delim = csv.Sniffer().sniff(text[:2000], delimiters=",;\t|").delimiter
    except csv.Error:
        delim = ","
    rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter=delim) if any(c.strip() for c in r)]
    if not rows:
        raise ValueError("The bank file is empty.")
    hdr = [L.norm(c) for c in rows[0]]
    has_header = any(re.search(r"date|desc|memo|amount|debit|credit|detail|payee", h) for h in hdr)
    di = ni = ai = deb = cre = None
    body = rows
    if has_header:
        body = rows[1:]
        for i, h in enumerate(hdr):
            if di is None and "date" in h:
                di = i
            elif ni is None and re.search(r"desc|memo|detail|payee|name|narrative", h):
                ni = i
            elif ai is None and re.fullmatch(r"(transaction )?amount", h):
                ai = i
            elif deb is None and re.search(r"debit|withdrawal|paid out", h):
                deb = i
            elif cre is None and re.search(r"credit|deposit|paid in", h):
                cre = i
        if ai is None and deb is None:
            for i, h in enumerate(hdr):
                if "amount" in h:
                    ai = i
    else:
        di, ni, ai = 0, 1, 2
    if ni is None or (ai is None and deb is None):
        raise ValueError("Could not find the description and amount columns in the bank file. "
                         "Expected columns like Date, Description, Amount.")
    out: list[BankTxn] = []
    for k, r in enumerate(body, start=1):
        try:
            desc = r[ni]
            date = r[di] if di is not None and di < len(r) else ""
            if ai is not None:
                pm = parse_money(r[ai], allow_int=True)
                amt = pm.value if pm else None
            else:
                d = parse_money(r[deb], allow_int=True) if deb < len(r) and r[deb] else None
                c = parse_money(r[cre], allow_int=True) if cre is not None and cre < len(r) and r[cre] else None
                amt = -abs(d.value) if d else (abs(c.value) if c else None)
        except IndexError:
            continue
        if amt is None:
            continue
        out.append(BankTxn(f"T{k}", date, desc, amt))
    if not out:
        raise ValueError("No transactions with a readable amount were found in the bank file.")
    return out


def hint_kinds(desc: str) -> set[str]:
    d = (desc or "").lower()
    kinds: set[str] = set()
    if re.search(r"tax|\birs\b|eftps|\b941\b|\b940\b|fica|futa|suta|withhold|dept of rev|treas|\bdor\b|\bsui\b|\btx\b", d):
        kinds.add("tax")
    if re.search(r"401|retire|\bira\b|403|pension|guideline|human interest|vanguard|fidelity|principal|empower|ubiquity", d):
        kinds.add("retirement")
    if re.search(r"insur|health|medical|benefit|\bhsa\b|garnish|support|dental|vision", d):
        kinds.add("benefit")
    if "tax" not in kinds and re.search(r"net|direct dep|\bdd\b|payroll|wages|salary|paycheck|\bpay\b", d):
        kinds.add("net")
    return kinds


@dataclass
class Candidate:
    key: str
    kind: str                 # net | tax | retirement | benefit | combination
    name: str
    cids: list[str]
    amount: Decimal
    how: str                  # bundle | combination
    hint_ok: bool = False
    explain: str = ""

    def label(self) -> str:
        return f"{self.name} ({fmt(self.amount)})"


def _items(an: Analysis, ex: Extraction):
    ee_tax = [i for i in an.ee_components if i.group == L.G_EE_TAX or i.cid == "agg.ee_taxes"]
    k401 = [i for i in an.ee_components if i.cid == "ee.k401"]
    other = [i for i in an.ee_components if i.group == L.G_EE_DED and i.cid != "ee.k401" or i.cid in ("agg.ee_other", "agg.ee_total")]
    er_tax = list(an.er_components)
    er_k401 = [i for i in an.er_benefit if i.cid == "er.k401"]
    return ee_tax, k401, other, er_tax, er_k401


def _sum(items: list[Item]) -> Decimal:
    return sum((i.amount for i in items), ZERO)


def find_candidates(ex: Extraction, an: Analysis, txn: BankTxn) -> list[Candidate]:
    target = abs(txn.amount)
    tc = cents(target)
    ee_tax, k401, other, er_tax, er_k401 = _items(an, ex)
    hints = hint_kinds(txn.description)
    cands: list[Candidate] = []
    seen: set[frozenset] = set()

    def add(key, kind, name, items, explain, how="bundle", amount=None):
        if not items:
            return
        cids = [i.cid for i in items]
        amt = amount if amount is not None else _sum(items)
        if cents(amt) != tc or tc == 0:
            return
        fs = frozenset(cids)
        if fs in seen:
            return
        seen.add(fs)
        cands.append(Candidate(key, kind, name, cids, amt, how, kind in hints, explain))

    net = ex.items.get("net")
    if net and net.amount is not None:
        add("net", "net", "Net pay (employees' take-home)", [net],
            "Equals the total net pay in the payroll register.")
    fed_ids = {"ee.fit", "ee.ss", "ee.medicare", "ee.medicare_add", "ee.fica", "er.ss", "er.medicare", "er.futa"}
    state_ids = {"ee.sit", "ee.sdi", "er.suta", "er.ett"}
    add("tax_all", "tax", "All payroll taxes (withheld from employees + employer's own)", ee_tax + er_tax,
        "Equals taxes held back from employees plus the employer's own taxes.")
    add("tax_ee", "tax", "Taxes withheld from employees only", ee_tax, "Equals only the taxes held back from employees.")
    add("tax_er", "tax", "Employer's own taxes only", er_tax, "Equals only the employer's own payroll taxes.")
    add("tax_fed", "tax", "Federal tax deposit (income tax, Social Security, Medicare, FUTA)",
        [i for i in ee_tax + er_tax if i.cid in fed_ids], "Equals the federal taxes only (employee + employer shares).")
    add("tax_fed941", "tax", "Federal 941 deposit (income tax, Social Security, Medicare; no FUTA)",
        [i for i in ee_tax + er_tax if i.cid in fed_ids and i.cid != "er.futa"], "Equals the federal 941-type taxes without FUTA.")
    add("tax_state", "tax", "State taxes", [i for i in ee_tax + er_tax if i.cid in state_ids],
        "Equals the state taxes only (withholding, disability, unemployment).")
    add("k401", "retirement", "401(k) employee contributions", k401,
        "Equals the 401(k) amounts held back from employees.")
    add("k401_match", "retirement", "401(k) employee contributions + employer match", k401 + er_k401,
        "Equals employee 401(k) deferrals plus the employer match.")
    for it in other:
        add("ded_" + it.cid, "benefit", f"{it.display} (held back from employees)", [it], "Equals this deduction's payroll total.")
    if len(other) > 1:
        add("ded_all", "benefit", "All other employee deductions", other, "Equals all other deductions together.")

    if not cands:
        pool = [i for i in ee_tax + er_tax + k401 + er_k401 + other if i.amount and i.amount > 0]
        pool = list({i.cid: i for i in pool}.values())[:24]
        sols = _subset_sums(pool, tc, limit=4)
        for n, sol in enumerate(sols, start=1):
            kinds = {"tax" if (i.group in (L.G_EE_TAX, L.G_ER_TAX) or i.cid.startswith("agg.")) else
                     "retirement" if i.cid in ("ee.k401", "er.k401") else "benefit" for i in sol}
            names = " + ".join(i.display for i in sol)
            cands.append(Candidate(f"combo{n}", "combination", f"Combination: {names}", [i.cid for i in sol], _sum(sol),
                                   "combination", bool(kinds & hints),
                                   "No standard group matched; this combination of figures adds up exactly. Please confirm it is right."))
    cands.sort(key=lambda c: (not c.hint_ok, c.how != "bundle"))
    return cands


def _subset_sums(items: list[Item], target_cents: int, limit: int = 4, node_cap: int = 300000):
    items = sorted(items, key=lambda i: cents(i.amount), reverse=True)
    vals = [cents(i.amount) for i in items]
    suffix = [0] * (len(vals) + 1)
    for k in range(len(vals) - 1, -1, -1):
        suffix[k] = suffix[k + 1] + vals[k]
    sols: list[list[Item]] = []
    nodes = 0

    def rec(k: int, remaining: int, chosen: list[int]):
        nonlocal nodes
        nodes += 1
        if nodes > node_cap or len(sols) >= limit:
            return
        if remaining == 0:
            sols.append([items[j] for j in chosen])
            return
        if k >= len(vals) or remaining < 0 or suffix[k] < remaining:
            return
        rec(k + 1, remaining - vals[k], chosen + [k])
        rec(k + 1, remaining, chosen)

    rec(0, target_cents, [])
    return [s for s in sols if len(s) >= 1]


def describe_mismatch(ex: Extraction, an: Analysis, txn: BankTxn) -> str:
    """Plain-language explanation when nothing adds up to the bank amount."""
    ee_tax, k401, other, er_tax, er_k401 = _items(an, ex)
    parts = []
    net = ex.items.get("net")
    if net and net.amount is not None:
        parts.append(f"net pay {fmt(net.amount)}")
    if ee_tax:
        parts.append(f"employee taxes withheld {fmt(_sum(ee_tax))}")
    if er_tax:
        parts.append(f"employer taxes {fmt(_sum(er_tax))}")
    if ee_tax and er_tax:
        parts.append(f"all taxes {fmt(_sum(ee_tax) + _sum(er_tax))}")
    if k401:
        parts.append(f"401(k) {fmt(_sum(k401))}")
    return (f"The bank amount {fmt(abs(txn.amount))} does not equal any figure or sensible combination of figures in this payroll document. "
            "In this document: " + ("; ".join(parts) if parts else "no usable figures were found") + ". "
            "Possible reasons: the withdrawal belongs to a different pay run, it includes fees or other items, "
            "or a number in the payroll document was read wrongly.")
