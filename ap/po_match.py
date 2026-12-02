"""SP7: PO identification, line reconciliation, cumulative capacity.
Implied-PO leaves: none (T7.1), a016 (T7.2), evidence (edgecase.md multi-signal ranking).
Similarity leaves: rapidfuzz (T7.3), tfidf (T7.4 stand-in), sbert (T7.4, sentence-transformers).
Line leaves: header (T7.1), greedy (T7.3), milp (T7.5 / research D1)."""
import os
import re
from decimal import Decimal

import numpy as np
from rapidfuzz import fuzz

from . import db
from .ingest import Unavailable
from .models import Context, Decision
from .money import q

S = "po_match"


# ---------------- description similarity (0..1)
def _sq(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def sim_rapidfuzz(a: str, b: str) -> float:
    """Token-set ratio, plus a squashed comparison so OCR-merged words ('Gardenmaintenance') still match."""
    return max(fuzz.token_set_ratio(a.lower(), b.lower()), fuzz.ratio(_sq(a), _sq(b)), fuzz.partial_ratio(_sq(b), _sq(a)) * 0.95) / 100


def sim_tfidf(a: str, b: str) -> float:
    from sklearn.feature_extraction.text import TfidfVectorizer
    m = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 4)).fit_transform([a.lower(), b.lower()])
    return float((m[0] @ m[1].T).toarray()[0, 0])


_SBERT = None


def sim_sbert(a: str, b: str) -> float:
    global _SBERT
    if _SBERT is None:
        if not os.getenv("ALLOW_HF_DOWNLOAD"):
            raise Unavailable("set ALLOW_HF_DOWNLOAD=1 to fetch all-MiniLM-L6-v2 (90 MB)")
        from sentence_transformers import SentenceTransformer
        _SBERT = SentenceTransformer(os.getenv("SIM_EMBED_MODEL", "all-MiniLM-L6-v2"))
    e = _SBERT.encode([a, b], normalize_embeddings=True)
    return float(e[0] @ e[1])


SIM = {"rapidfuzz": sim_rapidfuzz, "tfidf": sim_tfidf, "sbert": sim_sbert}


