"""Payroll Split - Streamlit prototype.   Run:  streamlit run app.py"""
from __future__ import annotations

import hashlib
import html
import io
import json
from decimal import Decimal
from pathlib import Path

import pandas as pd
import streamlit as st

from payrollsplit import BankTxn, apply_overrides, extract_file, parse_bank_csv, run
from payrollsplit import export as exp
from payrollsplit import lexicon as L
from payrollsplit.money import fmt, parse_money
from payrollsplit.readers import ReadError

ROOT = Path(__file__).parent
st.set_page_config(page_title="Payroll Split", page_icon="🧾", layout="wide")

st.markdown("""
<style>
.block-container {max-width: 1150px; padding-top: 1.6rem;}
.step {font-size: 0.78rem; letter-spacing: .08em; text-transform: uppercase; color: #6b7280; margin-bottom: -0.6rem;}
.badge {display:inline-block; padding: 2px 10px; border-radius: 999px; font-size: .82rem; font-weight: 600;}
.b-ok {background:#dcfce7; color:#166534;} .b-rev {background:#fef3c7; color:#92400e;} .b-bad {background:#fee2e2; color:#991b1b;}
.small {color:#6b7280; font-size:.88rem;}
table.split {width:100%; border-collapse:collapse; font-size:.9rem; margin: .4rem 0 .6rem 0;}
table.split th {text-align:left; padding:6px 10px; border-bottom:2px solid #d1d5db; color:#374151; font-weight:600;}
table.split td {padding:7px 10px; border-bottom:1px solid #e5e7eb; vertical-align:top;}
table.split td.acct {font-weight:600; white-space:nowrap;}
table.split td.amt {text-align:right; font-variant-numeric: tabular-nums; white-space:nowrap; font-weight:600;}
table.split td.amt.neg {color:#9a3412;}
table.split td.conf {white-space:nowrap; font-size:.82rem;}
table.split .src {color:#9ca3af; font-size:.75rem; margin-top:2px;}
table.split tr.tot td {border-top:2px solid #374151; font-weight:700; background:#f3f4f6;}
</style>""", unsafe_allow_html=True)

SAMPLE_TXNS = [("2026-12-22", "RETIRE401 CONTRIBUTION", "-325.00"), ("2026-12-18", "PAYPRO TAX", "-3,062.20"), ("2026-12-18", "PAYPRO NET PAY", "-7,374.95")]
CONF_LABEL = {"high": "✅ Looks right", "medium": "⚠️ Please check", "low": "❌ Needs a person"}

ss = st.session_state
ss.setdefault("txn_ver", 0)
ss.setdefault("txn_df", pd.DataFrame([("", "", "")], columns=["Date", "Description", "Amount"]))
ss.setdefault("mapping", {})


# ------------------------------------------------------------------ helpers
@st.cache_data(show_spinner="Reading the document...")
def cached_extract(data: bytes, name: str):
    try:
        return extract_file(data, name), None
    except ReadError as e:
        return None, str(e)
    except Exception as e:  # noqa: BLE001 - never show a stack trace to a non-technical user
        return None, f"Something unexpected went wrong while reading this file ({type(e).__name__}). Try exporting it again as Excel or CSV."


def badge(status: str) -> str:
    cls = {"VERIFIED": "b-ok", "REVIEW": "b-rev", "FAILED": "b-bad"}[status]
    text = {"VERIFIED": "Verified: adds up exactly", "REVIEW": "Needs your review", "FAILED": "Could not split"}[status]
    return f'<span class="badge {cls}">{text}</span>'


def lines_table(sp) -> str:
    """Read-only table with wrapped text, so every line's reason is fully visible."""
    esc = html.escape
    rows = "".join(
        f"<tr><td class='acct'>{esc(l.account)}</td><td class='amt {'neg' if l.amount < 0 else ''}'>{fmt(l.amount)}</td>"
        f"<td>{esc(l.why)}<div class='src'>Read from: {esc(l.source)}</div></td><td class='conf'>{CONF_LABEL[l.confidence]}</td></tr>"
        for l in sp.lines)
    tot = f"<tr class='tot'><td>Total</td><td class='amt'>{fmt(sp.total)}</td><td>{'Matches the bank withdrawal' if sp.balanced else 'DOES NOT match the bank withdrawal'}</td><td></td></tr>"
    return ("<table class='split'><thead><tr><th>Account</th><th style='text-align:right'>Amount (USD)</th><th>Why this line is here</th><th>Confidence</th></tr></thead>"
            f"<tbody>{rows}{tot}</tbody></table>")


def sample_files() -> dict[str, Path]:
    out = {}
    for sub in ("real", "dev", "blind", "scans", "adversarial"):
        for p in sorted((ROOT / "samples" / sub).glob("*")):
            if p.suffix.lower() in (".pdf", ".xlsx", ".csv", ".png"):
                out[f"{sub}/{p.name}"] = p
    return out


