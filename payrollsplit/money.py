"""Exact money parsing. Everything is Decimal; floats never touch a payroll number."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CENT = Decimal("0.01")
ZERO = Decimal("0.00")

_DASHES = {"-", "–", "—", "−", "--"}
_EURO = re.compile(r"^-?\(?\d{1,3}(\.\d{3})+,\d{2}\)?$")


def q(d: Decimal) -> Decimal:
    """Round to cents (only used for display / final amounts that were already 2dp)."""
    return d.quantize(CENT, rounding=ROUND_HALF_UP)


def fmt(d: Decimal | None) -> str:
    if d is None:
        return ""
    sign = "-" if d < 0 else ""
    return f"{sign}{abs(q(d)):,.2f}"


def fmt_plain(d: Decimal | None) -> str:
    """Machine-readable amount: no thousands separator, always two decimals (for CSV/JSON/QuickBooks files)."""
    if d is None:
        return ""
    return f"{q(d):.2f}"


def cents(d: Decimal) -> int:
    return int((q(d) * 100).to_integral_value())


def from_cents(c: int) -> Decimal:
    return (Decimal(c) / 100).quantize(CENT)


class ParsedMoney:
    __slots__ = ("value", "note", "had_decimals")

    def __init__(self, value: Decimal, note: str = "", had_decimals: bool = True):
        self.value = value
        self.note = note
        self.had_decimals = had_decimals


def is_dash(text: str) -> bool:
    return text.strip() in _DASHES


def parse_money(text: str, allow_int: bool = False) -> ParsedMoney | None:
    """Parse '$9,700.00', '(870.00)', '-870.00', '870.00-', '1.234,56'.

    Returns None when the text is not a money amount (dates, percentages, IDs, words).
    Integers without decimals are accepted only when allow_int=True because bare
    integers are usually IDs, hours or years in a payroll report.
    """
    if text is None:
        return None
    s = str(text).strip()
    if not s:
        return None
    note = ""
    s = s.replace("\u00a0", " ").replace("−", "-").replace("–", "-")
    if "%" in s or "/" in s or re.search(r"[A-Za-z]{2,}", s):
        # dates (12/18/2026), percentages (6.2%), words
        # allow 'CR'/'DR' suffixes? deliberately not: ambiguous, so we refuse.
        return None
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1]
    s = s.replace("$", "").replace("USD", "").replace(" ", "")
    if s.endswith("-"):
        neg, s = True, s[:-1]
    if s.startswith("-"):
        neg, s = True, s[1:]
    if s.startswith("+"):
        s = s[1:]
    if _EURO.match(("-" if neg else "") + s):
        s = s.replace(".", "").replace(",", ".")
        note = "number written in European format (1.234,56); read as 1234.56"
    elif "," in s:
        # thousands separators must be well-formed: 1,234 or 12,345,678.90
        if not re.match(r"^\d{1,3}(,\d{3})+(\.\d+)?$", s):
            return None
        s = s.replace(",", "")
    if not re.match(r"^\d+(\.\d+)?$|^\.\d+$", s):
        return None
    had_dec = "." in s
    if not had_dec and not allow_int:
        return None
    try:
        v = Decimal(s)
    except InvalidOperation:
        return None
    if had_dec and len(s.split(".")[1]) > 2 and Decimal(s) != q(Decimal(s)):
        note = (note + "; " if note else "") + (
            f"value had more than 2 decimals ({s}); rounded to cents"
        )
        v = q(v)
    if neg:
        v = -v
    return ParsedMoney(v, note, had_dec)


def from_number(v) -> ParsedMoney | None:
    """Convert a spreadsheet cell number (int/float/Decimal) to exact Decimal."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, Decimal):
        d = v
    else:
        d = Decimal(repr(v)) if isinstance(v, float) else Decimal(int(v)) if isinstance(v, int) else None
        if d is None:
            return None
    note = ""
    r = q(d)
    if r != d:
        note = f"cell holds {d} but displays as {r}; used {r}"
    return ParsedMoney(r, note, True)