# ---------------- PO identification
def identify(ctx: Context, con, implied="evidence", sim="rapidfuzz", policy=None):
    inv = ctx.invoice
    refs = inv.v("po_refs") or []
    if len(refs) > 1:
        return _identify_multi(ctx, con, refs)
    if refs:
        po = db.po(con, refs[0])
        if not po:
            ctx.add(S, "PO_NOT_FOUND", "FAIL", f"{refs[0]} does not exist in the PO register.", Decision.NEEDS_REVIEW, "buyer")
            return
        if ctx.vendor and po["vendor_id"] != ctx.vendor["vendor_id"]:
            ctx.add(S, "PO_VENDOR_MISMATCH", "FAIL", f"{po['po_id']} belongs to vendor {po['vendor_id']}, not {ctx.vendor['name']}.",
                    Decision.BLOCKED, "buyer")
            ctx.po, ctx.po_match_type = po, "EXPLICIT"
            return
        if po["status"] in ("CLOSED", "CANCELLED"):
            ctx.add(S, "PO_CLOSED", "FAIL", f"{po['po_id']} is {po['status']}.", Decision.BLOCKED, "buyer")
        ctx.po, ctx.po_match_type = po, "EXPLICIT"
        ctx.add(S, "PO_FOUND", "PASS", f"{po['po_id']} referenced on invoice; {po['description']}.")
        _retrospective(ctx)
        return
    if not ctx.vendor:
        return
    if implied == "none":
        ctx.add(S, "NO_PO_REFERENCE", "FAIL", "No PO number on invoice.", Decision.NEEDS_REVIEW, "buyer")
        return
    simf = SIM[sim]
    desc = " ".join(l.description for l in inv.lines)
    cands = []
    for po in db.open_pos(con, ctx.vendor["vendor_id"]):
        rem = po["remaining"]
        net = ctx.net_amount
        if implied == "a016":
            if net is None or rem <= 0:
                a = 0.0
            elif abs(net - rem) / rem <= Decimal("0.02"):
                a = 1.0
            elif net < rem:
                a = 0.6 + 0.4 * float(net / rem)
            else:
                a = max(0.0, 1 - float((net - rem) / rem))
            d = simf(desc, " ".join([po["description"]] + [l["description"] for l in po["lines"]])) if desc else 0
            score = 0.55 * a + 0.45 * d if desc else a
            signals = {"amount": round(a, 2), "description": round(d, 2)}
        else:  # evidence: product, qty, unit price per line + amount vs remaining
            line_hits = []
            for il in inv.lines:
                best = max(((simf(il.description, pl["description"]), pl) for pl in po["lines"]), key=lambda t: t[0], default=(0, None))
                s, pl = best
                qty_ok = pl is not None and il.qty is not None and il.qty <= pl["qty"]
                price_ok = pl is not None and il.unit_price is not None and abs(il.unit_price - pl["unit_price"]) <= pl["unit_price"] * Decimal("0.02")
                line_hits.append(s * (0.6 + 0.2 * qty_ok + 0.2 * price_ok))
            d = sum(line_hits) / len(line_hits) if line_hits else 0
            a = 0.0 if net is None or rem <= 0 else max(0.0, 1 - abs(float((net - rem) / rem))) if net > rem else 1.0
            score = 0.7 * d + 0.3 * a
            signals = {"product_qty_price": round(d, 2), "amount_fits_remaining": round(a, 2)}
        cands.append({"po_id": po["po_id"], "score": round(score, 3), "signals": signals, "description": po["description"], "po": po})
    cands.sort(key=lambda c: -c["score"])
    ctx.po_candidates = [{k: v for k, v in c.items() if k != "po"} for c in cands[:5]]
    pol = policy or {}
    min_s, margin = pol.get("implied_min_score", 0.75), pol.get("implied_margin", 0.15)
    if not cands or cands[0]["score"] < min_s:
        ctx.add(S, "NO_PO_FOUND", "FAIL", "No PO reference and no open PO for this vendor matches the invoice.", Decision.NEEDS_REVIEW, "buyer")
        return
    tied = [c for c in cands if cands[0]["score"] - c["score"] < margin]
    if len(tied) > 1:
        ctx.add(S, "PO_AMBIGUOUS", "FAIL",
                f"No PO number; {len(tied)} open POs are equally plausible ({', '.join(c['po_id'] for c in tied)}). "
                "Finding a relevant PO is not finding the correct PO: buyer must confirm.", Decision.NEEDS_REVIEW, "buyer",
                candidates=[c["po_id"] for c in tied])
        return
    ctx.po, ctx.po_match_type = cands[0]["po"], "IMPLIED"
    _retrospective(ctx)
    second = cands[1]["score"] if len(cands) > 1 else 0
    ctx.add(S, "PO_IMPLIED", "WARN", f"No PO number; {ctx.po['po_id']} uniquely matches (score {cands[0]['score']:.2f}, next {second:.2f}).",
            None, "buyer", score=cands[0]["score"], margin=round(cands[0]["score"] - second, 3))


def _identify_multi(ctx, con, refs):
    """F5: one invoice billing several POs. All must exist, belong to the vendor and be open; lines are then allocated
    to the PO whose lines they match, and capacity is checked per PO."""
    pos = []
    for r in refs:
        po = db.po(con, r)
        if not po:
            ctx.add(S, "PO_NOT_FOUND", "FAIL", f"{r} does not exist in the PO register.", Decision.NEEDS_REVIEW, "buyer")
            return
        if ctx.vendor and po["vendor_id"] != ctx.vendor["vendor_id"]:
            ctx.add(S, "PO_VENDOR_MISMATCH", "FAIL", f"{po['po_id']} belongs to vendor {po['vendor_id']}.", Decision.BLOCKED, "buyer")
            ctx.po, ctx.po_match_type = po, "EXPLICIT"
            return
        if po["status"] in ("CLOSED", "CANCELLED"):
            ctx.add(S, "PO_CLOSED", "FAIL", f"{po['po_id']} is {po['status']}.", Decision.BLOCKED, "buyer")
        pos.append(po)
    if len({p["currency"] for p in pos}) > 1:
        ctx.add(S, "MULTIPLE_POS", "FAIL", "Referenced POs are in different currencies.", Decision.NEEDS_REVIEW, "buyer")
        return
    ctx.po = {"po_id": "+".join(p["po_id"] for p in pos), "components": pos, "vendor_id": pos[0]["vendor_id"],
              "currency": pos[0]["currency"], "status": "OPEN", "po_date": max(p["po_date"] for p in pos),
              "description": " + ".join(p["description"] for p in pos), "lines": [l for p in pos for l in p["lines"]],
              "amount": sum(p["amount"] for p in pos), "committed": sum(p["committed"] for p in pos),
              "remaining": sum(p["remaining"] for p in pos)}
    ctx.po_match_type = "EXPLICIT"
    ctx.add(S, "PO_FOUND", "PASS", f"Invoice bills {len(pos)} POs: {ctx.po['po_id']}; lines allocated per PO.")
    _retrospective(ctx)


