"""T0.1 pipeline skeleton (T0.4 baseline = BASELINE_A016 below). Runs one file through the 8 slots. Each slot implementation is chosen by config (experiment_tree.md).
on_event(dict) receives stage start/finish events for the live run view."""
import json
import os
import time
from decimal import Decimal

from . import confidence, db, extract, ingest, po_match, policy, validate, vendor_dup
from .models import Context, Decision, Document

DEFAULT = {  # the configuration the evaluation picks (see eval/FINAL_RANKING.md, eval/PIPELINES.md)
    # Pipeline A = AP_EXTRACTOR=regex (no AI). Pipeline B = AP_EXTRACTOR=hybrid | llm_gemini | llm_groq (free-tier LLM APIs).
    "parser": "pymupdf", "segmenter": "rules", "sentinel": True, "extractor": os.getenv("AP_EXTRACTOR", "regex"), "confidence": "self",
    "secondary_parser": None, "conf_gate": "fixed", "math": "regime_search", "beam": True, "dedup": "classified",
    "implied": "evidence", "sim": "rapidfuzz", "lines": "milp", "policy": "edgecase",
    "vendor": "rules", "po_agent": None, "ocr": "rapidocr",
}
BASELINE_A016 = DEFAULT | {  # collection.md spec, run with the extractor we have (no API key)
    "segmenter": "single", "sentinel": False, "math": "tax_mode", "beam": False, "dedup": "a016", "implied": "a016",
    "lines": "header", "policy": "a016",
}


def _register_leaves():
    """Plug the experiment leaves (ap/leaves) into the slot registries. Leaves import heavy libraries lazily, so this
    is cheap; a leaf whose dependency is missing raises ingest.Unavailable only when selected."""
    from .leaves import confidence_ml, llm_checks, parse_ml, policy_ml, segment_ml, three_way, vendor_ml
    ingest.SEGMENTERS.update(segment_ml.SEGMENTERS)
    ingest.PARSERS.update(parse_ml.PARSERS)
    ingest.OCRS.update(parse_ml.OCRS)
    confidence.CONFIDENCE.update(confidence_ml.CONFIDENCE)
    validate.MATH.update(llm_checks.MATH)
    po_match.LINES.update(three_way.LINES)
    # each vendor leaf replaces one half of the stage; the other half stays built-in
    VENDOR["dense"] = lambda ctx, con: (vendor_ml.resolve_vendor_dense(ctx, con), vendor_dup.check_bank(ctx, con))
    VENDOR["graph"] = lambda ctx, con: (vendor_dup.resolve_vendor(ctx, con), vendor_ml.check_identity_graph(ctx, con))
    GATES.update(confidence_ml.GATES)
    POLICIES["blackbox"] = policy_ml.decide_blackbox
    AGENTS.update(llm_checks.AGENTS)
    try:
        from .leaves import extract_ml
        extract.EXTRACTORS.update(extract_ml.EXTRACTORS)
    except ImportError:
        pass


VENDOR = {"rules": None}          # None = built-in resolve_vendor + check_bank
GATES = {"fixed": None, "dollar": None}  # None = built-in confidence.gate
POLICIES = {}                     # extra pre-resolution policy hooks (T8.2)
AGENTS = {}                       # T7.6 suggestion-only agents, run after PO matching
_register_leaves()

STAGES = ["ingest", "extract", "confidence", "vendor", "validation", "duplicates", "po_match", "decision"]


def _stage(ctx, name, fn, on_event):
    t = time.perf_counter()
    n0 = len(ctx.findings)
    if on_event:
        on_event({"type": "stage", "stage": name, "status": "RUNNING"})
    fn()
    new = ctx.findings[n0:]
    status = "FAIL" if any(f.status == "FAIL" for f in new) else "WARN" if any(f.status == "WARN" for f in new) else "PASS"
    rec = {"stage": name, "status": status, "ms": round((time.perf_counter() - t) * 1000, 1),
           "findings": [{"code": f.code, "status": f.status, "message": f.message, "outcome": f.outcome.value if f.outcome else None}
                        for f in new]}
    ctx.stage_log.append(rec)
    if on_event:
        on_event({"type": "stage", **rec})


