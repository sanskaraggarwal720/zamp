"""SP5: vendor resolution, identity/bank checks, duplicate detection.
Duplicate leaves: exact (T5.1), a016 3-tier (T5.2), classified (edgecase.md: confirmed/revision/suspected/recurring),
fellegi_sunter (T5.3), isolation_forest (T5.5)."""
import math
import re
from datetime import date, timedelta
from decimal import Decimal

from rapidfuzz import fuzz

from . import db
from .models import Context, Decision
from .money import digits, loose_invoice_no, norm_invoice_no, norm_name

S = "vendor"


def resolve_vendor(ctx: Context, con):
    """Tax ID exact -> name/alias exact -> fuzzy name (>=88). Tax ID and name pointing at different vendors = D4."""
    inv = ctx.invoice
    name, tax = inv.v("vendor_name"), (inv.v("vendor_tax_id") or "").upper()
    vs = db.vendors(con)
    by_tax = next((v for v in vs if tax and v["tax_id"].upper() == tax), None)
    names = lambda v: [v["name"]] + [a for a in (v["aliases"] or "").split("|") if a]
    by_name, score = None, 0
    for v in vs:
        for n in names(v):
            sc = 100 if norm_name(n) == norm_name(name) else fuzz.token_sort_ratio(norm_name(n), norm_name(name))
            if sc > score:
                by_name, score = v, sc
    if score < 88:
        by_name = None
    if by_tax and by_name and by_tax["vendor_id"] != by_name["vendor_id"]:
        ctx.add(S, "VENDOR_IDENTITY_CONFLICT", "FAIL", f"Name matches {by_name['name']} but tax ID belongs to {by_tax['name']}.",
                Decision.BLOCKED, "fraud_review")
        return
    v = by_tax or by_name
    if not v:
        ctx.add(S, "VENDOR_NOT_APPROVED", "FAIL", f"{repr(name) if name else 'The vendor (name not readable)'} (tax ID {tax or 'none'}) is not in the approved vendor master.",
                Decision.BLOCKED, "procurement")
        return
    ctx.vendor = v
    how = "tax ID" if by_tax else f"name ({score:.0f}% match)"
    if v["status"] != "ACTIVE":
        ctx.add(S, "VENDOR_INACTIVE", "FAIL", f"{v['name']} is in the master but marked {v['status']}.", Decision.NEEDS_REVIEW, "procurement")
    else:
        ctx.add(S, "VENDOR_VERIFIED", "PASS", f"Matched {v['name']} ({v['vendor_id']}) by {how}.")


def check_bank(ctx: Context, con):
    """T5.6 identity graph (vendor-bank-taxid edges): account must match the vendor's own master record and
    must not belong to another vendor. Master data is never updated from an invoice (D6)."""
    if not ctx.vendor:
        return
    raw = str(ctx.invoice.v("bank_account") or "")
    m = re.search(r"(?:X{2,}\s*)?\d[\d ]{3,}", raw, re.I)  # the account number only, not IFSC/branch digits after it
    acct = digits(m.group(0)) if m else ""
    if not acct:
        ctx.add(S, "BANK_NOT_ON_INVOICE", "INFO", "No bank details printed; payment uses master record.")
        return
    master = ctx.vendor["bank_account"]
    if master.endswith(acct[-4:]):
        ctx.add(S, "BANK_MATCH", "PASS", f"Bank account ending {acct[-4:]} matches master.")
        return
    owner = next((v for v in db.vendors(con) if v["bank_account"].endswith(acct[-4:]) and v["vendor_id"] != ctx.vendor["vendor_id"]), None)
    extra = f" It belongs to another vendor ({owner['name']})." if owner else ""
    ctx.add(S, "BANK_ACCOUNT_MISMATCH", "FAIL",
            f"Invoice asks for payment to account ending {acct[-4:]}; approved master account ends {master[-4:]}.{extra} "
            "Verify via an independently known vendor contact.", Decision.BLOCKED, "treasury", invoice_last4=acct[-4:], master_last4=master[-4:])


# ---------------- duplicates
def _days(a, b):
    try:
        return abs((date.fromisoformat(str(a)) - date.fromisoformat(str(b))).days)
    except (TypeError, ValueError):
        return None


def _cands(ctx, con):
    return db.history(con, ctx.vendor["vendor_id"]) if ctx.vendor else []


