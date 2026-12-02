"""SP5 ML leaves. T5.4 dense vendor resolution (bi-encoder retrieve top-5 + cross-encoder rerank), T5.6 identity graph.
Wiring (no existing file is edited): in ap/pipeline.do_vendor call `vendor_ml.VENDOR["dense"](ctx, con)` instead of
vendor_dup.resolve_vendor and `vendor_ml.VENDOR["graph"](ctx, con)` instead of vendor_dup.check_bank (e.g. via new cfg keys)."""
import json
import os

from .. import db
from ..ingest import Unavailable
from ..models import Context, Decision
from ..money import digits, norm_name

S = "vendor"
_M = {}


def _model(kind, env, default):
    """Lazy-load; HF downloads are gated so an offline run fails loudly (Unavailable) instead of hanging."""
    name = os.getenv(env, default)
    if (kind, name) not in _M:
        if not os.getenv("ALLOW_HF_DOWNLOAD"):
            raise Unavailable(f"set ALLOW_HF_DOWNLOAD=1 to fetch {name}")
        try:
            from sentence_transformers import CrossEncoder, SentenceTransformer
        except ImportError as e:
            raise Unavailable("sentence-transformers not installed") from e
        _M[(kind, name)] = (SentenceTransformer if kind == "bi" else CrossEncoder)(name)
    return _M[(kind, name)]


def _aliases(v):
    return [a for a in (v["aliases"] or "").split("|") if a]


def resolve_vendor_dense(ctx: Context, con):
    """T5.4. Tax ID exact wins first. Otherwise embed the header block (first 8 lines of page 1) vs each vendor's
    name+aliases+email domain (no address: the master has none), take top-5, rerank with the cross-encoder.
    Thresholds are uncalibrated defaults: env VENDOR_DENSE_MIN_COS (0.35) accepts a match, VENDOR_CONFLICT_COS (0.55)
    raises IDENTITY_CONFLICT when the tax-ID vendor and a different vendor both fit the header."""
    import numpy as np
    inv = ctx.invoice
    name, tax = inv.v("vendor_name"), (inv.v("vendor_tax_id") or "").upper()
    vs = db.vendors(con)
    by_tax = next((v for v in vs if tax and v["tax_id"].upper() == tax), None)
    bi = _model("bi", "VENDOR_EMBED_MODEL", "all-MiniLM-L6-v2")
    ce = _model("ce", "VENDOR_CROSS_ENCODER", "cross-encoder/ms-marco-MiniLM-L-6-v2")
    header = " ".join(ctx.doc.pages[0].lines[:8]) if ctx.doc.pages else ""
    header = header or name or ""
    docs = [" | ".join([v["name"], *_aliases(v), v["email_domain"] or ""]) for v in vs]
    E = bi.encode([header] + docs, normalize_embeddings=True)
    cos = E[1:] @ E[0]
    top = np.argsort(-cos)[:5]
    best = int(top[int(np.argmax(ce.predict([(header, docs[i]) for i in top])))])
    c = float(cos[best])
    by_name = vs[best] if c >= float(os.getenv("VENDOR_DENSE_MIN_COS", "0.35")) else None
    if by_tax and by_name and by_tax["vendor_id"] != by_name["vendor_id"] and c >= float(os.getenv("VENDOR_CONFLICT_COS", "0.55")):
        ctx.add(S, "VENDOR_IDENTITY_CONFLICT", "FAIL", f"Header resembles {by_name['name']} but tax ID belongs to {by_tax['name']}.",
                Decision.BLOCKED, "fraud_review")
        return
    v = by_tax or by_name
    if not v:
        ctx.add(S, "VENDOR_NOT_APPROVED", "FAIL", f"'{name}' (tax ID {tax or 'none'}) is not in the approved vendor master.",
                Decision.BLOCKED, "procurement")
        return
    ctx.vendor = v
    how = "tax ID" if by_tax else f"dense retrieval + rerank (cos {c:.2f})"
    if v["status"] != "ACTIVE":
        ctx.add(S, "VENDOR_INACTIVE", "FAIL", f"{v['name']} is in the master but marked {v['status']}.", Decision.NEEDS_REVIEW, "procurement")
    else:
        ctx.add(S, "VENDOR_VERIFIED", "PASS", f"Matched {v['name']} ({v['vendor_id']}) by {how}.")