def run_file(data: bytes, name: str, con, cfg=None, pol=None, on_event=None, commit=True) -> list[Context]:
    cfg = DEFAULT | (cfg or {})
    from corpus.seed import POLICY
    pol = pol or POLICY
    t = time.perf_counter()
    try:
        docs = ingest.ingest(data, name, cfg["parser"], cfg["segmenter"], cfg["sentinel"], cfg["ocr"])
    except ingest.IngestError as e:
        ctx = Context(Document(name, "", []))
        ctx.add("ingest", str(e).split(":")[0], "FAIL", str(e), Decision.FAILED, "ap_clerk")
        ctx.decision, ctx.explanation = Decision.FAILED, f"{name}: could not be read ({e}). Request a new copy; nothing was approved."
        ctx.stage_log.append({"stage": "ingest", "status": "FAIL", "ms": round((time.perf_counter() - t) * 1000, 1),
                              "findings": [{"code": ctx.findings[0].code, "status": "FAIL", "message": str(e), "outcome": "PROCESSING_FAILED"}]})
        if on_event:
            on_event({"type": "stage", **ctx.stage_log[-1]})
            on_event({"type": "done", "decision": ctx.decision.value, "explanation": ctx.explanation})
        return [ctx]
    secondary_pages = None
    if cfg["confidence"] == "agreement":
        secondary_pages = ingest.ingest(data, name, cfg.get("secondary_parser") or "docling", cfg["segmenter"], cfg["sentinel"], cfg["ocr"])
    out = []
    for di, doc in enumerate(docs):
        ctx = Context(doc)
        ctx.stage_log.append({"stage": "ingest", "status": "WARN" if doc.flags else "PASS", "ms": round((time.perf_counter() - t) * 1000, 1),
                              "findings": [{"code": "DOCUMENT", "status": "INFO", "outcome": None,
                                            "message": f"{doc.segment}; {', '.join(p.modality.lower() for p in doc.pages)} "
                                                       f"page(s){'; flags: ' + ', '.join(doc.flags) if doc.flags else ''}"}]})
        if on_event:
            on_event({"type": "document", "index": di, "count": len(docs), "segment": doc.segment, "flags": doc.flags})
            on_event({"type": "stage", **ctx.stage_log[-1]})
        out.append(_run_doc(ctx, con, cfg, pol, on_event, secondary_pages[di] if secondary_pages and di < len(secondary_pages) else None, commit))
    return out


def _run_doc(ctx: Context, con, cfg, pol, on_event, secondary_doc, commit):
    ex = extract.EXTRACTORS[cfg["extractor"]]
    sec = {}

    def do_extract():
        ctx.invoice = ex(ctx.doc)
        if secondary_doc is not None:
            sec["inv"] = ex(secondary_doc)
        got = {k: str(v.value) for k, v in ctx.invoice.fields.items() if v.value not in (None, [])}
        for w in ctx.invoice.warnings:
            ctx.add("extract", "EXTRACTION_CORRECTED", "WARN", w)
        ctx.add("extract", "EXTRACTED", "PASS", f"{len(got)} fields, {len(ctx.invoice.lines)} line items via {ctx.invoice.extractor}.", fields=got)

    _stage(ctx, "extract", do_extract, on_event)
    _stage(ctx, "confidence", lambda: confidence.CONFIDENCE[cfg["confidence"]](ctx, sec.get("inv")), on_event)

    def do_vendor():
        leaf = VENDOR[cfg["vendor"]]
        if leaf is None:
            vendor_dup.resolve_vendor(ctx, con)
            vendor_dup.check_bank(ctx, con)
        else:
            leaf(ctx, con)
    _stage(ctx, "vendor", do_vendor, on_event)

    def do_validate():
        validate.doc_type(ctx)
        validate.normalise(ctx)
        validate.completeness(ctx)
        validate.buyer_entity(ctx)
        validate.line_math(ctx)
        validate.MATH[cfg["math"]](ctx)
        if cfg["beam"]:
            validate.ocr_beam(ctx)
        g = GATES[cfg["conf_gate"]]
        if g is None:
            confidence.gate(ctx, cfg["conf_gate"], pol["min_field_conf"])
        else:
            g(ctx, pol["min_field_conf"])
    _stage(ctx, "validation", do_validate, on_event)
    _stage(ctx, "duplicates", lambda: vendor_dup.DEDUP[cfg["dedup"]](ctx, con), on_event)

    def do_po():
        po_match.identify(ctx, con, cfg["implied"], cfg["sim"], pol)
        po_match.LINES[cfg["lines"]](ctx, con, pol, cfg["sim"])
        po_match.capacity(ctx, con, pol)
        if cfg["po_agent"]:
            AGENTS[cfg["po_agent"]](ctx, con, pol, cfg["sim"])
    _stage(ctx, "po_match", do_po, on_event)

    def do_decide():
        if cfg["policy"] in POLICIES:
            POLICIES[cfg["policy"]](ctx, pol)
        policy.decide(ctx, "edgecase" if cfg["policy"] in POLICIES else cfg["policy"], pol)
        if commit:
            _commit(ctx, con, pol)
    _stage(ctx, "decision", do_decide, on_event)
    if on_event:
        on_event({"type": "done", "decision": ctx.decision.value, "explanation": ctx.explanation, "invoice_id": ctx.invoice_id})
    return ctx


