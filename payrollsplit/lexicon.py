"""Label vocabulary: turns whatever a provider calls a column/row into a payroll concept.

Nothing here is tied to a provider or a layout. It is a list of synonyms, plus rules for
telling the employee's share of a tax from the employer's share.

Concept ids
  gross, net, reimb
  ee.fit  ee.ss  ee.medicare  ee.medicare_add  ee.fica  ee.sit  ee.sdi  ee.local   (employee taxes)
  ee.k401  ee.other.<slug>                                                        (employee deductions)
  er.ss  er.medicare  er.futa  er.suta  er.ett  er.other.<slug>                   (employer taxes)
  er.k401  er.benefit.<slug>                                                      (employer benefit costs)
  agg.ee_taxes  agg.ee_total  agg.ee_other  agg.er_total                          (stated subtotals)
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# groups
G_GROSS, G_NET, G_REIMB = "gross", "net", "reimb"
G_EE_TAX, G_EE_DED, G_ER_TAX, G_ER_BEN = "ee_tax", "ee_ded", "er_tax", "er_ben"
G_AGG = "agg"

EE_TAX_CIDS = ["ee.fit", "ee.ss", "ee.medicare", "ee.medicare_add", "ee.fica", "ee.sit", "ee.sdi", "ee.local"]
ER_TAX_CIDS = ["er.ss", "er.medicare", "er.futa", "er.suta", "er.ett"]

DISPLAY = {
    "gross": "Gross pay",
    "net": "Net pay",
    "reimb": "Reimbursements",
    "ee.fit": "Federal income tax (employee)",
    "ee.ss": "Social Security (employee)",
    "ee.medicare": "Medicare (employee)",
    "ee.medicare_add": "Additional Medicare (employee)",
    "ee.fica": "FICA, combined (employee)",
    "ee.sit": "State income tax (employee)",
    "ee.sdi": "State disability insurance (employee)",
    "ee.local": "Local income tax (employee)",
    "ee.k401": "401(k) / retirement (employee)",
    "er.ss": "Social Security (employer)",
    "er.medicare": "Medicare (employer)",
    "er.futa": "Federal unemployment, FUTA (employer)",
    "er.suta": "State unemployment, SUTA (employer)",
    "er.ett": "Employment training tax (employer)",
    "er.k401": "401(k) match (employer)",
    "agg.ee_taxes": "Employee taxes, stated total",
    "agg.ee_total": "Total deductions, stated total",
    "agg.ee_other": "Other employee deductions, combined",
    "agg.er_total": "Employer taxes, stated total",
}


def norm(s: str) -> str:
    s = (s or "").lower().replace("&", " and ")
    s = re.sub(r"401\s*\(?\s*k\s*\)?", "401k", s)
    s = re.sub(r"403\s*\(?\s*b\s*\)?", "403b", s)
    s = re.sub(r"w\s*/\s*h", "wh", s)
    s = re.sub(r"[^a-z0-9% ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", norm(s)).strip("_") or "item"


@dataclass
class Match:
    cid: str | None          # None => deliberately ignored
    group: str | None
    side: str | None         # 'ee' / 'er' / None
    conf: str                # high / medium / low
    label: str
    reason: str = ""
    ignore_reason: str = ""


_ER_TOK = {"employer", "er", "company", "employers", "empr"}
_EE_TOK = {"employee", "ee", "employees"}

# things that look like a tax label but are a wage base, hours, rate...
_NOT_AN_AMOUNT = re.compile(
    r"\b(wages?|taxable|subject|basis|excess|limit|hours?|hrs|rate|units|ytd|year|qtd|mtd|cumulative|percent|pct)\b"
)
_NON_MONEY_COLS = re.compile(
    r"^(hours?|hrs|reg hours|ot hours|rate|pay rate|id|emp id|employee id|employee number|emp no|ssn|dept|department|"
    r"name|employee name|emp name|employee|first name|last name|full name|worker|associate|staff|"
    r"check|check number|check no|pay type|pay method|status|location|division|units)$"
)


def side_cue(n: str) -> str | None:
    toks = set(n.split())
    er, ee = bool(toks & _ER_TOK), bool(toks & _EE_TOK)
    if er and not ee:
        return "er"
    if ee and not er:
        return "ee"
    return None


_STATE_NAMES = ("alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|"
                "kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|"
                "new jersey|new mexico|new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|"
                "south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming")
# two-letter codes, minus the ones that are also common words / payroll abbreviations (in, or, hi, me, al, as, de)
_STATE_CODES = ("ak|az|ar|ca|co|ct|fl|ga|id|il|ia|ks|ky|la|md|ma|mi|mn|ms|mo|mt|ne|nv|nh|nj|nm|ny|nc|nd|oh|ok|pa|ri|sc|sd|tn|tx|ut|vt|va|wa|wv|wi|wy|dc")
_ST = rf"(?:{_STATE_NAMES}|{_STATE_CODES})"

# (regex on normalised label, builder)  - order matters: most specific first
_RULES: list[tuple[str, str, str, str | None]] = [
    # cid, group, regex, forced side
    ("er.futa", G_ER_TAX, r"\bfuta\b|federal unemployment|fed unemployment|\bfut\b", "er"),
    ("er.ett", G_ER_TAX, r"\bett\b|employment training", "er"),
    ("er.suta", G_ER_TAX, rf"\bsuta\b|\bsui\b|\bsut\b|state unemployment|unemployment|\bui\b|\b{_ST} (ui|sui)\b", "er"),
    ("ee.sdi", G_EE_TAX, r"\bsdi\b|state disability|\bsti\b|\bvdi\b|\bfli\b|family leave|\btdi\b|\bdbl\b|\bpfl\b|\bpfml\b|paid family", None),
    ("ee.medicare_add", G_EE_TAX, r"add(itional|l)?\.? medicare|medicare add", None),
    ("ee.medicare", G_EE_TAX, r"medicare|\bmed\b|\bmedi\b", None),
    ("ee.ss", G_EE_TAX, r"social security|soc sec|\bsocsec\b|\bss\b|oasdi|\bss tax\b", None),
    ("ee.fica", G_EE_TAX, r"\bfica\b", None),
    ("ee.fit", G_EE_TAX, r"\bfit\b|\bfwt\b|\bfwh\b|\bfedwh\b|\bfed\b|federal", "ee"),
    ("ee.sit", G_EE_TAX, rf"\bstate\b|\bsit\b|\bpit\b|\bsws\b|\bswh\b|\bstwh\b|\bst wh\b|\bst tax\b|\bst inc\b|\b{_ST} (income tax|income|withholding|wh|tax|tax withheld)\b|\b{_ST} (state )?(income )?(tax|withholding)\b|^income tax$", "ee"),
    ("ee.local", G_EE_TAX, r"\blocal\b|\bcity\b|\bcounty\b|\bnyc\b|\bwcc\b|occupational|\blst\b|municipal|school district", "ee"),
    ("ee.k401", G_EE_DED, r"401k|403b|\bira\b|retirement|\broth\b|\bsimple\b|pension", None),
]

_OTHER_DED = re.compile(
    r"health|medical|dental|vision|insurance|\bhsa\b|\bfsa\b|garnish|child support|support order|loan|union|dues|\blife\b|"
    r"parking|commuter|transit|benefit|premium|charit|uniform|advance|levy|\bdeduction|\bcobra\b|\bstd\b|\bltd\b"
)

_AGG_EE_TOTAL = re.compile(r"^total (employee )?(deductions|withholdings)( and taxes)?$|^(deductions|withholdings) total$|^total (taxes and deductions|deductions and taxes)$")
_AGG_EE_TAXES = re.compile(r"^(total )?(employee |ee )?(taxes|tax withholdings?|taxes withheld|tax withheld)( total| withheld)?$|^total taxes$")
_AGG_EE_OTHER = re.compile(r"^(employee |ee )?(other |benefit |post ?tax |pre ?tax |voluntary )?deductions$")
_AGG_ER_TOTAL = re.compile(r"^(total )?(employer|er|company) (taxes|tax total|liabilit(y|ies)|taxes total|payroll taxes)( total)?$|^total (employer|er|company) (taxes|liabilit(y|ies))$|^(employer|company|er) tax(es)?$")

_GROSS = re.compile(r"\bgross\b|^total (earnings|wages|pay)$|^(total )?earnings$|^total compensation$")
_NET = re.compile(r"\bnet\b|take home|takehome")
_REIMB = re.compile(r"reimburse")

# generic "Total" row labels
TOTAL_ROW = re.compile(r"^(grand |company |report |payroll |all employees? |final )?totals?\b")
SUBTOTAL_WORDS = re.compile(r"sub ?totals?|department|dept|division|location|page")
GRAND_WORDS = re.compile(r"grand|company|report|all employees?|final|payroll total|totals for")


def classify(label: str, default_side: str | None = None, ctx_side: str | None = None) -> Match | None:
    """Map one label to a concept. Returns None when it is not recognised."""
    raw = label or ""
    n = norm(raw)
    if not n:
        return None
    if _NON_MONEY_COLS.match(n):
        return Match(None, None, None, "high", raw, ignore_reason="not an amount (hours / rate / ID)")

    if re.fullmatch(r"(direct deposit|paper check|check|checks|paycard|pay card|manual check|total direct deposit|total checks)", n):
        return Match(None, None, None, "high", raw, ignore_reason="how net pay was delivered (a breakdown of net pay, not a separate amount)")
    if re.fullmatch(r"(reg|regular|overtime|ot|double ?time|dt|bonus|commission|commissions|salary|salaries|hourly|tips|tip|holiday|pto|vacation|sick|"
                    r"per diem|stipend|severance|retro|shift diff\w*)( pay| wages| earnings| hours| amount)?", n):
        return Match(None, None, None, "high", raw, ignore_reason="part of gross pay (earnings breakdown); gross pay is read from its own total")
    cue = side_cue(n)
    n_nocue = " ".join(t for t in n.split() if t not in _ER_TOK | _EE_TOK)

    # headline figures
    if _NET.search(n) and not re.search(r"\b(taxable|tax|liabilit\w*|wages? subject)\b", n):
        return Match("net", G_NET, None, "high", raw, "label says net")
    if _REIMB.search(n):
        return Match("reimb", G_REIMB, None, "medium", raw, "reimbursement (non-wage pay)")
    if _GROSS.search(n_nocue) and not _NOT_AN_AMOUNT.search(re.sub(r"gross (wages?|pay|earnings)", "gross", n_nocue)):
        return Match("gross", G_GROSS, None, "high", raw, "label says gross / total earnings")

    # stated subtotals
    if _AGG_ER_TOTAL.match(n):
        return Match("agg.er_total", G_AGG, "er", "high", raw, "stated employer tax total")
    if _AGG_EE_TOTAL.match(n_nocue):
        return Match("agg.ee_total", G_AGG, "ee", "high", raw, "stated total deductions")
    if _AGG_EE_TAXES.match(n_nocue) and cue != "er":
        return Match("agg.ee_taxes", G_AGG, "ee", "high", raw, "stated employee tax total")
    if _AGG_EE_OTHER.match(n_nocue) and cue != "er":
        return Match("agg.ee_other", G_AGG, "ee", "medium", raw, "combined other deductions")

    if _NOT_AN_AMOUNT.search(n):
        return Match(None, None, None, "high", raw, ignore_reason="wage base / hours / rate / YTD, not a payroll amount")

    for cid, group, rx, forced in _RULES:
        if re.search(rx, n):
            side = forced or cue or ctx_side
            conf = "high"
            reason = f"matched '{cid}'"
            if forced == "er":
                side = "er"
            elif forced == "ee" and cue == "er":
                side = "er"  # e.g. "Employer federal ..." (rare) keep employer
            if cid in ("ee.fit", "ee.sit", "ee.local") and side == "er":
                return Match(None, None, "er", "high", raw, ignore_reason="employer-side tax type with no concept mapping")
            if side is None:
                side, conf = (default_side or "ee"), "medium"
                reason += "; no employer/employee marker, assumed employee"
                if default_side:
                    conf = "high"
            if cid.startswith("ee.") and side == "er":
                if cid in ("ee.ss", "ee.medicare"):
                    return Match("er." + cid.split(".")[1], G_ER_TAX, "er", conf, raw, reason)
                if cid == "ee.k401":
                    return Match("er.k401", G_ER_BEN, "er", conf, raw, "employer retirement match")
                if cid in ("ee.fica", "ee.medicare_add", "ee.sdi"):
                    return Match(f"er.other.{slug(raw)}", G_ER_TAX, "er", "medium", raw, "employer-side tax, no standard concept")
            if cid == "ee.fica":
                conf = "low" if conf != "low" else conf
                reason += "; combined FICA, cannot separate Social Security from Medicare"
            if cid == "ee.k401" and re.search(r"\bmatch|\bmatching|company contribution|employer contribution", n):
                return Match("er.k401", G_ER_BEN, "er", "high", raw, "retirement match")
            return Match(cid, group, side, conf, raw, reason)

    if re.search(r"\bmatch\b|matching", n) and re.search(r"401k|403b|retire|ira", n):
        return Match("er.k401", G_ER_BEN, "er", "high", raw, "retirement match")

    # generic deductions / benefits
    if _OTHER_DED.search(n):
        side = cue or ctx_side or default_side or "ee"
        if side == "er":
            return Match(f"er.benefit.{slug(n_nocue)}", G_ER_BEN, "er", "medium", raw, "employer benefit cost")
        return Match(f"ee.other.{slug(n_nocue)}", G_EE_DED, "ee", "medium", raw, "other employee deduction, matched by keyword")

    # unrecognised label sitting in an employer-taxes section
    if ctx_side == "er" and n_nocue and not _NOT_AN_AMOUNT.search(n) and len(n_nocue.split()) <= 6:
        return Match(f"er.other.{slug(n_nocue)}", G_ER_TAX, "er", "low", raw, "unrecognised line inside an employer-taxes section")
    return None


# ---- section headings (rows with no amounts) ----
_SEC_RULES = [
    ("grand_total", re.compile(r"(grand|company|report|payroll|all employees?)\s*totals?|totals? for (all|company)")),
    ("er_ben", re.compile(r"(employer|company|\ber\b).*(contribution|benefit)s?")),
    ("er_tax", re.compile(r"(employer|company|\ber\b).*\b(tax|taxes|liabilit\w*)\b|^(employer|company|er) ?(tax|taxes)\b")),
    ("ee_tax", re.compile(r"^((employee|ee)\s+)?(tax withholdings?|taxes withheld|withholdings?|taxes|employee taxes|tax withheld)( summary)?$|(employee|ee).*\b(tax|taxes|withh\w*)\b")),
    ("ee_ded", re.compile(r"deductions|post ?tax|pre ?tax|employee contributions?|benefit deductions")),
    ("net", re.compile(r"^(net pay|net wages|net|take home pay|net pay summary|net pay distribution)$")),
    ("earnings", re.compile(r"^(earnings|gross pay|gross wages|wages|pay summary|earnings summary|total earnings|payments)$")),
]


def section_of(label: str) -> str | None:
    n = norm(label)
    if not n or len(n.split()) > 6:
        return None
    for key, rx in _SEC_RULES:
        if rx.search(n):
            return key
    return None


def side_of_section(sec: str | None) -> str | None:
    if sec in ("er_tax", "er_ben"):
        return "er"
    if sec in ("ee_tax", "ee_ded"):
        return "ee"
    return None


# ---- column roles in row-layout tables (Current / YTD / Total) ----
def header_role(text: str) -> str | None:
    n = norm(text)
    if not n:
        return None
    if re.search(r"\b(ytd|year to date|qtd|mtd|to date|cumulative|quarter)\b", n):
        return "ytd"
    if re.search(r"\b(hours?|hrs|rate|units|qty|quantity|%|percent)\b", n):
        return "skip"
    if re.search(r"\b(total|company|all employees|combined)\b", n):
        return "total"
    if re.search(r"\b(current|this period|period|amount|this pay|pay date|payroll|balance|\bcur\b|dollars|usd)\b", n):
        return "cur"
    return None
