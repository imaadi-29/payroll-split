"""Glue: payroll document + bank withdrawals -> verified splits."""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from decimal import Decimal

from dateutil import parser as dparser

from . import lexicon as L
from .bank import BankTxn, Candidate, describe_mismatch, find_candidates, hint_kinds
from .checks import Analysis, analyse
from .extract import Extraction, Item, extract_file
from .money import fmt
from .split import Split, build_split


@dataclass
class TxnResult:
    txn: BankTxn
    candidates: list[Candidate] = field(default_factory=list)
    chosen: Candidate | None = None
    split: Split | None = None
    status: str = "FAILED"             # VERIFIED | REVIEW | FAILED
    messages: list[tuple[str, str]] = field(default_factory=list)   # (severity, text)


@dataclass
class Result:
    extraction: Extraction
    analysis: Analysis
    results: list[TxnResult]
    coverage: list[dict]


def group_for_cid(cid: str) -> str:
    if cid in ("gross", "net", "reimb"):
        return cid
    if cid.startswith("ee."):
        return L.G_EE_DED if cid.startswith(("ee.k401", "ee.other")) else L.G_EE_TAX
    if cid.startswith("er."):
        return L.G_ER_BEN if cid.startswith(("er.k401", "er.benefit")) else L.G_ER_TAX
    return L.G_AGG


def apply_overrides(ex: Extraction, overrides: dict[str, Decimal | None]) -> Extraction:
    """Return a copy of the extraction with the user's corrections applied."""
    ex2 = copy.deepcopy(ex)
    for cid, val in overrides.items():
        it = ex2.items.get(cid)
        if it is None:
            if val is None:
                continue
            it = Item(cid, L.DISPLAY.get(cid, cid), group_for_cid(cid), None, None, "entered by you", "high")
            ex2.items[cid] = it
        if val is None:
            continue
        if it.amount != val:
            was = fmt(it.amount) if it.amount is not None else "empty"
            it.note = (it.note + "; " if it.note else "") + f"edited by you (was {was})"
            it.amount, it.edited, it.confidence = val, True, "high"
            it.candidates = []
            if it.source and not it.source.startswith("entered"):
                it.source = it.source + " > edited"
    return ex2


def _days_apart(a: str, b: str) -> int | None:
    try:
        return abs((dparser.parse(a).date() - dparser.parse(b).date()).days)
    except (ValueError, OverflowError, TypeError):
        return None


