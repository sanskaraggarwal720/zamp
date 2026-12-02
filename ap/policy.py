"""SP8: decision, routing, fix drafting, explanation.
Policies: a016 (T8.1 collection.md bands; implied PO always held), edgecase (T8.3 base: edgecase.md section 7 table),
expected_loss (T8.3: edgecase + soft approvals only if expected loss < review cost)."""
from decimal import Decimal

from .models import SEVERITY_ORDER, Context, Decision, Finding

OWNER = {"ap_clerk": "AP clerk", "buyer": "Procurement buyer", "budget_owner": "Budget owner", "treasury": "Treasury (payment security)",
         "fraud_review": "Fraud review", "security": "Security", "vendor": "Vendor (via AP)", "ap_lead": "AP lead", "procurement": "Procurement"}


def _a016(ctx: Context, pol):
    """collection.md: implied PO always needs confirmation; overage soft band -> review, hard band -> reject."""
    for f in ctx.findings:
        if f.code == "PO_IMPLIED":
            f.status, f.outcome, f.message = "FAIL", Decision.NEEDS_REVIEW, f.message + " Policy: implied PO requires AP confirmation."
        if f.code in ("PO_CUMULATIVE_LIMIT_EXCEEDED", "AMOUNT_EXCEEDS_PO"):
            over, rem = Decimal(f.data["over"]), Decimal(f.data["remaining"])
            hard = min(abs(rem) * Decimal("0.10"), pol["tolerance_abs"] * 10)
            f.outcome = Decision.NEEDS_REVIEW if over <= hard else Decision.BLOCKED


def _expected_loss(ctx: Context, pol):
    """Approve soft cases only when (1 - p) x amount at risk < cost of a human review."""
    net = ctx.net_amount or Decimal(0)
    for f in ctx.findings:
        if f.code == "PO_IMPLIED":
            p = Decimal(str(f.data.get("score", 0)))
            loss = (1 - p) * net
            if loss > pol["review_cost_inr"]:
                ctx.add("policy", "EXPECTED_LOSS_TOO_HIGH", "FAIL", f"Implied-PO match certainty {p} on net {net}: expected loss {loss:.0f} "
                        f"> review cost {pol['review_cost_inr']}.", Decision.NEEDS_REVIEW, "buyer")


def decide(ctx: Context, policy: str, pol: dict):
    if "HIDDEN_TEXT" in ctx.doc.flags:
        hidden = " / ".join(t for p in ctx.doc.pages for t in p.hidden_text)[:160]
        ctx.add("ingest", "HIDDEN_TEXT_DETECTED", "FAIL", f"Invisible text in the PDF (white or 1pt): '{hidden}'. Removed before extraction; "
                "document may have been tampered with.", Decision.NEEDS_REVIEW, "security")
    if policy == "a016":
        _a016(ctx, pol)
    elif policy == "expected_loss":
        _expected_loss(ctx, pol)
    fails = [f for f in ctx.findings if f.status == "FAIL" and f.outcome]
    if not fails:
        ctx.decision = Decision.APPROVED
    else:
        ctx.decision = min((f.outcome for f in fails), key=SEVERITY_ORDER.index)
        top = next(f for f in fails if f.outcome == ctx.decision)
        ctx.route_to = top.route_to
    ctx.fixes = [x for f in fails if (x := fix_for(ctx, f))]
    ctx.explanation = explain(ctx, fails)


def fix_for(ctx: Context, f: Finding) -> str | None:
    """T8.5: concrete next action drafted from the finding's numbers. Never sent automatically."""
    inv, d = ctx.invoice, f.data
    vendor = (ctx.vendor or {}).get("name", inv.v("vendor_name") if inv else "vendor")
    no = inv.v("invoice_number") if inv else None
    return {
        "PO_CUMULATIVE_LIMIT_EXCEEDED": f"Ask {vendor} for a corrected invoice or credit note of {d.get('over')}, or raise a PO amendment for {ctx.po and ctx.po['po_id']}.",
        "AMOUNT_EXCEEDS_PO": f"Buyer to approve a PO amendment of {d.get('over')} or request a corrected invoice.",
        "LINE_PRICE_VARIANCE": f"Raise a debit note / price query for '{d.get('po_line')}' (difference {d.get('diff')}).",
        "BUNDLE_COMPONENTS_MISSING": f"Ask {vendor} to confirm bundle contents; PO items not evidenced: {', '.join(d.get('missing', []))}.",
        "PO_AMBIGUOUS": f"Buyer to choose between {', '.join(d.get('candidates', []))}; then reprocess.",
        "DUPLICATE_REVISION": f"Confirm with {vendor} whether {no} replaces the approved original (total {d.get('original_total')}); if so, reverse the original first.",
        "DUPLICATE_SUSPECTED": f"Compare with invoice #{d.get('match_id')} before release.",
        "BANK_ACCOUNT_MISMATCH": f"Call {vendor} on the phone number in the vendor master (not the invoice) to verify the new account ending {d.get('invoice_last4')}.",
        "MISSING_INVOICE_NUMBER": f"Email {vendor}: 'Please resend the invoice for {ctx.po and ctx.po['po_id']} with an invoice number.'",
        "MISSING_INVOICE_DATE": f"Email {vendor} for the invoice date.",
        "ARITHMETIC_MISMATCH": f"Ask {vendor} for a corrected invoice; amounts do not add up.",
        "CURRENCY_MISMATCH": "Agree an FX rate with the buyer or request an invoice in the PO currency.",
        "NOT_PAYABLE_DOCUMENT": f"Request the final tax invoice from {vendor}.",
        "VENDOR_NOT_APPROVED": "Route to vendor onboarding; do not pay until approved.",
        "HIDDEN_TEXT_DETECTED": "Security to review the file; request a clean copy from the vendor.",
    }.get(f.code)


def explain(ctx: Context, fails: list[Finding]) -> str:
    inv = ctx.invoice
    head = f"Invoice {inv.v('invoice_number') or '(no number)'} from {(ctx.vendor or {}).get('name') or inv.v('vendor_name') or 'an unreadable vendor name'}" if inv else "Document"
    if ctx.decision == Decision.APPROVED:
        notes = [f.message for f in ctx.findings if f.status == "WARN"]
        po = f" against {ctx.po['po_id']} ({ctx.po_match_type.lower()})" if ctx.po else ""
        return f"{head}: approved{po}. All controls passed." + (" Notes: " + " ".join(notes) if notes else "")
    owner = OWNER.get(ctx.route_to, ctx.route_to or "AP")
    first = [f for f in fails if f.outcome == ctx.decision]
    others = [f for f in fails if f.outcome != ctx.decision]
    s = f"{head}: {ctx.decision.value.replace('_', ' ').lower()} -> {owner}. " + " ".join(f.message for f in first)
    if others:
        s += " Also: " + " ".join(f.message for f in others)
    return s