def _retrospective(ctx):
    """F11: an invoice dated before its PO means goods/services were ordered without authorisation."""
    d, pd = ctx.invoice.v("invoice_date"), ctx.po.get("po_date")
    if d and pd and d < pd:
        ctx.add(S, "RETROSPECTIVE_PO", "FAIL", f"Invoice dated {d} but {ctx.po['po_id']} was raised on {pd}: retrospective PO "
                "needs approval under the after-the-fact PO policy.", Decision.NEEDS_REVIEW, "buyer")


# ---------------- currency + cumulative capacity
def capacity(ctx: Context, con, policy):
    po, net = ctx.po, ctx.net_amount
    if not po or net is None or any(f.code == "PO_VENDOR_MISMATCH" for f in ctx.findings):
        return
    cur = ctx.invoice.v("currency")
    if cur and cur != po["currency"]:
        ctx.add(S, "CURRENCY_MISMATCH", "FAIL", f"Invoice in {cur}, PO in {po['currency']}; no FX policy configured, amounts not compared.",
                Decision.NEEDS_REVIEW, "ap_clerk")
        return
    # a duplicate/revision is compared against the PO *without* the original it repeats or replaces
    frt = ctx.invoice.v("freight")
    if frt and not any(re.search(r"freight|shipping|delivery|transport", l["description"], re.I) for l in po["lines"]):
        ctx.add(S, "UNAUTHORISED_CHARGE", "FAIL", f"Freight {frt} charged but {po['po_id']} has no freight line.",
                Decision.NEEDS_REVIEW, "buyer", amount=str(frt))
    if "components" in po:
        for comp, part in allocate(ctx):
            _capacity_one(ctx, con, policy, comp, part)
        return
    _capacity_one(ctx, con, policy, po, net)


def allocate(ctx) -> list:
    """Split the invoice net across PO components by which component's lines each invoice line matches best."""
    comps = ctx.po["components"]
    out = {c["po_id"]: Decimal(0) for c in comps}
    by_id = {c["po_id"]: c for c in comps}
    for l, net_amt, _ in _net_lines(ctx):
        best = max(((sim_rapidfuzz(l.description, pl["description"]), pl["po_id"]) for pl in ctx.po["lines"]), default=(0, comps[0]["po_id"]))
        out[best[1]] += net_amt or 0
    rest = (ctx.net_amount or 0) - sum(out.values())  # discount / rounding not attributable to a line
    out[comps[0]["po_id"]] += rest
    ctx.po["allocation"] = {k: str(v) for k, v in out.items()}
    return [(by_id[k], v) for k, v in out.items()]


def _capacity_one(ctx, con, policy, po, net):
    revised = next((f for f in ctx.findings if f.code in ("DUPLICATE_REVISION", "DUPLICATE_CONFIRMED", "DUPLICATE_SUSPECTED")), None)
    committed = db.committed(con, po["po_id"], exclude_id=revised.data.get("match_id") if revised else None)
    remaining = po["amount"] - committed
    tol = min(remaining.copy_abs() * policy["tolerance_pct"], policy["tolerance_abs"])
    over = net - remaining
    held = db.held(con, po["po_id"])
    info = dict(po_amount=str(po["amount"]), committed=str(committed), remaining=str(remaining), invoice_net=str(net),
                over=str(max(over, Decimal(0))), tolerance=str(q(tol)), held=str(held))
    if over <= 0:
        ctx.add(S, "WITHIN_PO_BALANCE", "PASS", f"Net {net} within remaining {remaining} of {po['po_id']} ({po['amount']} - {committed} committed).", **info)
        if held and net > remaining - held:
            ctx.add(S, "PENDING_HOLD_CONTENTION", "WARN", f"{held} is held on this PO; approving now leaves too little for the held invoices.", **info)
    elif over <= tol:
        ctx.add(S, "WITHIN_TOLERANCE", "WARN", f"Net {net} exceeds remaining {remaining} by {over} (tolerance {q(tol)}).", **info)
    else:
        # a revision, or an overage caused by an unauthorised extra line/charge, needs a person rather than a hard block
        soft = revised or any(f.code in ("UNAUTHORISED_LINE", "UNAUTHORISED_CHARGE") for f in ctx.findings)
        sev = Decision.NEEDS_REVIEW if soft else Decision.BLOCKED
        code = "PO_CUMULATIVE_LIMIT_EXCEEDED" if committed > 0 else "AMOUNT_EXCEEDS_PO"
        ctx.add(S, code, "FAIL", f"{po['po_id']} authorises {po['amount']}; {committed} already committed; this invoice's net {net} "
                f"exceeds the remaining {remaining} by {over} (tolerance {q(tol)}).", sev, "budget_owner", **info)


