"""Score the prototype against ground truth, value by value and split by split.

Usage: python tools/evaluate.py samples/dev [--json out.json]

For each document:
  * every expected figure must be extracted EXACTLY (to the cent) under the right concept
  * extra figures that are not in the ground truth are reported (false positives)
  * each expected bank withdrawal must produce a balanced split with the expected lines
  * 'trusted' = status VERIFIED and no blocking check; a wrong value that is still 'trusted' is the dangerous case
"""
from __future__ import annotations

import json
import sys
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from payrollsplit import BankTxn, extract_file, run  # noqa: E402
from payrollsplit.money import fmt  # noqa: E402

EE_TAX = ["ee.fit", "ee.ss", "ee.medicare", "ee.medicare_add", "ee.fica", "ee.sit", "ee.sdi", "ee.local"]
ER_TAX = ["er.ss", "er.medicare", "er.futa", "er.suta", "er.ett"]


def expected_lines(kind: str, ev: dict[str, D]) -> dict[str, D]:
    """Independent re-derivation of the correct split from the ground-truth figures."""
    ded = [k for k in ev if k.startswith(("ee.", "agg.ee"))]
    if kind == "net":
        out = {"gross": ev["gross"]}
        if ev.get("reimb"):
            out["reimb"] = ev["reimb"]
        for k in ded:
            out[k] = -ev[k]
        return out
    if kind == "tax_all":
        return {k: ev[k] for k in EE_TAX + ER_TAX + ["agg.ee_taxes", "agg.er_total"] if k in ev}
    if kind == "k401":
        return {"ee.k401": ev["ee.k401"]}
    if kind == "k401_match":
        return {"ee.k401": ev["ee.k401"], "er.k401": ev["er.k401"]}
    raise ValueError(kind)


def evaluate_file(path: Path, truth: dict) -> dict:
    ev = {k: D(v) for k, v in truth["expected_values"].items()}
    rec = {"file": path.name, "provider": truth["provider"], "ext": path.suffix.lower().lstrip("."), "values": {}, "problems": [], "splits": []}
    try:
        ex = extract_file(path.read_bytes(), path.name)
    except Exception as e:  # noqa: BLE001
        rec["error"] = f"{type(e).__name__}: {e}"
        rec["values_ok"], rec["values_total"] = 0, len(ev)
        rec["splits_ok"], rec["splits_total"] = 0, len(truth["bank"])
        rec["trusted_wrong"] = 0
        rec["false_alarms"] = 0
        return rec
    ok = 0
    # 'other deductions' are named after each document's own label, so match them by amount
    other_pool = {c: i for c, i in ex.items.items() if c.startswith("ee.other.") and c not in ev}
    for cid, want in ev.items():
        it = ex.items.get(cid)
        if it is None and cid.startswith("ee.other."):
            hit = next((c for c, i in other_pool.items() if i.amount == want), None)
            it = other_pool.pop(hit) if hit else None
        got = it.amount if it else None
        good = got is not None and got == want
        rec["values"][cid] = {"want": fmt(want), "got": fmt(got) if got is not None else None, "ok": good}
        if good:
            ok += 1
        else:
            rec["problems"].append(f"{cid}: wanted {fmt(want)}, got {fmt(got) if got is not None else 'nothing'}")
    extras = [c for c, i in other_pool.items() if i.amount] + [c for c, i in ex.items.items()
                                                                if c not in ev and not c.startswith(("agg.", "ee.other.")) and i.amount]
    for c in extras:
        rec["problems"].append(f"unexpected extra value {c} = {fmt(ex.items[c].amount)}")
    rec["values_ok"], rec["values_total"], rec["extras"] = ok, len(ev), extras

    txns = [BankTxn(f"T{k}", b["date"], b["description"], D(b["amount"])) for k, b in enumerate(truth["bank"], 1)]
    res = run(ex, txns)
    rec["blocking_checks"] = [c.title for c in res.analysis.blocking]
    s_ok = 0
    trusted_wrong = 0
    false_alarms = 0
    for b, tr in zip(truth["bank"], res.results):
        want = {("ee.other" if k.startswith("ee.other.") else k): v for k, v in expected_lines(b["kind"], ev).items()}
        got = {}
        if tr.split:
            for l in tr.split.lines:
                key = "ee.other" if l.cid.startswith("ee.other.") else l.cid
                got[key] = got.get(key, D(0)) + l.amount
        same = tr.split is not None and tr.split.balanced and got == want
        if same:
            s_ok += 1
            if tr.status != "VERIFIED":
                false_alarms += 1
        elif tr.status == "VERIFIED":
            trusted_wrong += 1
        rec["splits"].append({"bank": f"{b['description']} {b['amount']}", "kind": b["kind"], "status": tr.status, "correct": same,
                              "matched_as": tr.chosen.name if tr.chosen else None})
        if not same:
            rec["problems"].append(f"split '{b['description']}': {tr.status}; "
                                   + (f"lines {len(got)} vs expected {len(want)}" if tr.split else "no split produced"))
    rec["splits_ok"], rec["splits_total"], rec["trusted_wrong"] = s_ok, len(truth["bank"]), trusted_wrong
    rec["false_alarms"] = false_alarms
    return rec


def main(folder: str, out_json: str | None = None) -> list[dict]:
    recs = []
    for tpath in sorted(Path(folder).glob("*.truth.json")):
        truth = json.loads(tpath.read_text())
        for fname in truth["files"]:
            recs.append(evaluate_file(tpath.parent / fname, truth))
    print(f"{'file':44s} {'values':>8s} {'splits':>7s}  notes")
    for r in recs:
        note = r.get("error") or ("; ".join(r["problems"][:2]) if r["problems"] else "all exact")
        print(f"{r['file']:44s} {r['values_ok']:>3d}/{r['values_total']:<4d} {r['splits_ok']:>3d}/{r['splits_total']:<3d}  {note[:90]}")
    tv = sum(r["values_ok"] for r in recs)
    tt = sum(r["values_total"] for r in recs)
    ts = sum(r["splits_ok"] for r in recs)
    tst = sum(r["splits_total"] for r in recs)
    tw = sum(r["trusted_wrong"] for r in recs)
    fa = sum(r.get("false_alarms", 0) for r in recs)
    print(f"\nTOTAL values exact: {tv}/{tt}   splits correct: {ts}/{tst}   wrong-but-trusted splits: {tw}   correct-but-flagged: {fa}")
    if out_json:
        Path(out_json).write_text(json.dumps(recs, indent=2))
    return recs


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    oj = sys.argv[sys.argv.index("--json") + 1] if "--json" in sys.argv else None
    if oj in args:
        args.remove(oj)
    main(args[0], oj)
