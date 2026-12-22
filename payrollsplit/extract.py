"""Layout-agnostic extraction of payroll figures.

No layout, provider name or amount is hard-coded. Two reading modes run over the same grid:

  * column tables  - a header row of concept labels, employee rows, a totals row
                     (typical for registers: Gusto/ADP/Rippling style exports)
  * label/amount   - 'Federal Income Tax ..... 870.00' lines, optionally in sections
                     (typical for summaries / journals: QuickBooks/Paychex style)

Every value keeps where it was read from and how sure we are about the label.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from . import lexicon as L
from .money import ZERO, fmt, is_dash, parse_money
from .readers import Cell, Grid, read_any


# ------------------------------------------------------------------ data model
@dataclass
class Item:
    cid: str
    label: str
    group: str
    side: str | None
    amount: Decimal | None
    source: str
    confidence: str = "high"          # high / medium / low
    note: str = ""
    ctx: str | None = None
    reason: str = ""
    edited: bool = False
    candidates: list[tuple[str, Decimal]] = field(default_factory=list)  # other values seen (source, amount)

    @property
    def display(self) -> str:
        return L.DISPLAY.get(self.cid) or self.label


@dataclass
class Employee:
    name: str
    values: dict[str, Decimal | None]
    source: str


@dataclass
class Extraction:
    filename: str
    items: dict[str, Item] = field(default_factory=dict)
    employees: list[Employee] = field(default_factory=list)
    total_rows: list[tuple[str, dict[str, Decimal | None], str]] = field(default_factory=list)
    section_totals: dict[str, list[tuple[Decimal, str]]] = field(default_factory=dict)
    ignored: list[tuple[str, str, str]] = field(default_factory=list)       # (label, reason, source)
    unrecognised: list[tuple[str, str, str]] = field(default_factory=list)  # (label, amount, source)
    parse_notes: list[tuple[str, str]] = field(default_factory=list)        # (source, note)
    header_lines: list[str] = field(default_factory=list)
    pay_date: str = ""
    pay_period: str = ""
    layout: str = ""
    ocr: bool = False
    # filled by the table reader: cid -> (stated total or None, sum of employees or None)
    column_sums: dict[str, tuple[Decimal | None, Decimal | None]] = field(default_factory=dict)

    def amount(self, cid: str) -> Decimal | None:
        it = self.items.get(cid)
        return it.amount if it else None

    def by_group(self, *groups: str) -> list[Item]:
        return [i for i in self.items.values() if i.group in groups]


# ------------------------------------------------------------------ helpers
def _money_cells(cells: list[Cell], allow_int: bool = False):
    out = []
    for c in cells:
        if not c.text:
            continue
        pm = parse_money(c.text, allow_int=allow_int)
        if pm is not None:
            out.append((c, pm))
    return out


def _dist(a: Cell, b: Cell) -> float:
    if a.x1 >= b.x0 and b.x1 >= a.x0:
        return 0.0
    return min(abs(a.x0 - b.x1), abs(b.x0 - a.x1))


def _nearest(cell: Cell, others: list[Cell]) -> int | None:
    best, best_key = None, None
    for i, o in enumerate(others):
        key = (_dist(cell, o), abs(cell.xc - o.xc))
        if best_key is None or key < best_key:
            best, best_key = i, key
    if best is None:
        return None
    limit = 45.0 if any(c.x1 - c.x0 > 0 for c in others) else 0.0   # PDFs: tolerate drift; grids: exact column
    return best if best_key[0] <= limit else None


def _slug_name(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


# ------------------------------------------------------------------ column tables
@dataclass
class _Col:
    cell: Cell
    match: L.Match


def _group_row(rows: list[list[Cell]], r: int) -> list[Cell]:
    """The row above a header, if (and only if) it looks like a row of group headings
    ('Employee taxes', 'Employer taxes', 'YTD' ...). A report title line must not qualify."""
    if r == 0:
        return []
    prev = [c for c in rows[r - 1] if c.text]
    if not prev or _money_cells(prev, allow_int=True):
        return []
    if any(len(c.text.split()) > 4 for c in prev):
        return []
    hit = any(L.section_of(c.text) or re.search(r"\bytd\b|year to date", L.norm(c.text)) or
              (L.side_cue(L.norm(c.text)) and len(L.norm(c.text).split()) <= 3) for c in prev)
    return prev if hit else []


def _group_side(c: Cell, groups: list[Cell]) -> tuple[str | None, bool]:
    """Side ('ee'/'er') and ytd-flag implied by a group heading sitting above this header cell."""
    cands = [g for g in groups if g.x0 <= c.xc + 0.001]
    if not cands:
        return None, False
    g = max(cands, key=lambda g: g.x0)
    n = L.norm(g.text)
    ytd = bool(re.search(r"\bytd\b|year to date", n))
    sec = L.section_of(g.text)
    side = L.side_of_section(sec)
    if side is None:
        cue = L.side_cue(n)
        side = cue
    return side, ytd


def _try_header(rows: list[list[Cell]], r: int):
    cells = [c for c in rows[r] if c.text]
    if len(cells) < 3 or _money_cells(cells, allow_int=True):
        return None
    groups = _group_row(rows, r)
    cols: list[_Col] = []
    unknown: list[Cell] = []
    for c in cells:
        side, ytd = _group_side(c, groups) if groups else (None, False)
        if ytd:
            continue
        m = L.classify(c.text, default_side="ee", ctx_side=side)
        if m is not None and m.cid:
            cols.append(_Col(c, m))
        else:
            unknown.append(c)
    cids = {c.match.cid for c in cols}
    n = len(cols)
    ok = n >= 3 or (n >= 2 and "gross" in cids and "net" in cids)
    if not ok:
        return None
    # a row of group headings sits directly above the real header: if the next row is itself a label row, this is not the header
    if r + 1 < len(rows):
        nxt = [c for c in rows[r + 1] if c.text]
        if len(nxt) >= 3 and not _money_cells(nxt, allow_int=True):
            labelled = sum(1 for c in nxt if (L.classify(c.text, default_side="ee") or L.Match(None, None, None, "", "")).cid)
            if labelled >= 3:
                return None
    # a header must be followed by rows holding amounts
    seen = 0
    for k in range(r + 1, min(r + 8, len(rows))):
        if len(_money_cells([c for c in rows[k] if c.text], allow_int=True)) >= 2:
            seen += 1
    if seen == 0:
        return None
    return cols, cells


def _read_column_tables(grid: Grid, ex: Extraction, consumed: set[int]) -> None:
    rows = grid.rows
    r = 0
    while r < len(rows):
        hdr = _try_header(rows, r)
        if hdr is None:
            r += 1
            continue
        cols, hdr_cells = hdr
        consumed.add(r)
        if r > 0 and _group_row(rows, r):
            consumed.add(r - 1)
        # drop duplicate concepts inside one table: first wins, warn
        seen_cid: dict[str, _Col] = {}
        usable: list[_Col] = []
        for col in cols:
            if col.match.cid in seen_cid:
                ex.parse_notes.append((grid.src[r], f"Two columns look like '{L.DISPLAY.get(col.match.cid, col.match.cid)}' "
                                       f"('{seen_cid[col.match.cid].cell.text}' and '{col.cell.text}'); used the first."))
                continue
            seen_cid[col.match.cid] = col
            usable.append(col)
        col_cells = [c.cell for c in usable]
        # unmapped header cells holding numbers below are 'unrecognised columns'
        unmapped = [c for c in hdr_cells if c not in col_cells]
        unmapped_hits: dict[int, int] = {id(c): 0 for c in unmapped}
        for c in unmapped:
            m = L.classify(c.text, default_side="ee")
            if m is not None and m.cid is None:
                if not re.fullmatch(r"(employee|employee name|name|emp name|full name|first name|last name|worker|associate|staff|dept|department|ssn|id|emp id)", L.norm(c.text)):
                    ex.ignored.append((c.text, m.ignore_reason, grid.src[r]))
                unmapped_hits.pop(id(c), None)

        i = r + 1
        blanks = 0
        junk = 0
        while i < len(rows):
            cells = [c for c in rows[i] if c.text]
            if not cells:
                blanks += 1
                i += 1
                if blanks > 1:
                    break
                continue
            blanks = 0
            if _try_header(rows, i) is not None:
                break
            numeric = _money_cells(cells, allow_int=True)
            first_text = next((c.text for c in cells if parse_money(c.text, allow_int=True) is None and not is_dash(c.text)), "")
            if not numeric and L.section_of(first_text) and not L.TOTAL_ROW.match(L.norm(first_text)):
                break
            # assign each cell to a header column
            by_col: dict[int, list[Cell]] = {}
            name_cells: list[Cell] = []
            for c in cells:
                # match against ALL header cells so a name or an ignored column cannot be mistaken
                # for the neighbouring amount column
                h_idx = _nearest(c, hdr_cells)
                if h_idx is None or hdr_cells[h_idx] not in col_cells:
                    name_cells.append(c)
                    continue
                by_col.setdefault(col_cells.index(hdr_cells[h_idx]), []).append(c)
            for c in unmapped:
                for cc in cells:
                    if _nearest(cc, [c]) == 0 and (parse_money(cc.text, allow_int=True) is not None) and id(c) in unmapped_hits:
                        unmapped_hits[id(c)] += 1
            vals: dict[str, Decimal | None] = {}
            nvals = 0
            for idx, col in enumerate(usable):
                cs = by_col.get(idx, [])
                num = [(c, parse_money(c.text, allow_int=True)) for c in cs if parse_money(c.text, allow_int=True) is not None]
                dash = [c for c in cs if is_dash(c.text)]
                if len(num) == 1:
                    c, pm = num[0]
                    vals[col.match.cid] = pm.value
                    nvals += 1
                    if pm.note:
                        ex.parse_notes.append((grid.src[i], f"{col.cell.text}: {pm.note}"))
                    if c.value_note:
                        ex.parse_notes.append((grid.src[i], f"{col.cell.text}: {c.value_note}"))
                elif len(num) > 1:
                    vals[col.match.cid] = None
                    ex.parse_notes.append((grid.src[i], f"Could not tell which of {len(num)} numbers belongs under '{col.cell.text}'; left empty."))
                elif dash:
                    vals[col.match.cid] = ZERO
                    nvals += 1
                else:
                    txt = " ".join(c.text for c in cs)
                    vals[col.match.cid] = None
                    if txt:
                        ex.parse_notes.append((grid.src[i], f"'{txt}' under '{col.cell.text}' is not a number; left empty."))
            name_pool = [c for c in name_cells if parse_money(c.text, allow_int=True) is None or not re.fullmatch(r"\d+", c.text)]
            name = _slug_name(name_pool[0].text) if name_pool else (cells[0].text if cells else "")
            nm = L.norm(name)
            if nvals >= 2 and re.search(r"\btotals?\b|sub ?totals?", nm):
                ex.total_rows.append((name, vals, grid.src[i]))
                consumed.add(i)
                junk = 0
            elif nvals >= 2:
                ex.employees.append(Employee(name, vals, grid.src[i]))
                consumed.add(i)
                junk = 0
            else:
                junk += 1
                if junk >= 3:
                    break
            i += 1
        for c in unmapped:
            if unmapped_hits.get(id(c), 0) > 0:
                ex.unrecognised.append((c.text, "(column)", grid.src[r]))
        # store the header's concept definitions for later item building
        for col in usable:
            it = ex.items.get(col.match.cid)
            if it is None:
                ex.items[col.match.cid] = Item(col.match.cid, col.cell.text, col.match.group or "", col.match.side,
                                               None, "", col.match.conf, "", reason=col.match.reason)
        r = i


def _finish_column_items(ex: Extraction) -> None:
    """Turn employee rows + totals rows into one value per concept."""
    pending = [it for it in ex.items.values() if it.amount is None and it.source == ""]
    if not ex.employees and not ex.total_rows:
        for it in pending:
            ex.items.pop(it.cid, None)
        return
    grand = [t for t in ex.total_rows if not L.SUBTOTAL_WORDS.search(L.norm(t[0])) or L.GRAND_WORDS.search(L.norm(t[0]))]
    for it in pending:
        cid = it.cid
        emp_vals = [e.values.get(cid) for e in ex.employees]
        emp_sum = sum((v for v in emp_vals if v is not None), ZERO) if ex.employees else None
        blank_cells = sum(1 for v in emp_vals if v is None)
        tvals = [(t[2], t[1].get(cid)) for t in grand if t[1].get(cid) is not None]
        distinct = {v for _, v in tvals}
        total_val = None
        if len(distinct) == 1:
            total_val = next(iter(distinct))
        ex.column_sums[cid] = (total_val, emp_sum)
        if len(distinct) > 1:
            it.amount, it.confidence = None, "low"
            it.source = "; ".join(s for s, _ in tvals)
            it.candidates = [(s, v) for s, v in tvals]
            it.note = "The document shows more than one total for this column. Pick the right one."
        elif total_val is not None:
            it.amount, it.source = total_val, f"{tvals[0][0]} (totals row)"
        elif ex.employees:
            it.amount = emp_sum
            it.source = f"sum of {len(ex.employees)} employee rows"
            it.confidence = "medium" if it.confidence == "high" else it.confidence
            it.note = (it.note + "; " if it.note else "") + "no totals row found, so we added up the employee rows"
        else:
            ex.items.pop(cid, None)
            continue
        if blank_cells and ex.employees:
            it.note = (it.note + "; " if it.note else "") + f"{blank_cells} blank/unreadable cell(s) in employee rows"


# ------------------------------------------------------------------ label / amount lists
@dataclass
class _Hit:
    match: L.Match
    amount: Decimal
    source: str
    ctx: str | None
    label: str
    note: str
    pref: int           # 1 when it came from a company-total context / total column
    conf: str


def _roles_for_row(texts: list[Cell]) -> list[tuple[Cell, str]]:
    out = []
    if len(texts) < 2:      # a single title cell ('Company Taxes and Contributions') is a section, not a header row
        return out
    for c in texts:
        role = L.header_role(c.text)
        if role:
            out.append((c, role))
    return out


def _pick_amount(money: list[tuple[Cell, object]], region_hdr: list[tuple[Cell, str]]):
    """Choose which number on a row is the current-period amount."""
    if len(money) == 1:
        c, pm = money[0]
        return c, pm, 0, "high", ""
    if region_hdr:
        hdr_cells = [c for c, _ in region_hdr]
        roled = []
        for c, pm in money:
            idx = _nearest(c, hdr_cells)
            role = region_hdr[idx][1] if idx is not None else None
            roled.append((c, pm, role))
        usable = [x for x in roled if x[2] in ("cur", "total")]
        totals = [x for x in usable if x[2] == "total"]
        if totals:
            c, pm, _ = totals[0]
            return c, pm, 1, "high", "used the 'Total' column"
        if len(usable) == 1:
            c, pm, _ = usable[0]
            return c, pm, 0, "high", ""
        if len(usable) > 1:
            c, pm, _ = usable[0]
            return c, pm, 0, "medium", "several current-period columns; used the first"
        rest = [x for x in roled if x[2] not in ("ytd", "skip")]
        if len(rest) == 1:
            c, pm, _ = rest[0]
            return c, pm, 0, "medium", "column type not labelled; skipped YTD/hours/rate columns"
    c, pm = money[0]
    others = ", ".join(fmt(p.value) for _, p in money[1:])
    return c, pm, 0, "medium", f"several numbers on this row; used the first ({fmt(pm.value)}); others: {others}"


def _read_label_lines(grid: Grid, ex: Extraction, consumed: set[int]) -> dict[str, list[_Hit]]:
    hits: dict[str, list[_Hit]] = {}
    ctx: str | None = None
    region_hdr: list[tuple[Cell, str]] = []
    for i, row in enumerate(grid.rows):
        if i in consumed:
            continue
        cells = [c for c in row if c.text]
        if not cells:
            continue
        money = _money_cells(cells, allow_int=False)
        texts = [c for c in cells if parse_money(c.text, allow_int=False) is None]
        if not money:
            first = texts[0].text if texts else ""
            sec = L.section_of(first)
            if sec:
                ctx = sec
            roles = _roles_for_row(texts)
            if roles:
                region_hdr = roles
            continue
        if not texts:
            continue
        label = texts[0].text
        src = grid.src[i]
        nlabel = L.norm(label)
        # prose and dated rows are not line items: a sentence that happens to contain a number, or a bank-statement row
        if grid.kind.startswith("pdf") and ", line '" in src.replace(", scanned line '", ", line '"):
            fx = min(c.x0 for c, _ in money)
            if any(t.x0 > fx and re.search(r"[A-Za-z]{3,}", t.text) for t in texts):
                continue          # words AFTER the amount: a sentence, not a line item
        if len(nlabel.split()) > 8 or re.match(r"^\s*(\d{4}-\d{2}-\d{2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4})\b", label):
            continue
        # a text cell like 'Pay Date' followed by a date is not an amount row; money parser already excludes dates
        c, pm, pref, conf, pick_note = _pick_amount(money, region_hdr)
        amount, note = pm.value, "; ".join(x for x in (pm.note, c.value_note, pick_note) if x)
        if amount < 0 and L.classify(label) and L.classify(label).group not in (L.G_GROSS, L.G_NET):
            amount = -amount
            note = (note + "; " if note else "") + "shown as a negative number; used the absolute amount"

        side_ctx = L.side_of_section(ctx)
        generic_total = bool(L.TOTAL_ROW.match(nlabel)) and len(nlabel.split()) <= 3 and not L.classify(label)
        if generic_total:
            if ctx == "earnings":
                m = L.Match("gross", L.G_GROSS, None, "medium", label, "total of the earnings section")
            elif ctx in ("grand_total",):
                continue
            elif ctx:
                ex.section_totals.setdefault(ctx, []).append((amount, src))
                continue
            else:
                continue
        else:
            m = L.classify(label, default_side=None, ctx_side=side_ctx)
            if m is None and ctx in ("ee_ded", "ee_tax") and len(nlabel.split()) <= 6:
                m = L.Match(f"ee.other.{L.slug(label)}", L.G_EE_DED, "ee", "low", label,
                            "unrecognised line inside a deductions/taxes section")
            if m is None:
                if ctx in ("ee_tax", "ee_ded", "er_tax", "er_ben"):
                    ex.unrecognised.append((label, fmt(amount), src))
                continue
            if m.cid is None:
                ex.ignored.append((label, m.ignore_reason, src))
                continue
        if m.cid.startswith(("ee.", "er.")) and m.side != side_ctx and side_ctx and L.side_cue(nlabel) is None and m.side == "ee" and side_ctx == "er":
            # label with no marker inside an employer section => employer side
            m = L.classify(label, default_side="er", ctx_side="er") or m
        conf_eff = m.conf if m.conf != "high" else conf
        if conf == "medium" and m.conf == "high":
            conf_eff = "medium"
        hits.setdefault(m.cid, []).append(_Hit(m, amount, src, ctx, label, note, 1 if ctx == "grand_total" or pref else 0, conf_eff))
    return hits


def _resolve_hits(hits_all: dict[str, list[_Hit]], ex: Extraction) -> None:
    for cid, hits in hits_all.items():
        distinct = {h.amount for h in hits}
        if len(distinct) == 1:
            h = hits[0]
            amount, conf = h.amount, h.conf
            note = h.note
            if len(hits) > 1:
                note = (note + "; " if note else "") + f"seen {len(hits)} times with the same value"
            cands: list = []
        else:
            preferred = [h for h in hits if h.pref]
            pd = {h.amount for h in preferred}
            if len(pd) == 1:
                h = preferred[0]
                amount, conf, note = h.amount, h.conf, "several values in the document; used the company-total one"
                cands = [(x.source, x.amount) for x in hits]
            else:
                h = hits[0]
                amount, conf = None, "low"
                note = "found with different values in different places; choose the right one"
                cands = [(x.source, x.amount) for x in hits]
        m = h.match
        existing = ex.items.get(cid)
        if existing is None:
            ex.items[cid] = Item(cid, h.label, m.group or "", m.side, amount, h.source, conf, note, h.ctx, reason=m.reason, candidates=cands)
        else:
            if amount is not None and existing.amount is not None and amount == existing.amount:
                existing.note = (existing.note + "; " if existing.note else "") + f"confirmed by a summary line ({h.source})"
            elif amount is not None and existing.amount is not None:
                existing.candidates.append((h.source, amount))
                existing.note = (existing.note + "; " if existing.note else "") + \
                    f"a summary line ({h.source}) shows {fmt(amount)} instead"
                existing.confidence = "low"


# ------------------------------------------------------------------ metadata
def _read_meta(grids: list[Grid], ex: Extraction) -> None:
    from dateutil import parser as dparser

    for g in grids[:1]:
        for row in g.rows[:40]:
            texts = [c.text for c in row if c.text]
            if not texts:
                continue
            joined = " ".join(texts)
            if _money_cells([c for c in row if c.text]) and len(ex.header_lines) >= 3:
                pass
            if len(ex.header_lines) < 6 and not _money_cells([c for c in row if c.text]):
                if len(texts) >= 4:   # a column header row, not a title
                    pass
                else:
                    ex.header_lines.append(joined[:120])
            # "Company: X | Pay period: ... | Pay date: ..." in one line
            m2 = re.search(r"pay date\s*[:\-]?\s*([A-Za-z]{3,9}\.? \d{1,2},? \d{4}|\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2})", joined, re.I)
            if m2 and not ex.pay_date:
                try:
                    ex.pay_date = dparser.parse(m2.group(1)).date().isoformat()
                except (ValueError, OverflowError):
                    pass
            m3 = re.search(r"pay period\s*[:\-]?\s*([^|]*?)(?=\s*[|]|\s+pay date|$)", joined, re.I)
            if m3 and not ex.pay_period:
                ex.pay_period = m3.group(1).strip()[:60]


# ------------------------------------------------------------------ entry points
def extract(grids: list[Grid], filename: str = "") -> Extraction:
    ex = Extraction(filename=filename)
    ex.ocr = any(g.kind.endswith("ocr") for g in grids)
    _read_meta(grids, ex)
    all_hits: dict[str, list[_Hit]] = {}
    for g in grids:
        consumed: set[int] = set()
        _read_column_tables(g, ex, consumed)
        h = _read_label_lines(g, ex, consumed)
        for cid, lst in h.items():
            all_hits.setdefault(cid, []).extend(lst)
    _finish_column_items(ex)
    _resolve_hits(all_hits, ex)
    has_cols = bool(ex.employees or ex.total_rows)
    has_lines = bool(all_hits)
    ex.layout = ("a table with one row per employee" if has_cols and not has_lines else
                 "a list of labelled amounts" if has_lines and not has_cols else
                 "an employee table plus labelled summary lines" if has_cols and has_lines else "not recognised")
    if ex.ocr:
        for it in ex.items.values():
            if it.confidence == "high":
                it.confidence = "medium"
            it.note = (it.note + "; " if it.note else "") + "read from a scan by text recognition; check against the picture"
    for it in ex.items.values():
        if it.amount is not None and it.amount < 0 and it.group not in (L.G_GROSS, L.G_NET):
            it.amount = -it.amount
            it.note = (it.note + "; " if it.note else "") + "shown as a negative number; used the absolute amount"
    return ex


def extract_file(data: bytes, filename: str) -> Extraction:
    return extract(read_any(data, filename), filename)