def sample_withdrawals(p: Path):
    """The bank withdrawals that belong to a sample document (from its answer-key file), if it has any."""
    tj = p.parent / (p.stem + ".truth.json")
    if not tj.exists():
        return None
    bank = json.loads(tj.read_text()).get("bank") or []
    return [(b["date"], b["description"], b["amount"]) for b in bank] or None


# ------------------------------------------------------------------ header
st.title("🧾 Payroll Split")
st.caption("Upload a payroll report and the bank withdrawals from your payroll provider. "
           "We split each withdrawal into accounting lines that add up to the cent, and tell you plainly when something does not.")

with st.expander("New to payroll? What the numbers mean", expanded=False):
    st.markdown("""
- **Gross pay**: what employees earned, before anything is taken out. This is the company's wage cost.
- **Taxes and deductions held back**: the company keeps part of each paycheck (income tax, Social Security, Medicare, 401(k)) and pays it on the employee's behalf *later*. Until then it is money the company **owes**, shown as a negative line.
- **Net pay** = gross pay − what was held back. This is what lands in employees' bank accounts.
- **Employer taxes**: extra taxes the company pays *on top of* wages. These are a company cost.
- **Why splits exist**: the bank shows one number (e.g. "PAYPRO NET PAY"). An accountant must break it into the lines above. The lines must **add up exactly** to the bank amount, which is our check that nothing was misread.
""")

# ------------------------------------------------------------------ step 1: document
st.markdown('<div class="step">Step 1</div>', unsafe_allow_html=True)
st.subheader("Upload the payroll document")
c1, c2 = st.columns([3, 2])
with c1:
    up = st.file_uploader("Payroll register or payroll journal (PDF, Excel, CSV, or a scan/photo)", type=["pdf", "xlsx", "xlsm", "csv", "txt", "png", "jpg", "jpeg"])
with c2:
    samples = sample_files()
    pick = st.selectbox("...or try a sample document", ["(none)"] + list(samples), help="Choosing one also loads its matching bank withdrawals. real/ = the assignment PDF itself; dev/ and blind/ = recreated reports in the style of Gusto, ADP, Paychex, QuickBooks and Rippling; scans/ = simulated scans; adversarial/ = deliberately broken files.")

data, fname = None, None
if up is not None:
    data, fname = up.getvalue(), up.name
elif pick != "(none)":
    p = samples[pick]
    data, fname = p.read_bytes(), p.name
    if ss.get("loaded_pick") != pick:          # first time this sample is chosen: bring its own withdrawals along
        ss.loaded_pick = pick
        wd = sample_withdrawals(p)
        if wd:
            ss.txn_df = pd.DataFrame(wd, columns=["Date", "Description", "Amount"])
            ss.txn_ver += 1
            st.rerun()

if data is None:
    st.info("Upload a payroll document (or pick a sample) to begin.")
    st.stop()

ex0, err = cached_extract(data, fname)
if err:
    st.error(err)
    st.stop()
if not ex0.items:
    st.error("We could not find any payroll figures in this file. Is it a payroll register or journal? "
             "It should list gross pay, taxes/deductions and net pay.")
    st.stop()

# ------------------------------------------------------------------ step 2: bank transactions
st.markdown('<div class="step">Step 2</div>', unsafe_allow_html=True)
st.subheader("Add the bank withdrawals to split")
tabs = st.tabs(["Type or edit transactions", "Upload a bank CSV"])
with tabs[0]:
    st.caption("One row per withdrawal, as it appears on the bank statement (e.g. -7374.95). Add or remove rows as needed.")
    bc1, bc2 = st.columns([2, 3])
    if bc1.button("Load the 3 sample withdrawals"):
        ss.txn_df = pd.DataFrame(SAMPLE_TXNS, columns=["Date", "Description", "Amount"])
        ss.txn_ver += 1
        st.rerun()
    edited = st.data_editor(ss.txn_df, num_rows="dynamic", key=f"txn_editor_{ss.txn_ver}", width="stretch",
                            column_config={"Amount": st.column_config.TextColumn(help="Negative = money leaving the account")})
with tabs[1]:
    bank_up = st.file_uploader("Bank export (CSV with date, description, amount)", type=["csv"], key="bank_up")
    if bank_up is not None:
        try:
            parsed = parse_bank_csv(bank_up.getvalue())
            if st.button(f"Use these {len(parsed)} transactions"):
                ss.txn_df = pd.DataFrame([(t.date, t.description, fmt(t.amount)) for t in parsed], columns=["Date", "Description", "Amount"])
                ss.txn_ver += 1
                st.rerun()
            st.dataframe(pd.DataFrame([(t.date, t.description, fmt(t.amount)) for t in parsed], columns=["Date", "Description", "Amount"]), width="stretch")
        except ValueError as e:
            st.error(str(e))

