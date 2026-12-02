"""T0.5 web app: live run view (SSE) + dashboard over the AP pipeline. Run: uvicorn app.main:app"""
import asyncio
import json
import logging
import os
import sys
import threading
import uuid
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import fitz  # noqa: E402
import httpx  # noqa: E402
from fastapi import FastAPI, File, HTTPException, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, Response, StreamingResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from ap import db, pipeline  # noqa: E402
from corpus.seed import HISTORY, POLICY, POS, VENDORS  # noqa: E402

DB_PATH = os.environ.get("AP_DB", str(ROOT / "data" / "ap.db"))
UPLOADS = Path(DB_PATH).parent / "uploads"
PDFS = ROOT / "corpus" / "pdfs"
EXTERNAL = ROOT / "corpus" / "external"  # a few documents from the external benchmark (IEB, CC-BY-4.0): unseen layouts
MAX_BYTES = 15 * 1024 * 1024
RUNS: dict[str, dict] = {}  # run_id -> {events: list, finished: bool, name, path}; list append is thread-safe

log = logging.getLogger(__name__)
app = FastAPI(title="Invoice processing")
# the four pipelines, selectable per run. Same 8 stages; only the reading step differs.
PIPELINES = {
    "rules": ("Rules only (no AI)", {"extractor": "regex"}),
    "rules_dual": ("Rules + second parser when the maths fails (no AI)", {"extractor": "regex", "parser": "selective_diff"}),
    "hybrid": ("Hybrid: rules, AI only when unsure (Gemini, Groq backup)", {"extractor": "hybrid"}),
    "consensus": ("Two readers: rules + AI with page images must agree", {"extractor": "consensus"}),
}
if os.getenv("AP_PIPELINES"):  # deployments may offer a subset, e.g. AP_PIPELINES=consensus
    PIPELINES = {k: v for k, v in PIPELINES.items() if k in os.getenv("AP_PIPELINES").split(",")}
DEFAULT_PIPELINE = os.getenv("AP_PIPELINE", "hybrid" if os.getenv("GEMINI_API_KEY") or os.getenv("GROQ_API_KEY") else "rules")
if DEFAULT_PIPELINE not in PIPELINES:  # the default must be one of the offered pipelines
    DEFAULT_PIPELINE = next(iter(PIPELINES))


def con():
    return db.connect(DB_PATH)


async def _keep_alive_loop(url: str, interval: int):
    target = f"{url.rstrip('/')}/health"
    async with httpx.AsyncClient(timeout=10.0) as client:
        while True:
            await asyncio.sleep(interval)
            try:
                resp = await client.get(target)
                log.debug("Keep-alive ping %s -> %s", target, resp.status_code)
            except asyncio.CancelledError:
                raise
            except Exception as ex:
                log.warning("Keep-alive ping failed for %s: %s", target, ex)