def process_txn(ex: Extraction, an: Analysis, txn: BankTxn, selected: str | None = None,
                mapping: dict[str, str] | None = None, merge: bool = False) -> TxnResult:
    tr = TxnResult(txn=txn)
    msgs = tr.messages
    review = False
    if txn.amount > 0:
        msgs.append(("warning", "This amount is positive (money coming in). Payroll withdrawals are normally negative. "
                                "We treated it as a withdrawal of the same size - check that this is right."))
        review = True
    if txn.amount == 0:
        msgs.append(("error", "The bank amount is zero, so there is nothing to split."))
        return tr
    cands = find_candidates(ex, an, txn)
    tr.candidates = cands
    if not cands:
        msgs.append(("error", describe_mismatch(ex, an, txn)))
        return tr

    chosen = None
    if selected:
        chosen = next((c for c in cands if c.key == selected), None)
    if chosen is None:
        hinted = [c for c in cands if c.hint_ok]
        if len(cands) == 1:
            chosen = cands[0]
        elif len(hinted) == 1:
            chosen = hinted[0]
            msgs.append(("info", f"The amount fits {len(cands)} different groups of figures; the bank description "
                                 f"('{txn.description}') points to '{chosen.name}'."))
        else:
            chosen = cands[0]
            msgs.append(("warning", f"The amount fits {len(cands)} different groups of figures and the description does not settle it. "
                                    "Please choose the right one below."))
            review = True
    tr.chosen = chosen
    hints = hint_kinds(txn.description)
    if chosen.how == "combination":
        msgs.append(("warning", "The amount matched only as a combination of figures, not a standard group. Confirm it before using it."))
        review = True
    elif hints and chosen.kind not in hints:
        msgs.append(("warning", f"The bank description ('{txn.description}') suggests a different kind of payment than the amount matched "
                                f"('{chosen.name}'). The amount matches exactly, but double-check."))
        review = True
    elif not hints:
        msgs.append(("info", "The bank description gave no clue about the payment type; the match rests on the amount alone."))
    if ex.pay_date and txn.date:
        d = _days_apart(ex.pay_date, txn.date)
        if d is not None and d > 31:
            msgs.append(("warning", f"The bank date ({txn.date}) is {d} days from the pay date in the document ({ex.pay_date}). Is this the right pay run?"))
            review = True

    sp = build_split(ex, an, chosen, txn, mapping, merge)
    tr.split = sp
    if not sp.balanced:
        msgs.append(("error", f"The lines add up to {fmt(sp.total)} but the bank amount is {fmt(sp.bank_amount)} "
                              f"(difference {fmt(sp.difference)}). The split cannot be trusted. See the checks on the payroll figures."))
        review = True
    if an.blocking:
        msgs.append(("error", "The payroll figures failed " + str(len(an.blocking)) + " check(s) (listed under 'Do the numbers add up?' above). "
                              "This split is shown for review only; correct the figures first (see the checks above)."))
        review = True
    if ex.ocr:
        msgs.append(("warning", "This document was read from a scan or photo using text recognition, which can misread digits. "
                                "Every figure must be checked against the original before this split is used."))
        review = True
    if ex.unrecognised:
        names = ", ".join(f"'{l}'" for l, _, _ in ex.unrecognised[:5])
        msgs.append(("warning", f"The document has amounts we could not classify and left out: {names}. The split may be incomplete; "
                                "check what they are before relying on it."))
        review = True
    low = [l for l in sp.lines if l.confidence == "low"]
    if low:
        msgs.append(("warning", "Some lines rest on labels we were not sure about: " + ", ".join(l.account for l in low)))
        review = True
    tr.status = "REVIEW" if review else "VERIFIED"
    return tr


def build_coverage(ex: Extraction, an: Analysis, results: list[TxnResult]) -> list[dict]:
    paid: dict[str, str] = {}
    net_by = None
    for tr in results:
        if tr.chosen is None:
            continue
        tag = f"{tr.txn.date} {tr.txn.description}".strip()
        if tr.chosen.key == "net":
            net_by = tag
        for cid in tr.chosen.cids:
            if cid != "net":
                paid.setdefault(cid, tag)
    rows = []
    net = ex.items.get("net")
    if net and net.amount is not None:
        rows.append({"part": "Net pay to employees", "amount": net.amount, "settled_by": net_by or "not among the withdrawals provided"})
    for it in an.ee_components:
        rows.append({"part": f"Held back from employees: {it.display}", "amount": it.amount,
                     "settled_by": paid.get(it.cid, "not among the withdrawals provided (still owed)")})
    for it in an.er_components + an.er_benefit:
        rows.append({"part": f"Employer cost: {it.display}", "amount": it.amount,
                     "settled_by": paid.get(it.cid, "not among the withdrawals provided")})
    return rows


def run(ex: Extraction, txns: list[BankTxn], selections: dict[str, str] | None = None,
        mapping: dict[str, str] | None = None, merge: bool = False) -> Result:
    an = analyse(ex)
    selections = selections or {}
    results = [process_txn(ex, an, t, selections.get(t.id), mapping, merge) for t in txns]
    return Result(ex, an, results, build_coverage(ex, an, results))


def run_files(payroll_bytes: bytes, payroll_name: str, txns: list[BankTxn], **kw) -> Result:
    ex = extract_file(payroll_bytes, payroll_name)
    return run(ex, txns, **kw)