txns: list[BankTxn] = []
bad_rows = []
for k, r in edited.reset_index(drop=True).iterrows():
    desc, amt_txt = str(r.get("Description") or "").strip(), str(r.get("Amount") or "").strip()
    if not desc and not amt_txt:
        continue
    pm = parse_money(amt_txt, allow_int=True)
    if pm is None:
        bad_rows.append(k + 1)
        continue
    txns.append(BankTxn(f"T{k + 1}", str(r.get("Date") or "").strip(), desc, pm.value))
if bad_rows:
    st.error(f"Row(s) {', '.join(map(str, bad_rows))}: the amount is not a number. Use a format like -3062.20.")
if not txns:
    st.info("Type at least one bank withdrawal above (date, description, amount) to see its split. Or press \"Load the 3 sample withdrawals\" to try the assignment's example.")

# ------------------------------------------------------------------ step 3: what we read
st.markdown('<div class="step">Step 3</div>', unsafe_allow_html=True)
st.subheader("What we read from the document")
meta = []
if ex0.header_lines:
    meta.append(" · ".join(ex0.header_lines[:2]))
meta.append(f"Layout detected: {ex0.layout}")
st.caption("  |  ".join(meta))

need_rows = list(ex0.items.values())
for must in ("gross", "net"):
    if must not in ex0.items:
        need_rows.append(type("X", (), {"cid": must, "display": L.DISPLAY[must], "label": "(not found)", "amount": None, "confidence": "low",
                                        "source": "not found in the document", "note": "Type the amount if you can see it in the document.", "group": must})())
order = {L.G_GROSS: 0, L.G_EE_TAX: 1, L.G_EE_DED: 2, L.G_NET: 3, L.G_REIMB: 4, L.G_ER_TAX: 5, L.G_ER_BEN: 6, L.G_AGG: 7}
need_rows.sort(key=lambda i: order.get(i.group, 9))
df_vals = pd.DataFrame([{
    "Figure": i.display, "Label in your document": i.label, "Amount": fmt(i.amount) if i.amount is not None else "",
    "How sure we are": CONF_LABEL[i.confidence], "Where we found it": i.source, "Note": i.note, "_cid": i.cid} for i in need_rows])
st.caption("Check these against your document. **If a number is wrong or missing, click the Amount and type the right one.** Everything below updates.")
ed_vals = st.data_editor(df_vals.drop(columns=["_cid"]), key=f"vals_{hashlib.md5(data).hexdigest()[:8]}", width="stretch", hide_index=True,
                         height=min(36 * (len(df_vals) + 1) + 3, 700),
                         disabled=["Figure", "Label in your document", "How sure we are", "Where we found it", "Note"])
overrides: dict[str, Decimal | None] = {}
bad_amt = []
for (cid, orig), (_, row) in zip(zip(df_vals["_cid"], df_vals["Amount"]), ed_vals.iterrows()):
    new = str(row["Amount"] or "").strip()
    if new == orig:
        continue
    if new == "":
        continue
    pm = parse_money(new, allow_int=True)
    if pm is None:
        bad_amt.append(row["Figure"])
        continue
    overrides[cid] = pm.value
if bad_amt:
    st.error("These amounts are not valid numbers and were ignored: " + ", ".join(bad_amt))
ex = apply_overrides(ex0, overrides) if overrides else ex0
if overrides:
    st.info(f"You corrected {len(overrides)} figure(s). Splits below use your corrections.")

# ------------------------------------------------------------------ run
selections = {t.id: ss.get(f"sel_{t.id}") for t in txns}
res = run(ex, txns, selections=selections, mapping=ss.mapping, merge=ss.get("merge", False))
an = res.analysis

st.markdown("#### Do the numbers add up?")
if an.blocking:
    st.error(f"**{len(an.blocking)} problem(s) found.** The figures do not reconcile, so any split built from them may be wrong. "
             "Fix the figures above (or check the document), and the splits will update.")
elif an.warnings:
    st.warning("The main arithmetic checks passed, but there are points to confirm (see below).")
else:
    st.success("Every cross-check passed: gross − deductions = net pay (overall and for each employee), and column totals match the rows.")
with st.expander("See every check", expanded=bool(an.blocking or an.warnings)):
    for c in an.checks:
        icon = "✅" if c.ok else ("❌" if c.severity == "error" else "⚠️" if c.severity == "warning" else "ℹ️")
        st.markdown(f"{icon} **{c.title}**  \n<span class='small'>{c.detail}</span>", unsafe_allow_html=True)

