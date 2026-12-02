"""SP6: document type, normalisation, completeness, arithmetic and tax.
Math leaves: static (T6.1), tax_mode (T6.2, a016), regime_search (T6.3). Suggestion beam (T6.4) is optional."""
import re
from datetime import date, timedelta
from decimal import Decimal

from .models import Context, Decision
from .money import parse_date, q

S = "validation"
ONE = Decimal("1.00")
TODAY = date(2026, 11, 30)


def doc_type(ctx: Context):
    t = ctx.invoice.doc_type
    if t in ("PROFORMA", "QUOTATION", "STATEMENT"):
        ctx.add(S, "NOT_PAYABLE_DOCUMENT", "FAIL", f"Document is a {t.lower()}, not a tax invoice; it cannot be paid.", Decision.BLOCKED, "ap_clerk")
    elif t == "CREDIT_NOTE":
        ctx.add(S, "CREDIT_NOTE", "FAIL", "Credit note: route to credit-note workflow and link to the original invoice.", Decision.NEEDS_REVIEW, "ap_clerk")


def normalise(ctx: Context):
    """Dates parsed with the vendor's locale (dd/mm vs mm/dd). Missing currency defaults to the vendor's master currency."""
    inv, locale = ctx.invoice, (ctx.vendor or {}).get("locale", "IN")
    for k in ("invoice_date", "due_date"):
        ev = inv.fields.get(k)
        if ev and isinstance(ev.value, str):
            d, amb = parse_date(ev.value.replace(" ", "") if "/" in ev.value or "-" in ev.value else ev.value, locale)
            ev.value = d.isoformat() if d else None
            if amb and not ctx.vendor:
                ctx.add(S, "AMBIGUOUS_DATE", "WARN", f"{k} '{ev.quote}' is ambiguous (dd/mm vs mm/dd) and vendor locale is unknown.")
    if inv.v("currency") is None and ctx.vendor:
        from .models import Evidence
        inv.fields["currency"] = Evidence(ctx.vendor["currency"], "(vendor master default)", 0, 0.9)


LABELS_PRINTED = {
    "invoice_number": r"(?:invoice|inv|bill|document)\.?\s*(?:no|number|#|ref)",
    "invoice_date": r"invoice\s*(?:date|dt)|date\s*of\s*issue|issued\s*on|\bdated\b|document\s*date",
    "total": r"(?:invoice|grand)\s*total|total\s*(?:due|payable|invoice\s*value)|amount\s*payable|please\s*pay|net\s*invoice\s*amount",
}


def _label_printed(ctx, field) -> bool:
    """Is the label for this field on the page? Separates 'vendor did not print it' (ask vendor) from 'we could not
    read it' (clerk checks the image). Used only for routing; nothing is inferred."""
    return bool(re.search(LABELS_PRINTED[field], " ".join(ctx.doc.text.split()), re.I))


def completeness(ctx: Context):
    """Never fabricate a critical field (B1-B3, B11)."""
    inv = ctx.invoice
    missing = [k for k in ("invoice_number", "invoice_date") if not inv.v(k)]
    for k in missing:
        if _label_printed(ctx, k):  # label on the page but no readable value: unreadable, not absent
            ctx.add(S, f"UNREADABLE_{k.upper()}", "FAIL", f"The {k.replace('_', ' ')} label is printed but its value could not be "
                    "read (poor scan?). Verify against the page image; not inferred.", Decision.NEEDS_REVIEW, "ap_clerk")
        else:
            ctx.add(S, f"MISSING_{k.upper()}", "FAIL", f"No {k.replace('_', ' ')} printed on the document; not inferred.",
                    Decision.AWAITING_INFO, "vendor")
    if inv.v("total") is None:
        lines = sum((l.amount or 0 for l in inv.lines), Decimal(0))
        if _label_printed(ctx, "total"):
            ctx.add(S, "UNREADABLE_TOTAL", "FAIL", f"A total label is printed but its amount could not be read. Indicative total "
                    f"from lines: {lines}. Verify against the page image.", Decision.NEEDS_REVIEW, "ap_clerk")
        else:
            ctx.add(S, "MISSING_TOTAL", "FAIL", f"No total printed. Indicative total from lines: {lines} (not vendor-confirmed).",
                    Decision.AWAITING_INFO, "vendor")
    d = inv.v("invoice_date")
    if d:
        d = date.fromisoformat(d)
        if d > TODAY + timedelta(days=1):
            ctx.add(S, "FUTURE_DATED", "FAIL", f"Invoice dated {d} is in the future.", Decision.NEEDS_REVIEW, "ap_clerk")
        elif d < TODAY - timedelta(days=365):
            ctx.add(S, "STALE_INVOICE", "FAIL", f"Invoice dated {d} is over a year old.", Decision.NEEDS_REVIEW, "ap_clerk")
    if not missing and inv.v("total") is not None:
        ctx.add(S, "FIELDS_COMPLETE", "PASS", "Invoice number, date and total present with source evidence.")