@app.on_event("startup")
async def startup():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    UPLOADS.mkdir(parents=True, exist_ok=True)
    c = con()
    if not c.execute("SELECT 1 FROM vendors LIMIT 1").fetchone():
        db.seed(c, VENDORS, POS, HISTORY)
    c.close()
    if not PDFS.exists() or not (ROOT / "corpus" / "manifest.json").exists():
        from corpus import generate
        generate.main()

    keep_alive_enabled = os.getenv("KEEP_ALIVE", "1").lower() not in ("0", "false", "no")
    keep_alive_url = (os.getenv("KEEP_ALIVE_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").strip()
    if keep_alive_enabled and keep_alive_url:
        interval = max(60, int(os.getenv("KEEP_ALIVE_INTERVAL", "600")))
        app.state.keep_alive_task = asyncio.create_task(_keep_alive_loop(keep_alive_url, interval))
    else:
        app.state.keep_alive_task = None


@app.on_event("shutdown")
async def shutdown():
    task = getattr(app.state, "keep_alive_task", None)
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


@app.get("/health")
def health():
    return {"status": "ok"}


# ---------- runs ----------
def _worker(run_id, data, name, pipe=None):
    run = RUNS[run_id]
    state = {"doc": 0}

    def on_event(e):
        if e.get("type") == "document":
            state["doc"] = e["index"]
        run["events"].append({**e, "doc": state["doc"]})

    c = con()
    try:
        ctxs = pipeline.run_file(data, name, c, cfg=PIPELINES[pipe or DEFAULT_PIPELINE][1], pol=POLICY, on_event=on_event)
        for i, ctx in enumerate(ctxs):
            run["events"].append({"type": "result", "doc": i, "invoice_id": ctx.invoice_id, "trace": pipeline.trace(ctx)})
    except Exception as ex:  # never leave the UI hanging
        run["events"].append({"type": "error", "message": f"Unexpected error: {ex}"})
    finally:
        c.close()
        run["events"].append({"type": "run_complete"})
        run["finished"] = True


def _pipe(p: str | None) -> str:
    if p and p not in PIPELINES:
        raise HTTPException(400, f"Unknown pipeline; choose one of {', '.join(PIPELINES)}")
    return p or DEFAULT_PIPELINE


def _start(data: bytes, name: str, pipe: str | None = None):
    run_id = uuid.uuid4().hex[:12]
    path = UPLOADS / f"{run_id}.pdf"
    path.write_bytes(data)
    try:
        with fitz.open(stream=data, filetype="pdf") as d:
            pages = d.page_count
    except Exception:
        pages = 0
    pipe = _pipe(pipe)
    RUNS[run_id] = {"events": [], "finished": False, "name": name, "path": path, "pipeline": pipe}
    threading.Thread(target=_worker, args=(run_id, data, name, pipe), daemon=True).start()
    return {"run_id": run_id, "name": name, "pages": pages, "pipeline": PIPELINES[pipe][0]}


@app.get("/api/pipelines")
def pipelines():
    return {"default": DEFAULT_PIPELINE, "options": [{"id": k, "label": v[0]} for k, v in PIPELINES.items()]}


@app.post("/api/runs", status_code=202)
async def upload(file: UploadFile = File(...), pipeline: str | None = None):
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File is larger than 15 MB.")
    if not (file.filename or "").lower().endswith(".pdf") or not data.startswith(b"%PDF"):
        raise HTTPException(400, "Please upload a PDF file.")
    return _start(data, file.filename, pipeline)


@app.get("/api/samples")
def samples():
    m = json.loads((ROOT / "corpus" / "manifest.json").read_text())
    if (EXTERNAL / "external.json").exists():
        m += json.loads((EXTERNAL / "external.json").read_text(encoding="utf-8"))
    return [{"file": x["file"], "scenario": x["scenario"], "edge": x["edge"],
             "expected": [e["decision"] for e in x["expect"]]} for x in m]


@app.post("/api/samples/{file}/run", status_code=202)
def run_sample(file: str, pipeline: str | None = None):
    p = PDFS / Path(file).name  # strip any path parts
    if not p.is_file():
        p = EXTERNAL / Path(file).name
    if not p.is_file():
        raise HTTPException(404, "Unknown sample")
    return _start(p.read_bytes(), p.name, pipeline)


@app.get("/api/runs/{run_id}/events")
async def events(run_id: str):
    run = RUNS.get(run_id)
    if not run:
        raise HTTPException(404, "Unknown run")

    async def gen():
        i = 0
        while True:
            evs = run["events"]
            while i < len(evs):
                e = evs[i]
                i += 1
                yield f"data: {json.dumps(e, default=str)}\n\n"
                if e["type"] == "run_complete":
                    return
            await asyncio.sleep(0.1)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/files/{run_id}")
def run_file(run_id: str):
    run = RUNS.get(run_id)
    if not run:
        raise HTTPException(404)
    return FileResponse(run["path"], media_type="application/pdf", filename=run["name"])


@app.get("/api/files/{run_id}/page/{n}.png")
def page_png(run_id: str, n: int):
    run = RUNS.get(run_id)
    if not run:
        raise HTTPException(404)
    try:
        with fitz.open(run["path"]) as d:
            png = d[n].get_pixmap(dpi=110).tobytes("png")
    except Exception:
        raise HTTPException(404, "Page not available")
    return Response(png, media_type="image/png", headers={"Cache-Control": "max-age=3600"})


# ---------- dashboard data ----------
def _rows(c, where="", args=()):
    sql = f"""SELECT i.id, i.file_name, i.invoice_number, i.vendor_id, COALESCE(v.name, '(unknown vendor)') vendor, i.invoice_date,
              i.po_id, i.net, i.total, i.currency, i.decision, i.reason_codes, i.explanation, i.route_to, i.created_at,
              (i.file_sha256 LIKE 'seed-%') AS seed
              FROM invoices i LEFT JOIN vendors v ON v.vendor_id=i.vendor_id {where} ORDER BY i.id DESC"""
    out = []
    for r in c.execute(sql, args):
        d = dict(r)
        d["reason_codes"] = json.loads(d["reason_codes"] or "[]")
        d["seed"] = bool(d["seed"])
        out.append(d)
    return out


@app.get("/api/invoices")
def invoices():
    c = con()
    try:
        return _rows(c)
    finally:
        c.close()


@app.get("/api/invoices/{invoice_id}")
def invoice(invoice_id: int):
    c = con()
    try:
        rows = _rows(c, "WHERE i.id=?", (invoice_id,))
        if not rows:
            raise HTTPException(404, "Not found")
        t = c.execute("SELECT trace FROM invoices WHERE id=?", (invoice_id,)).fetchone()["trace"]
        return {**rows[0], "trace": json.loads(t) if t else None}
    finally:
        c.close()


@app.get("/api/pos")
def pos():
    c = con()
    try:
        out = []
        for r in c.execute("SELECT po_id FROM pos ORDER BY po_id"):
            p = db.po(c, r["po_id"])
            inv = [dict(x) for x in c.execute(
                "SELECT id, invoice_number, net, decision FROM invoices WHERE po_id=? ORDER BY id", (p["po_id"],))]
            out.append({"po_id": p["po_id"], "vendor_id": p["vendor_id"], "status": p["status"], "description": p["description"],
                        "currency": p["currency"], "amount": str(p["amount"]), "committed": str(p["committed"]),
                        "held": str(db.held(c, p["po_id"])), "remaining": str(p["remaining"]), "invoices": inv})
        return out
    finally:
        c.close()


@app.get("/api/stats")
def stats():
    c = con()
    try:
        rows = [r for r in _rows(c) if not r["seed"]]
        amt = lambda r: Decimal(r["total"] or r["net"] or 0)  # noqa: E731
        by = {}
        for r in rows:
            by[r["decision"]] = by.get(r["decision"], 0) + 1
        held = sum((amt(r) for r in rows if r["decision"] in ("NEEDS_REVIEW", "AWAITING_INFO")), Decimal(0))
        blocked = sum((amt(r) for r in rows if r["decision"] == "BLOCKED"), Decimal(0))
        dup = sum((amt(r) for r in rows if r["decision"] == "DUPLICATE"), Decimal(0))
        n = len(rows)
        return {"processed": n, "by_decision": by, "touchless_pct": round(100 * by.get("APPROVED", 0) / n, 1) if n else 0,
                "amount_held": str(held), "amount_blocked": str(blocked), "duplicates_prevented": by.get("DUPLICATE", 0),
                "duplicate_amount": str(dup), "value_protected": str(held + blocked + dup),
                "audit_valid": db.verify_audit(c)}
    finally:
        c.close()


class Override(BaseModel):
    action: str
    actor: str = "ap_reviewer"
    note: str = ""


@app.post("/api/invoices/{invoice_id}/override")
def override(invoice_id: int, body: Override):
    if body.action not in ("APPROVED", "BLOCKED"):
        raise HTTPException(400, "Action must be APPROVED or BLOCKED.")
    if not body.note.strip():
        raise HTTPException(400, "A note is required.")
    c = con()
    try:
        new = db.override(c, invoice_id, body.action, body.actor or "ap_reviewer", body.note, pipeline._recheck(POLICY))
        return {"decision": new}
    except ValueError as e:
        raise HTTPException(409, str(e))
    finally:
        c.close()


@app.post("/api/reset")
def reset():
    c = con()
    try:
        db.seed(c, VENDORS, POS, HISTORY)
    finally:
        c.close()
    RUNS.clear()
    return {"ok": True}


# AP_UI picks the landing page (static = Invoice Desk, static_render = AP Checkpoint); both use the same API and script
app.mount("/shared", StaticFiles(directory=str(Path(__file__).parent / "static")), name="shared")
app.mount("/", StaticFiles(directory=str(Path(__file__).parent / os.getenv("AP_UI", "static")), html=True), name="static")