# ---------------- line reconciliation
def _net_lines(ctx):
    """Invoice lines as (line, net amount, net unit price). Same description on several lines (G9) is merged; zero-value
    lines (free samples, G13) are left out of PO matching."""
    from .models import LineItem
    inv = ctx.invoice
    rate = inv.v("tax_rate") or Decimal(18)
    f = (lambda a: q(a / (1 + rate / 100))) if inv.tax_inclusive else (lambda a: a)
    merged: dict[str, LineItem] = {}
    for l in inv.lines:
        if l.amount is not None and l.amount == 0:
            continue
        k = " ".join(l.description.lower().split())
        if k in merged and None not in (merged[k].qty, l.qty, merged[k].amount, l.amount):
            m = merged[k]
            merged[k] = LineItem(m.description, m.qty + l.qty, m.unit_price, m.amount + l.amount, m.sku, m.page, min(m.conf, l.conf))
        else:
            merged[k] = l
    return [(l, f(l.amount) if l.amount is not None else None, f(l.unit_price) if l.unit_price is not None else None)
            for l in merged.values()]


def _free_items(ctx):
    free = [l.description for l in ctx.invoice.lines if l.amount is not None and l.amount == 0]
    if free:
        ctx.add(S, "FREE_ITEM", "INFO", f"Zero-value line(s) not matched to the PO: {', '.join(free)}.")


def lines_header(ctx, con, policy, sim="rapidfuzz"):
    """T7.1: no line comparison; only header totals (capacity) are checked."""


def lines_greedy(ctx, con, policy, sim="rapidfuzz"):
    """T7.3: each invoice line -> most similar PO line; compare qty and unit price."""
    if not ctx.po or not ctx.invoice.lines:
        return
    simf, tol = SIM[sim], policy["line_price_tolerance_pct"]
    for l, net_amt, net_price in _net_lines(ctx):
        s, pl = max(((simf(l.description, p["description"]), p) for p in ctx.po["lines"]), key=lambda t: t[0])
        if s < 0.6:
            ctx.add(S, "UNAUTHORISED_LINE", "FAIL", f"'{l.description}' has no matching PO line.", Decision.NEEDS_REVIEW, "buyer")
            continue
        _price_qty(ctx, l, net_price, pl, tol, con)
    _free_items(ctx)


def _price_qty(ctx, l, net_price, pl, tol, con=None):
    qty, price = l.qty, net_price
    pack = pl.get("pack") or 1
    if pack > 1 and price is not None and qty is not None and abs(price * pack - pl["unit_price"]) <= pl["unit_price"] * tol:
        qty, price = qty / pack, price * pack  # C8: invoice in pieces, PO in packs of `pack`
        ctx.add(S, "UOM_CONVERTED", "INFO", f"'{l.description}': {l.qty} units = {qty:g} x {pl['description']} (pack of {pack}).")
    if price is not None and price - pl["unit_price"] > pl["unit_price"] * tol:  # paying more than agreed
        ctx.add(S, "LINE_PRICE_VARIANCE", "FAIL", f"'{l.description}': unit price {price} vs PO {pl['unit_price']} "
                f"({(price - pl['unit_price']) / pl['unit_price']:+.1%}).", Decision.NEEDS_REVIEW, "buyer",
                po_line=pl["description"], diff=str((price - pl["unit_price"]) * (qty or 1)))
    elif price is not None and pl["unit_price"] - price > pl["unit_price"] * tol:
        ctx.add(S, "FAVOURABLE_PRICE", "INFO", f"'{l.description}': {price} below PO {pl['unit_price']} (partial or discounted billing).")
    if qty is not None and qty > pl["qty"]:
        ctx.add(S, "LINE_QTY_EXCEEDS_PO", "FAIL", f"'{l.description}': qty {qty:g} > PO qty {pl['qty']}.", Decision.NEEDS_REVIEW, "buyer")
    elif qty is not None and con is not None:
        prior = db.committed_line_qty(con, pl["po_id"], pl["description"])
        if prior and prior + qty > pl["qty"]:  # I4: several invoices together exceed the PO line quantity
            ctx.add(S, "LINE_QTY_CUMULATIVE_EXCEEDED", "FAIL", f"'{l.description}': {prior:g} already approved + {qty:g} now "
                    f"> PO line qty {pl['qty']:g}.", Decision.BLOCKED, "budget_owner", prior=str(prior))