OWN_NAMES = ("zamp buyer pvt ltd", "zamp buyer private limited")
OWN_TAX_ID = "29ZAMPB0000A1Z1"


def buyer_entity(ctx: Context):
    """D10: the invoice must be addressed to our legal entity (name or GSTIN), else it may be another company's bill."""
    text = ctx.doc.text
    low = " ".join(text.lower().split())
    if OWN_TAX_ID in text.upper().replace(" ", "") or any(n in low for n in OWN_NAMES):
        return
    if re.search(r"bill(?:ed)?\s*to|buyer|sold\s*to|ship\s*to", low):
        ctx.add(S, "WRONG_BUYER_ENTITY", "FAIL", "Invoice is not addressed to our company (name or GSTIN missing from the "
                "buyer block); it may belong to another entity.", Decision.NEEDS_REVIEW, "ap_clerk")


def line_math(ctx: Context):
    bad = [l for l in ctx.invoice.lines if None not in (l.qty, l.unit_price, l.amount) and abs(q(l.qty * l.unit_price) - l.amount) > ONE]
    for l in bad:
        ctx.add(S, "LINE_MATH_MISMATCH", "FAIL", f"'{l.description}': {l.qty} x {l.unit_price} != {l.amount}.", Decision.NEEDS_REVIEW, "ap_clerk")


def _parts(inv):
    g = lambda k: inv.v(k)
    lines = sum((l.amount for l in inv.lines if l.amount is not None), Decimal(0)) if inv.lines else None
    # a discount reduces the amount however its sign is printed ("Discount -5,000" or "Less discount 5,000")
    return g("subtotal"), g("tax_amount") or Decimal(0), g("total"), abs(g("discount") or Decimal(0)), g("freight") or Decimal(0), lines, g("tax_rate")


def math_static(ctx: Context):
    """T6.1: lines = subtotal; subtotal + tax = total. Net = subtotal (or line sum). Blind to tax-inclusive pricing."""
    sub, tax, total, disc, frt, lines, _ = _parts(ctx.invoice)
    sub = sub if sub is not None else lines
    if sub is not None and lines is not None and abs(sub - lines) > ONE:
        ctx.add(S, "LINE_SUM_MISMATCH", "FAIL", f"Line items sum to {lines}, subtotal says {sub}.", Decision.NEEDS_REVIEW, "ap_clerk")
    if sub is not None and total is not None:
        res = sub + tax + frt - disc - total
        if abs(res) > ONE:
            return _fail(ctx, res, f"{sub} + tax {tax} != total {total}")
    ctx.net_amount = sub
    ctx.add(S, "ARITHMETIC_OK", "PASS", f"Net {sub}, tax {tax}, total {total}.", regime="EXCLUSIVE")


def math_tax_mode(ctx: Context):
    """T6.2 (a016): honour declared tax mode. EMBEDDED -> net = total / (1 + rate)."""
    inv = ctx.invoice
    sub, tax, total, disc, frt, lines, rate = _parts(inv)
    if inv.tax_inclusive and total is not None:
        rate = rate if rate is not None else Decimal(18)
        net = q(total / (1 + rate / 100))
        if lines is not None and abs(lines - total) > ONE:
            return _fail(ctx, lines - total, f"tax-inclusive lines {lines} != total {total}")
        ctx.net_amount = net
        ctx.add(S, "ARITHMETIC_OK", "PASS", f"Tax-inclusive: total {total} = net {net} + {rate}% tax {total - net}.", regime="INCLUSIVE")
        return
    math_static(ctx)


