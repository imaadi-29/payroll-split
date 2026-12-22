"""Exports: CSV, JSON, and a QuickBooks Online journal-entry import file.

Amount convention (same as the assignment): lines are signed so that they SUM to the size of the bank
withdrawal. Positive = expense or clearing a liability, negative = money owed (a liability).
In the QuickBooks journal file a positive line is a Debit, a negative line is a Credit, and the bank
account is credited for the withdrawal, so each journal balances.
"""
from __future__ import annotations

import csv
import io
import json

from .money import fmt_plain as fmt
from .pipeline import Result, TxnResult


def _status_note(tr: TxnResult) -> str:
    return " | ".join(f"{s.upper()}: {m}" for s, m in tr.messages if s in ("warning", "error"))


def to_csv(res: Result, only_ok: bool = False) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["bank_date", "bank_description", "bank_amount", "status", "matched_as", "line_no", "account",
                "amount", "why", "payroll_source", "confidence", "lines_total", "balanced", "notes"])
    for tr in res.results:
        if tr.split is None:
            w.writerow([tr.txn.date, tr.txn.description, fmt(tr.txn.amount), tr.status, "", "", "", "", "", "", "", "", "", _status_note(tr)])
            continue
        for n, l in enumerate(tr.split.lines, start=1):
            w.writerow([tr.txn.date, tr.txn.description, fmt(tr.txn.amount), tr.status, tr.chosen.name, n, l.account,
                        fmt(l.amount), l.why, l.source, l.confidence, fmt(tr.split.total), "yes" if tr.split.balanced else "NO",
                        _status_note(tr)])
    return buf.getvalue()


def to_json(res: Result) -> str:
    ex, an = res.extraction, res.analysis
    doc = {
        "source_document": ex.filename,
        "document_header": ex.header_lines,
        "pay_date": ex.pay_date,
        "layout_detected": ex.layout,
        "extracted_values": [
            {"id": i.cid, "label_in_document": i.label, "read_as": i.display, "amount": fmt(i.amount) if i.amount is not None else None,
             "source": i.source, "confidence": i.confidence, "edited_by_user": i.edited, "note": i.note}
            for i in ex.items.values()
        ],
        "checks": [{"severity": c.severity, "passed": c.ok, "title": c.title, "detail": c.detail} for c in an.checks],
        "transactions": [],
    }
    for tr in res.results:
        t = {
            "bank": {"id": tr.txn.id, "date": tr.txn.date, "description": tr.txn.description, "amount": fmt(tr.txn.amount)},
            "status": tr.status,
            "matched_as": tr.chosen.name if tr.chosen else None,
            "messages": [{"severity": s, "text": m} for s, m in tr.messages],
            "lines": [], "lines_total": None, "balanced": None,
        }
        if tr.split:
            t["lines"] = [{"account": l.account, "amount": fmt(l.amount), "why": l.why, "payroll_source": l.source, "confidence": l.confidence}
                          for l in tr.split.lines]
            t["lines_total"] = fmt(tr.split.total)
            t["balanced"] = tr.split.balanced
        doc["transactions"].append(t)
    return json.dumps(doc, indent=2, ensure_ascii=False)


def to_qbo_journal_csv(res: Result, bank_account: str = "Checking") -> str:
    """CSV with the columns QuickBooks Online's 'Import journal entries' asks for:
    Journal No., Journal Date, Account Name, Journal/Description, Debits, Credits.
    (Account names must already exist in the chart of accounts, and account numbers must be off.)"""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["Journal No.", "Journal Date", "Account Name", "Journal/Description", "Debits", "Credits"])
    for k, tr in enumerate(res.results, start=1):
        if tr.split is None or not tr.split.balanced:
            continue
        no = f"PAYROLL-{tr.txn.date or 'NA'}-{k}"
        desc = tr.txn.description
        for l in tr.split.lines:
            if l.amount > 0:
                w.writerow([no, tr.txn.date, l.account, desc, fmt(l.amount), ""])
            else:
                w.writerow([no, tr.txn.date, l.account, desc, "", fmt(-l.amount)])
        w.writerow([no, tr.txn.date, bank_account, desc, "", fmt(tr.split.bank_amount)])
    return buf.getvalue()
