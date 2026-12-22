"""Reconciliation and cross-checks.

The rule: nothing is accepted because it 'looks right'. Every number has to survive exact arithmetic.
Stated subtotals (e.g. an 'Employee Taxes' column) are only treated as components when that is
what makes gross - deductions = net hold to the cent; otherwise they are used as checks.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from . import lexicon as L
from .extract import Extraction, Item
from .money import ZERO, fmt


@dataclass
class Check:
    id: str
    severity: str            # error | warning | info
    ok: bool
    title: str
    detail: str
    expected: Decimal | None = None
    actual: Decimal | None = None


@dataclass
class Analysis:
    ee_components: list[Item] = field(default_factory=list)
    er_components: list[Item] = field(default_factory=list)   # employer taxes
    er_benefit: list[Item] = field(default_factory=list)      # employer retirement / benefit costs
    notes: list[str] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)

    @property
    def blocking(self) -> list[Check]:
        return [c for c in self.checks if c.severity == "error" and not c.ok]

    @property
    def warnings(self) -> list[Check]:
        return [c for c in self.checks if c.severity == "warning" and not c.ok]

    @property
    def passed(self) -> list[Check]:
        return [c for c in self.checks if c.ok]


def _sum(items: list[Item]) -> Decimal:
    return sum((i.amount for i in items if i.amount is not None), ZERO)


def analyse(ex: Extraction) -> Analysis:
    a = Analysis()
    gross, net = ex.items.get("gross"), ex.items.get("net")
    reimb = ex.items.get("reimb")
    g = gross.amount if gross else None
    n = net.amount if net else None
    r = reimb.amount if (reimb and reimb.amount is not None) else ZERO

    itemised_ee = [i for i in ex.by_group(L.G_EE_TAX, L.G_EE_DED) if i.amount is not None]
    agg_taxes, agg_other, agg_total = (ex.items.get(k) for k in ("agg.ee_taxes", "agg.ee_other", "agg.ee_total"))
    has_tax_items = any(i.group == L.G_EE_TAX for i in itemised_ee)
    has_ded_items = any(i.group == L.G_EE_DED for i in itemised_ee)

    # ---- which items make up the employee deductions? choose the reading that reconciles exactly
    comps = list(itemised_ee)
    used_agg: list[Item] = []
    if g is not None and n is not None:
        target = g + r - n
        if _sum(comps) != target:
            options: list[list[Item]] = []
            if agg_taxes and agg_taxes.amount is not None and not has_tax_items:
                options.append([agg_taxes])
            if agg_other and agg_other.amount is not None and not has_ded_items:
                options.append([agg_other])
            if len(options) == 2:
                options.append(options[0] + options[1])
            if agg_total and agg_total.amount is not None and not comps:
                options.append([agg_total])
            for opt in options:
                if _sum(comps) + _sum(opt) == target:
                    used_agg = opt
                    break
            if used_agg:
                names = ", ".join(f"'{i.label}'" for i in used_agg)
                a.notes.append(f"The itemised deductions alone did not reconcile to net pay; adding the combined figure {names} did, "
                               "so it is used (no per-tax breakdown is available for that part).")
    elif not comps:
        for it in (agg_taxes, agg_other, agg_total):
            if it and it.amount is not None:
                used_agg = [it]
                break
    a.ee_components = comps + used_agg

    # employer side
    er_items = [i for i in ex.by_group(L.G_ER_TAX) if i.amount is not None]
    agg_er = ex.items.get("agg.er_total")
    er_used_agg = False
    if not er_items and agg_er and agg_er.amount is not None:
        er_items = [agg_er]
        er_used_agg = True
        a.notes.append("Only a combined employer-tax total was found (no breakdown by tax); it is used as one line.")
    a.er_components = er_items
    a.er_benefit = [i for i in ex.by_group(L.G_ER_BEN) if i.amount is not None]

    C = a.checks

    # ---- presence
    for it, lab in ((gross, "Gross pay"), (net, "Net pay")):
        if it is None:
            C.append(Check("missing_" + lab.split()[0].lower(), "error", False, f"{lab} was not found",
                           f"We could not find a '{lab}' figure in this document. Without it the split cannot be checked. "
                           f"If the document uses an unusual name for it, type the amount in the table above."))
    for it in ex.items.values():
        if it.amount is None:
            cand = "; ".join(f"{s}: {fmt(v)}" for s, v in it.candidates)
            C.append(Check("unresolved_" + it.cid, "error", False, f"'{it.display}' needs your input",
                           f"{it.note or 'No usable value was read.'} {('Values seen: ' + cand) if cand else ''}".strip()))
    if not a.ee_components and g is not None:
        C.append(Check("no_deductions", "warning", False, "No employee deductions were found",
                       "Gross pay and net pay were found but no taxes or deductions between them. That is unusual. "
                       "Check that the document is a full payroll register."))
    if not a.er_components:
        C.append(Check("no_er", "info", False, "No employer taxes were found",
                       "That is fine for a net-pay or 401(k) split, but a tax withdrawal that includes the employer's own taxes cannot be matched."))

    # ---- identity: gross + reimbursements - deductions = net
    if g is not None and n is not None:
        calc = g + r - _sum(a.ee_components)
        ok = calc == n
        C.append(Check("identity", "error", ok,
                       "Gross pay minus deductions equals net pay" if ok else "Gross pay minus deductions does NOT equal net pay",
                       (f"{fmt(g)}" + (f" + reimbursements {fmt(r)}" if r else "") + f" - deductions {fmt(_sum(a.ee_components))} = {fmt(calc)}; "
                        f"net pay in the document is {fmt(n)}." + ("" if ok else f" Difference: {fmt(calc - n)}. "
                        "A number was probably misread, or a deduction column was not recognised (see 'Things we skipped').")),
                       expected=n, actual=calc))

    # ---- per employee
    comp_cids = [i.cid for i in a.ee_components]
    if ex.employees and "gross" in ex.items and "net" in ex.items and comp_cids:
        bad, checked = [], 0
        for e in ex.employees:
            eg, en = e.values.get("gross"), e.values.get("net")
            if eg is None or en is None:
                continue
            ed = ZERO
            missing = False
            for cid in comp_cids:
                v = e.values.get(cid)
                if v is None:
                    v = ZERO if cid in e.values else None
                if v is None:
                    missing = True
                    break
                ed += v
            if missing:
                continue
            er_ = e.values.get("reimb") or ZERO
            checked += 1
            if eg + er_ - ed != en:
                bad.append(f"{e.name}: {fmt(eg)} - {fmt(ed)} = {fmt(eg + er_ - ed)}, but net pay shows {fmt(en)}")
        if checked:
            C.append(Check("per_employee", "error", not bad,
                           f"Every employee's gross minus deductions equals their net pay ({checked} checked)" if not bad
                           else f"{len(bad)} employee row(s) do not add up",
                           "; ".join(bad) if bad else "Each row reconciles to the cent."))

    # ---- column totals vs sum of employee rows
    mism = []
    for cid, (tot, emp_sum) in ex.column_sums.items():
        it = ex.items.get(cid)
        if it is None or it.amount is None or emp_sum is None or tot is None:
            continue
        if it.amount != emp_sum:
            mism.append(f"{it.display}: totals row shows {fmt(it.amount)}, employee rows add up to {fmt(emp_sum)}")
    if ex.employees and ex.column_sums:
        checked_cols = sum(1 for cid, (t, s) in ex.column_sums.items() if t is not None and s is not None)
        if checked_cols:
            C.append(Check("column_totals", "error", not mism,
                           f"Totals row matches the sum of the employee rows ({checked_cols} columns)" if not mism
                           else "A totals figure does not match the employee rows",
                           "; ".join(mism) if mism else "Every column total equals the sum of the rows above it."))

    # ---- stated subtotals
    tax_sum = _sum([i for i in itemised_ee if i.group == L.G_EE_TAX])
    ded_sum = _sum([i for i in itemised_ee if i.group == L.G_EE_DED])
    if agg_taxes and agg_taxes.amount is not None and agg_taxes not in used_agg and has_tax_items:
        ok = agg_taxes.amount == tax_sum
        C.append(Check("agg_ee_taxes", "error", ok, "Stated 'employee taxes' total matches the individual taxes" if ok else
                       "Stated 'employee taxes' total does not match the individual taxes",
                       f"Stated {fmt(agg_taxes.amount)}; individual employee taxes add up to {fmt(tax_sum)}.", agg_taxes.amount, tax_sum))
    if agg_other and agg_other.amount is not None and agg_other not in used_agg and has_ded_items:
        ok = agg_other.amount in (ded_sum, ded_sum + tax_sum)
        C.append(Check("agg_ee_other", "error", ok, "Stated 'deductions' total matches the individual deductions" if ok else
                       "Stated 'deductions' total does not match the individual deductions",
                       f"Stated {fmt(agg_other.amount)}; individual deductions add up to {fmt(ded_sum)} (or {fmt(ded_sum + tax_sum)} with taxes).",
                       agg_other.amount, ded_sum))
    if agg_total and agg_total.amount is not None and agg_total not in used_agg and a.ee_components:
        s_all = _sum(a.ee_components)
        ok = agg_total.amount in (s_all, ded_sum, tax_sum)
        C.append(Check("agg_ee_total", "error", ok, "Stated 'total deductions' matches" if ok else "Stated 'total deductions' does not match",
                       f"Stated {fmt(agg_total.amount)}; taxes + deductions add up to {fmt(s_all)}.", agg_total.amount, s_all))
    if agg_er and agg_er.amount is not None and not er_used_agg and er_items:
        s_er = _sum(er_items)
        ok = agg_er.amount in (s_er, s_er + _sum(a.er_benefit))
        C.append(Check("agg_er_total", "error", ok, "Stated employer-tax total matches the individual employer taxes" if ok else
                       "Stated employer-tax total does not match the individual employer taxes",
                       f"Stated {fmt(agg_er.amount)}; individual employer taxes add up to {fmt(s_er)}.", agg_er.amount, s_er))
    for ctx, lst in ex.section_totals.items():
        members = [i for i in ex.items.values() if i.ctx == ctx and i.amount is not None and not i.cid.startswith("agg.")]
        if not members:
            continue
        s = _sum(members)
        for tot, src in lst:
            ok = tot == s
            C.append(Check(f"section_{ctx}", "error", ok,
                           "A section total matches its lines" if ok else "A section total does not match its lines",
                           f"{src}: total {fmt(tot)}; the lines above it add up to {fmt(s)}.", tot, s))

    # ---- confidence / provenance
    low = [i for i in ex.items.values() if i.amount is not None and i.confidence == "low"]
    if low:
        C.append(Check("low_conf", "warning", False, "Some labels were hard to interpret",
                       "Please confirm: " + "; ".join(f"'{i.label}' read as {i.display} ({fmt(i.amount)})" for i in low)))
    conflicts = [i for i in ex.items.values() if i.amount is not None and i.candidates]
    for i in conflicts:
        C.append(Check("conflict_" + i.cid, "error", False, f"'{i.display}' appears with different values",
                       f"Used {fmt(i.amount)} ({i.source}) but also saw " + "; ".join(f"{fmt(v)} ({s})" for s, v in i.candidates) + ". Confirm which is right."))
    for i in (gross, net):
        if i and i.amount is not None and i.amount < 0:
            C.append(Check("negative_" + i.cid, "warning", False, f"{i.display} is negative", "A negative gross or net pay usually means a void or correction run. Check the document."))
    if ex.parse_notes:
        C.append(Check("parse_notes", "warning", False, "Some cells needed interpretation",
                       " | ".join(f"{s}: {n}" for s, n in ex.parse_notes[:6]) + (" ..." if len(ex.parse_notes) > 6 else "")))
    if ex.unrecognised:
        C.append(Check("unrecognised", "warning", False, "Amounts we could not classify were skipped",
                       "These lines/columns look like taxes or deductions but were not recognised: " +
                       "; ".join(f"{l} ({amt})" for l, amt, _ in ex.unrecognised[:8]) +
                       ". If they are real deductions, the figures above will not add up. Type them in or tell us what they are."))
    ign = [f"{l} ({why})" for l, why, _ in ex.ignored]
    if ign:
        C.append(Check("ignored", "info", False, "Things we skipped on purpose", "; ".join(dict.fromkeys(ign))))
    for note in a.notes:
        C.append(Check("note", "info", False, "Interpretation note", note))
    return a