def lines_milp(ctx, con, policy, sim="rapidfuzz"):
    """T7.5 (research D1): MILP assignment of invoice lines to PO lines. One invoice line may cover several PO
    lines (bundle), but only PO lines its description gives evidence for (similarity >= 0.6). Minimises
    dissimilarity + amount residual. Unmatched PO lines on a bundle = missing components."""
    if not ctx.po or not ctx.invoice.lines:
        return
    from scipy.optimize import Bounds, LinearConstraint, milp
    simf, tol = SIM[sim], policy["line_price_tolerance_pct"]
    _free_items(ctx)
    il, pls = _net_lines(ctx), ctx.po["lines"]
    S_ = np.array([[max(simf(l.description, p["description"]), simf(p["description"], l.description)) for p in pls] for l, _, _ in il])
    unmatched = [il[i][0].description for i in range(len(il)) if not (S_[i] >= 0.6).any()]
    for d in unmatched:  # G1/G4: a line the PO does not authorise
        ctx.add(S, "UNAUTHORISED_LINE", "FAIL", f"'{d}' matches no line on {ctx.po['po_id']}.", Decision.NEEDS_REVIEW, "buyer")
    keep = [i for i in range(len(il)) if (S_[i] >= 0.6).any()]
    if not keep:
        return
    il, S_ = [il[i] for i in keep], S_[keep]
    n, m = len(il), len(pls)
    allowed = S_ >= 0.6
    nx = n * m
    # variables: x (n*m binary), r+ (n), r- (n)  ;  scale amounts to PO total
    scale = float(ctx.po["amount"]) or 1.0
    c = np.concatenate([(1 - S_).ravel(), np.full(2 * n, 5.0)])
    A, lb, ub = [], [], []
    for j in range(m):  # each PO line used at most once
        row = np.zeros(nx + 2 * n); row[[i * m + j for i in range(n)]] = 1; A.append(row); lb.append(0); ub.append(1)
    for i in range(n):  # each invoice line covers >= 1 PO line ; amount balance with residuals
        row = np.zeros(nx + 2 * n); row[i * m:(i + 1) * m] = 1; A.append(row); lb.append(1); ub.append(m)
        row = np.zeros(nx + 2 * n)
        row[i * m:(i + 1) * m] = [float(p["amount"]) / scale for p in pls]
        row[nx + i], row[nx + n + i] = -1, 1
        amt = float(il[i][1] or 0) / scale
        A.append(row); lb.append(amt); ub.append(amt)
    ubx = np.concatenate([allowed.ravel().astype(float), np.full(2 * n, np.inf)])
    integrality = np.concatenate([np.ones(nx), np.zeros(2 * n)])
    res = milp(c, constraints=LinearConstraint(np.array(A), lb, ub), integrality=integrality, bounds=Bounds(np.zeros(nx + 2 * n), ubx),
               options={"time_limit": 2})
    if res.x is None:
        ctx.add(S, "UNAUTHORISED_LINE", "FAIL", "Some invoice lines have no matching PO line.", Decision.NEEDS_REVIEW, "buyer",
                unmatched=[l.description for (l, _, _), ok in zip(il, allowed.any(1)) if not ok])
        return
    X = res.x[:nx].reshape(n, m).round().astype(bool)
    for i, (l, net_amt, net_price) in enumerate(il):
        cover = [pls[j] for j in range(m) if X[i, j]]
        if len(cover) == 1:
            _price_qty(ctx, l, net_price, cover[0], tol, con)
            continue
        covered = sum((p["amount"] for p in cover), Decimal(0))
        gap = (net_amt or 0) - covered
        names = ", ".join(p["description"] for p in cover)
        missing = [p["description"] for j, p in enumerate(pls) if not X[:, j].any()]
        if abs(gap) <= max(covered * tol, Decimal(1)):
            ctx.add(S, "BUNDLE_RECONCILED", "PASS", f"Bundle '{l.description}' (net {net_amt}) = PO lines {names} ({covered}).")
        else:
            ctx.add(S, "BUNDLE_COMPONENTS_MISSING", "FAIL", f"Bundle '{l.description}' net {net_amt}, but the components it names "
                    f"({names}) total {covered}. PO lines not evidenced: {', '.join(missing) or 'none'}.", Decision.NEEDS_REVIEW, "buyer",
                    missing=missing, gap=str(gap))


LINES = {"header": lines_header, "greedy": lines_greedy, "milp": lines_milp}
