"""SP8 ML leaves. T8.2 black-box classifier (NEGATIVE CONTROL), T8.4 richer routing.
Wiring: in ap/policy.decide, before the generic severity resolution, call `policy_ml.decide_blackbox(ctx, pol)` when
policy == "blackbox"; call `policy_ml.route(ctx)` where route_to is used today (returns a dict, not a string)."""
import json
import os

from ..ingest import Unavailable
from ..models import SEVERITY_ORDER, Context, Decision

HARD = (Decision.BLOCKED, Decision.DUPLICATE, Decision.FAILED)
_MODEL = {}


def _x(codes, vocab, net, implied):
    return [sum(c == v for c in codes) for v in vocab] + [float(net or 0), int(implied)]


def train_blackbox(rows, path, kind="tree"):
    """rows: dicts {codes: [finding codes], net, implied, decision}. kind: tree | gb. Saves {model, vocab} with joblib."""
    import joblib
    from sklearn.ensemble import GradientBoostingClassifier
    from sklearn.tree import DecisionTreeClassifier
    vocab = sorted({c for r in rows for c in r["codes"]})
    m = GradientBoostingClassifier(random_state=0) if kind == "gb" else DecisionTreeClassifier(max_depth=6, random_state=0)
    m.fit([_x(r["codes"], vocab, r["net"], r["implied"]) for r in rows], [r["decision"] for r in rows])
    joblib.dump({"model": m, "vocab": vocab}, path)


def rows_from_db(con):
    """Past decisions as training rows. reason_codes holds FAIL codes only; implied flag comes from the stored trace."""
    return [dict(codes=json.loads(r["reason_codes"]), net=r["net"], implied=json.loads(r["trace"]).get("po_match_type") == "IMPLIED",
                 decision=r["decision"]) for r in con.execute("SELECT * FROM invoices WHERE trace IS NOT NULL")]


def _load():
    path = os.getenv("BLACKBOX_POLICY_MODEL")
    if not path or not os.path.exists(path):
        raise Unavailable("set BLACKBOX_POLICY_MODEL to a file written by train_blackbox")
    if path not in _MODEL:
        import joblib  # trusted local file only: joblib/pickle executes code on load
        _MODEL[path] = joblib.load(path)
    return _MODEL[path]


def decide_blackbox(ctx: Context, pol):
    """T8.2 NEGATIVE CONTROL. Predicts the decision from finding-code counts, net amount and the implied-PO flag.
    Fails audit by design: it gives no reason a reviewer can check, cannot be shown to enforce any specific control, and
    inherits label noise (it approves what past clerks approved). GUARD ADDED: hard BLOCKED / DUPLICATE / FAILED findings
    are never overridden, so the model can only relax soft holds or add a hold; it can never approve past a hard control."""
    b = _load()
    pred = Decision(b["model"].predict([_x([f.code for f in ctx.findings if f.status == "FAIL"], b["vocab"], ctx.net_amount,
                                           ctx.po_match_type == "IMPLIED")])[0])
    fails = [f for f in ctx.findings if f.status == "FAIL" and f.outcome]
    if any(f.outcome in HARD for f in fails):
        ctx.add("policy", "BLACKBOX_VETO", "INFO", f"Model predicted {pred.value}; hard control present, prediction ignored.")
        return
    if pred == Decision.APPROVED:
        for f in fails:  # the model relaxes soft holds: this is what makes it unauditable
            f.status, f.outcome = "WARN", None
        ctx.add("policy", "BLACKBOX_APPROVED", "INFO", "Soft findings relaxed by black-box model; no reason available.")
    elif not fails:
        ctx.add("policy", "BLACKBOX_HOLD", "FAIL", f"Black-box model predicts {pred.value}; no explainable reason.", pred, "ap_clerk")


# T8.4: finding code -> (owner, queue, SLA hours)
ROUTES = {
    "BANK_ACCOUNT_MISMATCH": ("Treasury", "treasury", 4), "SHARED_IDENTIFIER": ("Fraud/Security", "fraud", 4),
    "VENDOR_IDENTITY_CONFLICT": ("Fraud/Security", "fraud", 4), "HIDDEN_TEXT_DETECTED": ("Fraud/Security", "fraud", 4),
    "VENDOR_NOT_APPROVED": ("Vendor onboarding", "vendor", 24), "VENDOR_INACTIVE": ("Vendor onboarding", "vendor", 24),
    "DUPLICATE_CONFIRMED": ("AP lead", "ap_lead", 8), "DUPLICATE_REVISION": ("AP lead", "ap_lead", 8),
    "DUPLICATE_SUSPECTED": ("AP lead", "ap_lead", 8),
    "PO_CUMULATIVE_LIMIT_EXCEEDED": ("Budget owner", "budget", 24), "AMOUNT_EXCEEDS_PO": ("Budget owner", "budget", 24),
    "CONCURRENT_CAPACITY_EXCEEDED": ("Budget owner", "budget", 24), "PENDING_HOLD_CONTENTION": ("Budget owner", "budget", 24),
    "PO_AMBIGUOUS": ("Buyer", "buyer", 24), "PO_NOT_FOUND": ("Buyer", "buyer", 24), "NO_PO_FOUND": ("Buyer", "buyer", 24),
    "NO_PO_REFERENCE": ("Buyer", "buyer", 24), "PO_IMPLIED": ("Buyer", "buyer", 24), "MULTIPLE_POS": ("Buyer", "buyer", 24),
    "PO_VENDOR_MISMATCH": ("Buyer", "buyer", 24), "LINE_PRICE_VARIANCE": ("Buyer", "buyer", 24),
    "LINE_QTY_EXCEEDS_PO": ("Buyer", "buyer", 24), "UNAUTHORISED_LINE": ("Buyer", "buyer", 24),
    "BUNDLE_COMPONENTS_MISSING": ("Buyer", "buyer", 24), "GOODS_NOT_RECEIVED": ("Buyer", "buyer", 48),
    "MISSING_INVOICE_NUMBER": ("Vendor (via AP)", "vendor", 48), "MISSING_INVOICE_DATE": ("Vendor (via AP)", "vendor", 48),
    "ARITHMETIC_MISMATCH": ("Vendor (via AP)", "vendor", 48), "NOT_PAYABLE_DOCUMENT": ("Vendor (via AP)", "vendor", 48),
    "CURRENCY_MISMATCH": ("AP clerk", "ap_clerk", 24),
}
FALLBACK = {"treasury": ("Treasury", 4), "fraud_review": ("Fraud/Security", 4), "security": ("Fraud/Security", 4), "buyer": ("Buyer", 24),
            "budget_owner": ("Budget owner", 24), "vendor": ("Vendor (via AP)", 48), "procurement": ("Vendor onboarding", 24),
            "ap_lead": ("AP lead", 8)}


def route(ctx: Context) -> dict:
    """T8.4: owner/queue/SLA from the most severe failing finding (ties: first). Unknown code -> its route_to hint -> AP clerk."""
    fails = [f for f in ctx.findings if f.status == "FAIL" and f.outcome]
    if not fails:
        return dict(owner="AP clerk", queue="payment_run", sla_hours=24, reason="No failing findings.")
    top = min(fails, key=lambda f: SEVERITY_ORDER.index(f.outcome))
    if top.code in ROUTES:
        owner, queue, sla = ROUTES[top.code]
    else:
        owner, sla = FALLBACK.get(top.route_to, ("AP clerk", 24))
        queue = top.route_to or "ap_clerk"
    return dict(owner=owner, queue=queue, sla_hours=sla, reason=f"{top.code}: {top.message}")