# ------------------------------------------------------------------ step 4: splits
st.markdown('<div class="step">Step 4</div>', unsafe_allow_html=True)
st.subheader("Review the splits")
st.checkbox("Combine lines that use the same account", key="merge", help="Merges lines with the same account name into one.")
new_mapping = dict(ss.mapping)
for tr in res.results:
    t = tr.txn
    with st.container(border=True):
        h1, h2 = st.columns([3, 2])
        h1.markdown(f"**{t.date}  ·  {t.description}**  \n<span class='small'>Bank amount: **{fmt(t.amount)}**</span>", unsafe_allow_html=True)
        h2.markdown(badge(tr.status), unsafe_allow_html=True)
        if len(tr.candidates) > 1:
            labels = {c.key: c.label() for c in tr.candidates}
            ss.setdefault(f"sel_{t.id}", tr.chosen.key if tr.chosen else None)
            st.selectbox("This amount fits more than one kind of payment. Which is it?", list(labels), format_func=labels.get, key=f"sel_{t.id}")
        elif tr.chosen:
            st.markdown(f"**Matched as:** {tr.chosen.name}  \n<span class='small'>{tr.chosen.explain}</span>", unsafe_allow_html=True)
        for sev, msg in tr.messages:
            {"error": st.error, "warning": st.warning, "info": st.info}[sev](msg)
        if tr.split:
            sp = tr.split
            st.markdown(lines_table(sp), unsafe_allow_html=True)
            ok = sp.balanced
            st.markdown(f"**Lines add up to {fmt(sp.total)}**  ·  Bank amount {fmt(sp.bank_amount)}  ·  "
                        + ("✅ exact match" if ok else f"❌ off by {fmt(sp.difference)}"))
            st.caption("Positive = a cost, or clearing money the company owed. Negative = money held back from employees that the company still owes.")

# account renaming: one editor for all splits, so the same figure always lands in the same account
if not ss.get("merge", False):
    used: dict[str, str] = {}
    for tr in res.results:
        if tr.split:
            for l in tr.split.lines:
                used.setdefault(l.cid, l.account)
    if used:
        with st.expander("Rename accounts to match your chart of accounts"):
            st.caption("Type your own account name next to a line type. It is applied to every split and to the exports.")
            ed_map = st.data_editor(pd.DataFrame([{"Line": L.DISPLAY.get(c, c.split(".")[-1].replace("_", " ").title()), "Account name": a, "_cid": c} for c, a in used.items()]).drop(columns=["_cid"]),
                                    hide_index=True, width="stretch", disabled=["Line"], key="map_editor_" + hashlib.md5(",".join(used).encode()).hexdigest()[:6])
            for cid, (_, row) in zip(used, ed_map.iterrows()):
                nm = str(row["Account name"] or "").strip()
                if nm and nm != used[cid]:
                    new_mapping[cid] = nm
            if ss.mapping and st.button("Reset account names to defaults"):
                ss.mapping = {}
                st.rerun()
if new_mapping != ss.mapping:
    ss.mapping = new_mapping
    st.rerun()

with st.expander("Which parts of this payroll are covered by the withdrawals you gave us?"):
    st.dataframe(pd.DataFrame([{"Part of the payroll": r["part"], "Amount": fmt(r["amount"]), "Settled by": r["settled_by"]} for r in res.coverage]),
                 hide_index=True, width="stretch")
    st.caption("Anything not settled by a withdrawal you provided is still owed (for example a 401(k) payment that has not left the bank yet).")

if ex.ignored or ex.unrecognised:
    with st.expander("Things we skipped"):
        for l, why, _ in dict.fromkeys(ex.ignored):
            st.markdown(f"- **{l}**: {why}")
        for l, amt, _ in ex.unrecognised:
            st.markdown(f"- ⚠️ **{l}** ({amt}): looked like a tax or deduction but we could not tell which. Not included.")

# ------------------------------------------------------------------ step 5: export
st.markdown('<div class="step">Step 5</div>', unsafe_allow_html=True)
st.subheader("Export")
if any(tr.status != "VERIFIED" for tr in res.results):
    st.caption("Some splits need review; the exports mark each one's status. The QuickBooks file only includes splits whose lines add up exactly.")
e1, e2, e3 = st.columns(3)
e1.download_button("⬇ CSV (splits)", exp.to_csv(res), file_name="payroll_splits.csv", mime="text/csv", width="stretch")
e2.download_button("⬇ JSON (splits + checks)", exp.to_json(res), file_name="payroll_splits.json", mime="application/json", width="stretch")
bank_acct = e3.text_input("Bank account name for QuickBooks", "Checking")
e3.download_button("⬇ QuickBooks journal import (CSV)", exp.to_qbo_journal_csv(res, bank_acct), file_name="payroll_journal_qbo.csv", mime="text/csv", width="stretch")
st.caption("QuickBooks Online: Settings > Import data > Journal entries. Account names must already exist in your chart of accounts (or be renamed above).")