def _recheck(pol):
    """Inside BEGIN IMMEDIATE: a concurrent run may have committed the same invoice or consumed the PO (L7/L8)."""
    def check(con, row):
        if row["decision"] != "APPROVED":
            return row["decision"], None
        if row["norm_no"]:
            for r in con.execute("SELECT id, invoice_date FROM invoices WHERE vendor_id=? AND norm_no=? AND decision IN "
                                 "('APPROVED','NEEDS_REVIEW') AND id IS NOT ?", (row["vendor_id"], row["norm_no"], row.get("id"))):
                gap = vendor_dup._days(r["invoice_date"], row["invoice_date"])
                if gap is None or gap <= 300:  # same financial-year rule as dup_classified (E14)
                    return "DUPLICATE", "CONCURRENT_DUPLICATE"
        parts = json.loads(row["po_alloc"]) if row.get("po_alloc") else ({row["po_id"]: row["net"]} if row["po_id"] and row["net"] else {})
        for po_id, net in parts.items():
            p = db.po(con, po_id)
            if not p:
                continue
            committed = db.committed(con, po_id, exclude_id=row.get("id"))
            remaining = p["amount"] - committed
            tol = min(abs(remaining) * pol["tolerance_pct"], pol["tolerance_abs"])
            if Decimal(net) - remaining > tol:
                return "BLOCKED", "CONCURRENT_CAPACITY_EXCEEDED"
        return row["decision"], None
    return check


def _commit(ctx: Context, con, pol):
    from .money import loose_invoice_no, norm_invoice_no
    inv = ctx.invoice
    no = inv.v("invoice_number")
    row = dict(file_sha256=vendor_dup.doc_key(ctx.doc), file_name=ctx.doc.file_name, vendor_id=(ctx.vendor or {}).get("vendor_id"),
               invoice_number=no, norm_no=norm_invoice_no(no), loose_no=loose_invoice_no(no), invoice_date=inv.v("invoice_date"),
               billing_period=inv.v("billing_period"),
               po_id=(ctx.po["components"][0]["po_id"] if "components" in ctx.po else ctx.po["po_id"]) if ctx.po and ctx.po_match_type != "NONE" else None,
               po_alloc=json.dumps(ctx.po["allocation"]) if ctx.po and ctx.po.get("allocation") else None,
               net=str(ctx.net_amount) if ctx.net_amount is not None else None, total=str(inv.v("total")) if inv.v("total") is not None else None,
               currency=inv.v("currency"), decision=ctx.decision.value,
               reason_codes=json.dumps([f.code for f in ctx.findings if f.status == "FAIL"]), explanation=ctx.explanation,
               lines_sig=vendor_dup.lines_sig(inv), route_to=ctx.route_to, trace=json.dumps(trace(ctx), default=str),
               lines_json=json.dumps([{"description": l.description, "qty": str(l.qty)} for l in inv.lines if l.qty is not None]))
    row = db.commit(con, row, _recheck(pol))
    ctx.invoice_id = row["id"]
    if row["decision"] != ctx.decision.value:
        extra = json.loads(row["reason_codes"])[-1]
        ctx.add("decision", extra, "FAIL", "Another invoice was committed against this PO/number while this one was processing; "
                "re-checked under lock.", Decision(row["decision"]))
        ctx.decision = Decision(row["decision"])


def _routing(ctx):
    """T8.4 owner / queue / SLA for the decision (ap/leaves/policy_ml.route)."""
    from .leaves.policy_ml import route
    return route(ctx) if ctx.decision else None


def trace(ctx: Context) -> dict:
    inv = ctx.invoice
    return {
        "file": ctx.doc.file_name, "segment": ctx.doc.segment, "flags": ctx.doc.flags,
        "decision": ctx.decision.value if ctx.decision else None, "route_to": ctx.route_to, "explanation": ctx.explanation,
        "fixes": ctx.fixes, "stages": ctx.stage_log, "routing": _routing(ctx),
        "fields": {k: {"value": v.value, "quote": v.quote, "page": v.page, "conf": v.calibrated if v.calibrated is not None else v.conf}
                   for k, v in (inv.fields.items() if inv else [])},
        "lines": [{"description": l.description, "qty": l.qty, "unit_price": l.unit_price, "amount": l.amount} for l in (inv.lines if inv else [])],
        "tax_inclusive": inv.tax_inclusive if inv else None, "doc_type": inv.doc_type if inv else None,
        "vendor": {k: ctx.vendor[k] for k in ("vendor_id", "name", "status")} if ctx.vendor else None,
        "po": {"po_id": ctx.po["po_id"], "amount": ctx.po["amount"], "committed": ctx.po["committed"], "remaining": ctx.po["remaining"],
               "lines": [{k: l[k] for k in ("description", "qty", "unit_price", "amount")} for l in ctx.po["lines"]]} if ctx.po else None,
        "po_match_type": ctx.po_match_type, "po_candidates": ctx.po_candidates,
        "net_amount": ctx.net_amount,
        "findings": [{"stage": f.stage, "code": f.code, "status": f.status, "outcome": f.outcome.value if f.outcome else None,
                      "message": f.message, "route_to": f.route_to, "data": f.data} for f in ctx.findings],
    }