def _me(ctx):
    inv = ctx.invoice
    return dict(no=inv.v("invoice_number"), norm=norm_invoice_no(inv.v("invoice_number")), loose=loose_invoice_no(inv.v("invoice_number")),
                total=inv.v("total"), net=ctx.net_amount, date=inv.v("invoice_date"), period=inv.v("billing_period"),
                po=(inv.v("po_refs") or [None])[0], sig=lines_sig(inv))


def _same_total(h, me) -> bool:
    """Totals within Rs.1. A history row stored without a total (unreadable invoice) never matches."""
    return me["total"] is not None and h["total"] is not None and abs(Decimal(h["total"]) - me["total"]) <= 1


def doc_key(doc):
    """Hash key per logical document: a bundled PDF yields several invoices from one file hash."""
    return f"{doc.file_sha256}:{doc.segment}"


def lines_sig(inv):
    return "|".join(sorted(" ".join(l.description.lower().split()) for l in inv.lines))


def _hash_dup(ctx, con):
    h = db.by_hash(con, doc_key(ctx.doc))
    if h:
        ctx.add("duplicates", "DUPLICATE_CONFIRMED", "FAIL", f"Identical file already processed (invoice #{h['id']}).",
                Decision.DUPLICATE, "ap_lead", match_id=h["id"])
        return True
    return False


def dup_exact(ctx, con):
    """T5.1: file hash or (vendor, normalised number). Cannot tell a revision from a duplicate."""
    if _hash_dup(ctx, con):
        return
    me = _me(ctx)
    for h in _cands(ctx, con):
        if me["norm"] and h["norm_no"] == me["norm"]:
            ctx.add("duplicates", "DUPLICATE_CONFIRMED", "FAIL", f"Invoice number {me['no']} already recorded as {h['invoice_number']}.",
                    Decision.DUPLICATE, "ap_lead", match_id=h["id"])
            return
    ctx.add("duplicates", "NO_DUPLICATE", "PASS", "No invoice with the same number for this vendor.")


def dup_a016(ctx, con):
    """T5.2: hash, exact business key, then same vendor +-Rs.1 within 7 days -> suspected."""
    if _hash_dup(ctx, con):
        return
    me = _me(ctx)
    for h in _cands(ctx, con):
        if me["norm"] and h["norm_no"] == me["norm"]:
            ctx.add("duplicates", "DUPLICATE_CONFIRMED", "FAIL", f"Same vendor and invoice number as #{h['id']}.", Decision.DUPLICATE, "ap_lead", match_id=h["id"])
            return
    for h in _cands(ctx, con):
        d = _days(h["invoice_date"], me["date"])
        if _same_total(h, me) and d is not None and d <= 7:
            ctx.add("duplicates", "DUPLICATE_SUSPECTED", "FAIL", f"Same amount within {d} days as {h['invoice_number']}.",
                    Decision.NEEDS_REVIEW, "ap_lead", match_id=h["id"])
            return
    ctx.add("duplicates", "NO_DUPLICATE", "PASS", "No duplicate signals.")


def dup_classified(ctx, con):
    """edgecase.md: distinguish confirmed duplicate, revision, suspected duplicate, legitimate recurring invoice."""
    if _hash_dup(ctx, con):
        return
    me = _me(ctx)
    for h in _cands(ctx, con):
        same_no = me["norm"] and (h["norm_no"] == me["norm"] or h["loose_no"] == me["loose"])
        if not same_no:
            continue
        gap = _days(h["invoice_date"], me["date"])
        if gap is not None and gap > 300:  # E14: vendors restart numbering each financial year
            ctx.add("duplicates", "NUMBER_REUSED_NEW_YEAR", "INFO", f"{me['no']} was also used on {h['invoice_date']} "
                    f"({gap} days earlier); treated as a new financial-year series, not a duplicate.", match_id=h["id"])
            continue
        if _same_total(h, me):
            ctx.add("duplicates", "DUPLICATE_CONFIRMED", "FAIL",
                    f"{me['no']} is {h['invoice_number']} (already {h['decision'].lower()}) with the same amount.",
                    Decision.DUPLICATE, "ap_lead", match_id=h["id"])
        else:
            ctx.add("duplicates", "DUPLICATE_REVISION", "FAIL",
                    f"{me['no']} matches {h['invoice_number']} (already {h['decision'].lower()}, total {h['total']}) "
                    f"but the amount is now {me['total']}. Possible revised invoice: link to original or request credit note.",
                    Decision.NEEDS_REVIEW, "ap_lead", match_id=h["id"], original_total=h["total"])
        return
    for h in _cands(ctx, con):
        same_amt = _same_total(h, me)
        if not same_amt:
            continue
        if me["period"] and h["billing_period"]:
            if me["period"] == h["billing_period"]:
                ctx.add("duplicates", "DUPLICATE_SUSPECTED", "FAIL",
                        f"New number {me['no']} but same billing period {me['period']}, amount and items as {h['invoice_number']}.",
                        Decision.NEEDS_REVIEW, "ap_lead", match_id=h["id"])
                return
            continue  # different period: recurring invoice
        d = _days(h["invoice_date"], me["date"])
        if h["lines_sig"] == me["sig"] and d is not None and d <= 7:
            ctx.add("duplicates", "DUPLICATE_SUSPECTED", "FAIL", f"Same amount and items as {h['invoice_number']} within {d} days.",
                    Decision.NEEDS_REVIEW, "ap_lead", match_id=h["id"])
            return
    ctx.add("duplicates", "NO_DUPLICATE", "PASS", "Checked hash, invoice number (normalised), billing period and items.")


