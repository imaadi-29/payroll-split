"""Shared helpers for generating the recreated payroll test documents.

All numbers are computed with Decimal so the ground truth is exact (gross - deductions = net for every employee).
Layouts are RECREATED from public descriptions of each provider's reports, not copied from real exports.
"""
from __future__ import annotations

import json
import random
from decimal import Decimal as D, ROUND_HALF_UP
from pathlib import Path

CENT = D("0.01")


def q(x) -> D:
    return D(x).quantize(CENT, rounding=ROUND_HALF_UP)


NAMES = ["Priya Raman", "James Carter", "Sofia Martinez", "Liam O'Connor", "Aisha Khan", "Noah Williams", "Mei Lin Chen",
         "Carlos Rivera", "Hannah Schmidt", "Omar Haddad", "Grace Okafor", "Ethan Brooks", "Isabella Rossi", "Kenji Tanaka"]


def make_model(seed: int, n: int, *, sdi=False, ett=False, health=True, match=True, reimb=False, dept=False) -> dict:
    rnd = random.Random(seed)
    emps = []
    for k in range(n):
        gross = q(D(rnd.randrange(150000, 950000)) / 100)
        fit = q(gross * D(str(round(rnd.uniform(0.06, 0.16), 3))))
        ss = q(gross * D("0.062"))
        med = q(gross * D("0.0145"))
        sit = q(gross * D(str(round(rnd.uniform(0.02, 0.05), 3))))
        sdi_ = q(gross * D("0.011")) if sdi else D("0.00")
        k401 = q(gross * D(str(rnd.choice([0, 0, 0.03, 0.05, 0.06])))) if True else D("0.00")
        hl = D(rnd.choice([0, 85, 120, 150])) if health else D("0")
        hl = q(hl)
        rb = q(D(rnd.choice([0, 0, 25, 48.5]))) if reimb else D("0.00")
        net = gross - fit - ss - med - sit - sdi_ - k401 - hl + rb
        e = {"name": NAMES[k % len(NAMES)], "gross": gross, "ee.fit": fit, "ee.ss": ss, "ee.medicare": med, "ee.sit": sit,
             "ee.k401": k401, "net": q(net), "reimb": rb,
             "er.ss": ss, "er.medicare": med, "er.futa": q(gross * D("0.006")), "er.suta": q(gross * D("0.034")),
             "er.k401": q(min(k401, gross * D("0.03"))) if match else D("0.00"),
             "dept": ("Kitchen" if k % 2 == 0 else "Front of house") if dept else ""}
        if sdi:
            e["ee.sdi"] = sdi_
        if ett:
            e["er.ett"] = q(gross * D("0.001"))
        if health:
            e["ee.other.health_insurance"] = hl
        emps.append(e)
    keys = [k for k in emps[0] if k not in ("name", "dept")]
    tot = {k: sum((e[k] for e in emps), D("0.00")) for k in keys}
    return {"employees": emps, "totals": tot}


def expected_values(model: dict) -> dict[str, str]:
    t = model["totals"]
    return {k: f"{v:.2f}" for k, v in t.items() if k != "reimb" or v}


def expected_bank(model: dict, *, include_match=False, date="2026-12-18", fed_state_split=False) -> list[dict]:
    t = model["totals"]
    ee_tax = sum((t.get(k, D(0)) for k in ("ee.fit", "ee.ss", "ee.medicare", "ee.sit", "ee.sdi")), D(0))
    er_tax = sum((t.get(k, D(0)) for k in ("er.ss", "er.medicare", "er.futa", "er.suta", "er.ett")), D(0))
    out = [
        {"date": date, "description": "PAYROLL NET PAY", "amount": f"{-t['net']:.2f}", "kind": "net"},
        {"date": date, "description": "PAYROLL TAX IMPOUND", "amount": f"{-(ee_tax + er_tax):.2f}", "kind": "tax_all"},
    ]
    if t["ee.k401"]:
        amt = t["ee.k401"] + (t["er.k401"] if include_match else D(0))
        out.append({"date": "2026-12-22", "description": "401K CONTRIBUTION", "amount": f"{-amt:.2f}",
                    "kind": "k401_match" if include_match else "k401"})
    return out


def write_truth(path: Path, meta: dict, model: dict, bank: list[dict], extra: dict | None = None, exclude: tuple = ()):
    """exclude: figures that exist in the model but are NOT printed in this particular document."""
    ev = {k: v for k, v in expected_values(model).items() if k not in exclude and k not in ("reg", "ot")}
    doc = {**meta, "expected_values": ev, "bank": bank}
    if extra:
        doc.update(extra)
    path.write_text(json.dumps(doc, indent=2))


def money(x: D, style: str = "plain") -> str:
    if style == "plain":
        return f"{x:,.2f}"
    if style == "usd":
        return f"${x:,.2f}"
    if style == "paren":
        return f"({abs(x):,.2f})" if x < 0 else f"{x:,.2f}"
    if style == "raw":
        return f"{x:.2f}"
    return f"{x:,.2f}"