def check_identity_graph(ctx: Context, con):
    """T5.6. Graph over vendor / bank / tax id / email-domain nodes from the master plus bank, tax id and name seen on
    past invoices (read from the stored trace). Flags: bank shared by two vendors, a bank that is not the vendor's
    master account, a tax id attached to two different vendor names. Master data is never updated from an invoice."""
    try:
        import networkx as nx
    except ImportError as e:
        raise Unavailable("networkx not installed") from e
    if not ctx.vendor:
        return
    vid, inv = ctx.vendor["vendor_id"], ctx.invoice
    G = nx.Graph()
    for v in db.vendors(con):
        G.add_edge(("vendor", v["vendor_id"]), ("bank", digits(v["bank_account"])), src="master")
        G.add_edge(("vendor", v["vendor_id"]), ("tax", v["tax_id"].upper()), src="master")
        if v["email_domain"]:
            G.add_edge(("vendor", v["vendor_id"]), ("email", v["email_domain"].lower()), src="master")
        for n in [v["name"], *_aliases(v)]:
            G.add_edge(("tax", v["tax_id"].upper()), ("name", norm_name(n)), src="master")
    for h in db.history(con):  # seed history has no trace and adds nothing; real runs do
        f = (json.loads(h["trace"]) if h.get("trace") else {}).get("fields", {})
        b, t, n = digits((f.get("bank_account") or {}).get("value")), (f.get("vendor_tax_id") or {}).get("value"), (f.get("vendor_name") or {}).get("value")
        if b and h["vendor_id"]:
            G.add_edge(("vendor", h["vendor_id"]), ("bank", b), src="history")
        if t and n:
            G.add_edge(("tax", t.upper()), ("name", norm_name(n)), src="history")
    acct = digits(inv.v("bank_account"))
    tax, name = (inv.v("vendor_tax_id") or "").upper(), norm_name(inv.v("vendor_name"))
    if tax and name:
        G.add_edge(("tax", tax), ("name", name), src="invoice")
    for dom in [n for n in G if n[0] == "email" and sum(1 for x in G[n] if x[0] == "vendor") > 1]:
        ctx.add(S, "SHARED_IDENTIFIER", "WARN", f"Email domain {dom[1]} is used by several vendors.")
    if tax and ("tax", tax) in G:
        names = {n[1] for n in G[("tax", tax)] if n[0] == "name"}
        if len(names) > 1:  # master name + aliases of one vendor are normally several names; only flag a name outside them
            known = {norm_name(n) for n in [ctx.vendor["name"], *_aliases(ctx.vendor)]}
            odd = sorted(names - known)
            if odd:
                ctx.add(S, "SHARED_IDENTIFIER", "FAIL", f"Tax ID {tax} is linked to a different vendor name: {', '.join(odd)}.",
                        Decision.NEEDS_REVIEW, "fraud_review", kind="tax_id_names")
    if not acct:
        ctx.add(S, "BANK_NOT_ON_INVOICE", "INFO", "No bank details printed; payment uses master record.")
        return
    bank = next((n for n in G if n[0] == "bank" and n[1].endswith(acct[-4:])), ("bank", acct))
    owners = {x[1] for x in G[bank] if x[0] == "vendor"} if bank in G else set()
    master = digits(ctx.vendor["bank_account"])
    others = sorted(owners - {vid})
    if others:
        ctx.add(S, "SHARED_IDENTIFIER", "FAIL", f"Bank account ending {acct[-4:]} is also linked to vendor(s) {', '.join(others)}.",
                Decision.BLOCKED, "fraud_review", kind="shared_bank", vendors=others)
    if master.endswith(acct[-4:]):
        ctx.add(S, "BANK_MATCH", "PASS", f"Bank account ending {acct[-4:]} matches master.")
    else:
        ctx.add(S, "BANK_ACCOUNT_MISMATCH", "FAIL", f"Invoice asks for payment to account ending {acct[-4:]}; approved master account ends "
                f"{master[-4:]} (new bank for an existing vendor). Verify via an independently known vendor contact.",
                Decision.BLOCKED, "treasury", invoice_last4=acct[-4:], master_last4=master[-4:])


VENDOR = {"dense": resolve_vendor_dense, "graph": check_identity_graph}