def math_regime_search(ctx: Context):
    """T6.3 (research C1): test each accounting convention, keep the one with the smallest residual.
    Also separates current invoice total from previous balance / amount due (B13)."""
    inv = ctx.invoice
    sub, tax, total, disc, frt, lines, rate = _parts(inv)
    hyps = []
    base = sub if sub is not None else lines
    if base is not None and total is not None:
        hyps.append(("EXCLUSIVE", base - disc, base + tax + frt - disc - total,
                     f"{base}{f' - discount {disc}' if disc else ''}{f' + freight {frt}' if frt else ''} + tax {tax} = {total}"))
    if total is not None and (lines is not None or sub is not None):
        r = rate if rate is not None else Decimal(18)
        gross = lines if lines is not None else sub
        hyps.append(("INCLUSIVE", q(total / (1 + r / 100)), gross - total, f"tax-inclusive {gross} = {total}, net at {r}%"))
    if sub is not None and tax and total is not None:
        hyps.append(("INCLUSIVE_SHOWN", total - tax, sub - total, f"subtotal {sub} already includes tax {tax}"))
    if not hyps:
        ctx.net_amount = base
        ctx.add(S, "ARITHMETIC_UNCHECKED", "WARN", "Not enough amounts to verify arithmetic.")
        return
    declared = "INCLUSIVE" if inv.tax_inclusive else None
    hyps.sort(key=lambda h: (abs(h[2]) > ONE, h[0] != declared, abs(h[2])))
    name, net, res, why = hyps[0]
    if abs(res) > ONE:
        return _fail(ctx, res, why)
    if sub is not None and lines is not None and abs(sub - lines) > ONE and name == "EXCLUSIVE":
        ctx.add(S, "LINE_SUM_MISMATCH", "FAIL", f"Line items sum to {lines}, subtotal says {sub}.", Decision.NEEDS_REVIEW, "ap_clerk")
    prev, due = inv.v("previous_balance"), inv.v("amount_due")
    if prev is not None and due is not None:
        if abs(total + prev - due) > ONE:
            ctx.add(S, "AMOUNT_DUE_MISMATCH", "FAIL", f"total {total} + previous {prev} != amount due {due}.", Decision.NEEDS_REVIEW, "ap_clerk")
        else:
            ctx.add(S, "PREVIOUS_BALANCE_SEPARATED", "INFO",
                    f"Amount due {due} includes previous balance {prev}; only this invoice's {total} is matched to the PO.")
    ctx.net_amount = net
    ctx.add(S, "ARITHMETIC_OK", "PASS", f"Regime {name}: {why}; net {net}.", regime=name)
    tax_rate_check(ctx, name, base, disc, frt, tax, rate)


def tax_rate_check(ctx, regime, base, disc, frt, tax, rate):
    """H4/H5: the tax charged must equal the stated rate x taxable value (wrong rate, or tax charged twice)."""
    if regime != "EXCLUSIVE" or rate is None or not tax or base is None:
        return
    expected = q((base - disc + frt) * rate / 100)
    if abs(tax - expected) > max(ONE, expected * Decimal("0.005")):
        ctx.add(S, "TAX_RATE_MISMATCH", "FAIL", f"Tax charged {tax} but {rate}% of taxable {base - disc + frt} is {expected} "
                f"(difference {tax - expected}). Wrong rate or tax charged twice.", Decision.NEEDS_REVIEW, "ap_clerk",
                expected=str(expected), charged=str(tax))


def _fail(ctx, res, why):
    ctx.add(S, "ARITHMETIC_MISMATCH", "FAIL", f"Amounts do not reconcile ({why}; off by {abs(res)}).", Decision.NEEDS_REVIEW, "ap_clerk",
            residual=str(res))
    sub, tax, total, *_ = _parts(ctx.invoice)
    ctx.net_amount = sub


CONFUSION = {"0": "689", "1": "7", "3": "8", "5": "6", "6": "50", "7": "1", "8": "306", "9": "0"}


def ocr_beam(ctx: Context):
    """T6.4 (research C2): when arithmetic fails, find single-digit edits (OCR confusion pairs) that would make the
    invoice reconcile. Suggestion for the reviewer only; values are never changed."""
    if not any(f.code == "ARITHMETIC_MISMATCH" for f in ctx.findings):
        return
    inv = ctx.invoice
    sub, tax, total, disc, frt, lines, rate = _parts(inv)
    if sub is None or total is None:
        return
    fixes = []
    for name, val in (("total", total), ("subtotal", sub), ("tax_amount", tax)):
        s = f"{val:.2f}"
        for i, ch in enumerate(s):
            for alt in CONFUSION.get(ch, ""):
                cand = Decimal(s[:i] + alt + s[i + 1:])
                t, su, tx = (cand, sub, tax) if name == "total" else (total, cand, tax) if name == "subtotal" else (total, sub, cand)
                if abs(su + tx + frt - disc - t) <= ONE:
                    fixes.append(f"{name} {val} -> {cand} ('{ch}' read as '{alt}'?)")
    if fixes:
        ctx.add(S, "SUGGESTED_CORRECTION", "INFO", "Single-digit change that would reconcile: " + "; ".join(fixes[:3]) +
                ". Verify against the original; not applied.")


MATH = {"static": math_static, "tax_mode": math_tax_mode, "regime_search": math_regime_search,
        "factor_graph": None, "llm_check": None}  # T6.5 / T6.6: not implemented (see experiment_tree.md)