FS = {  # field: (m, u) probabilities. Illustrative; would be estimated by EM on real history (Splink).
    "no_exact": (0.95, 0.001), "no_fuzzy": (0.6, 0.02), "amount": (0.9, 0.05), "date7": (0.8, 0.1),
    "period": (0.95, 0.08), "po": (0.9, 0.3), "items": (0.9, 0.3),
}


def dup_fellegi_sunter(ctx, con):
    """T5.3: Fellegi-Sunter match weights (log2 m/u). >=10 duplicate-class, 5-10 suspected."""
    if _hash_dup(ctx, con):
        return
    me = _me(ctx)
    best, best_w, best_agree = None, -99, {}
    for h in _cands(ctx, con):
        agree = {
            "no_exact": bool(me["norm"]) and (h["norm_no"] == me["norm"] or h["loose_no"] == me["loose"]),
            "no_fuzzy": bool(me["norm"]) and fuzz.ratio(h["norm_no"] or "", me["norm"]) >= 85,
            "amount": _same_total(h, me),
            "date7": (_days(h["invoice_date"], me["date"]) or 99) <= 7,
            "period": bool(me["period"]) and h["billing_period"] == me["period"],
            "po": h["po_id"] == me["po"],
            "items": h["lines_sig"] == me["sig"],
        }
        if me["period"] and h["billing_period"] and h["billing_period"] != me["period"]:
            agree["period"] = False
        w = sum(math.log2(m / u) if agree[k] else math.log2((1 - m) / (1 - u)) for k, (m, u) in FS.items())
        if w > best_w:
            best, best_w, best_agree = h, w, agree
    if best and best_w >= 10:
        code, out = ("DUPLICATE_CONFIRMED", Decision.DUPLICATE) if best_agree["amount"] else ("DUPLICATE_REVISION", Decision.NEEDS_REVIEW)
        ctx.add("duplicates", code, "FAIL", f"Match weight {best_w:.1f} vs {best['invoice_number']} ({', '.join(k for k, v in best_agree.items() if v)}).",
                out, "ap_lead", match_id=best["id"], weight=round(best_w, 2))
    elif best and best_w >= 5:
        ctx.add("duplicates", "DUPLICATE_SUSPECTED", "FAIL", f"Match weight {best_w:.1f} vs {best['invoice_number']}.",
                Decision.NEEDS_REVIEW, "ap_lead", match_id=best["id"], weight=round(best_w, 2))
    else:
        ctx.add("duplicates", "NO_DUPLICATE", "PASS", f"Best match weight {best_w:.1f} (< 5).")


def dup_isolation_forest(ctx, con):
    """T5.5: amount anomaly vs vendor history (IsolationForest). Needs >=8 past invoices per vendor; otherwise inert."""
    dup_classified(ctx, con)
    hist = [float(h["net"]) for h in _cands(ctx, con) if h["net"]]
    if len(hist) < 8 or ctx.net_amount is None:
        ctx.add("duplicates", "ANOMALY_SKIPPED", "INFO", f"Only {len(hist)} past invoices; anomaly model needs 8.")
        return
    from sklearn.ensemble import IsolationForest
    m = IsolationForest(random_state=0).fit([[x] for x in hist])
    if m.predict([[float(ctx.net_amount)]])[0] == -1:
        ctx.add("duplicates", "AMOUNT_ANOMALY", "WARN", "Amount is unusual for this vendor.", None)


DEDUP = {"exact": dup_exact, "a016": dup_a016, "classified": dup_classified,
         "fellegi_sunter": dup_fellegi_sunter, "isolation_forest": dup_isolation_forest}
