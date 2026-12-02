"""SP2 learned / VLM parsers (T2.3-T2.8). Same contract as ap.ingest.parse_pymupdf: bytes -> list[Page].

Heavy libs are imported inside functions. Missing package / weights / GPU / key -> ap.ingest.Unavailable.
OCR words are assumed to be in 150-dpi pixel coordinates (as ocr_rapid returns); native words are in points.
"""
import base64
import difflib
import io
import itertools
import os
import re
import shutil
import subprocess
import tempfile
from decimal import Decimal
from pathlib import Path

import fitz

from ..ingest import Unavailable, _open, build_lines, hidden_spans, ocr_rapid, parse_docling, parse_pymupdf, _render
from ..models import Page, Word
from ..money import parse_amount

DPI = 150
LAST_DIFF_STATS: dict[int, dict] = {}   # page number -> {"agree","disagree","resolved_by_arith"}; last dual_diff run
LAST_SELECTIVE = {"diffed": False}      # did the last parse_selective_diff escalate to the diff?


def _hf_gate(what: str):
    if not os.getenv("ALLOW_HF_DOWNLOAD"):
        raise Unavailable(f"{what} must be downloaded from Hugging Face: set ALLOW_HF_DOWNLOAD=1 (or pre-populate the cache)")


def _cuda_or_unavailable(what: str):
    try:
        import torch
    except ImportError as e:
        raise Unavailable(f"{what} needs torch") from e
    if not torch.cuda.is_available():
        raise Unavailable(f"{what} needs a CUDA GPU (torch.cuda.is_available() is False)")


def _png(p: fitz.Page, dpi=DPI) -> bytes:
    return p.get_pixmap(dpi=dpi).tobytes("png")


def _md_lines(md: str) -> list[str]:
    """Markdown / HTML tables -> ' | ' rows; everything else line by line."""
    md = re.sub(r"</tr\s*>", "\n", md, flags=re.I)
    md = re.sub(r"</t[dh]\s*>", " | ", md, flags=re.I)
    md = re.sub(r"<[^>]+>", "", md)
    out = []
    for l in md.splitlines():
        l = l.strip()
        if re.fullmatch(r"\|?[\s:\-|]+\|?", l) and "-" in l:
            continue  # markdown separator row
        if l.startswith("|"):
            l = " | ".join(c.strip() for c in l.strip("|").split("|") if c.strip())
        l = re.sub(r"(\s*\|\s*)+$", "", l).strip()
        if l:
            out.append(l)
    return out


def _pages_from_lines(data: bytes, by_page: dict[int, list[str]], sentinel: bool, conf: float = 1.0) -> list[Page]:
    """Wrap per-page text lines (1-based page keys) as Pages; applies the hidden-text sentinel and modality."""
    pages = []
    for i, p in enumerate(_open(data), 1):
        hidden = [t for _, t in hidden_spans(p)] if sentinel else []
        lines = by_page.get(i, [])
        if hidden:
            lines = [l for l in lines if not any(h.strip() and h.strip() in l for h in hidden)]
        modality = "NATIVE" if len(p.get_text().strip()) >= 50 else "SCANNED"
        pages.append(Page(i, modality, lines=lines, line_conf=[conf] * len(lines), hidden_text=hidden))
    return pages


# ---------------------------------------------------------------- T2.3 Table Transformer
_TATR = {}


def _dist(v, lo, hi):
    return 0 if lo <= v <= hi else min(abs(v - lo), abs(v - hi))


def parse_table_transformer(data: bytes, sentinel: bool = True, ocr=ocr_rapid) -> list[Page]:
    """T2.3 Table Transformer (detection + structure) on 150-dpi page images; cells = row box x column box, filled with
    PyMuPDF words (native) or OCR words (scanned). Rows come out as ' | '-joined cells; other words via build_lines.
    Models (MIT): TATR_DET_MODEL (microsoft/table-transformer-detection), TATR_STRUCT_MODEL
    (microsoft/table-transformer-structure-recognition). Needs torch, transformers, timm; downloads gated by
    ALLOW_HF_DOWNLOAD. Runs on CPU (slow) or CUDA. Limits: weak on borderless tables."""
    try:
        import torch
        from PIL import Image
        from transformers import AutoImageProcessor, TableTransformerForObjectDetection
        import timm  # noqa: F401  (TATR backbone)
    except ImportError as e:
        raise Unavailable(f"T2.3 needs torch, transformers, timm, pillow: {e}") from e
    det_id = os.getenv("TATR_DET_MODEL", "microsoft/table-transformer-detection")
    st_id = os.getenv("TATR_STRUCT_MODEL", "microsoft/table-transformer-structure-recognition")
    if not _TATR:
        for i in (det_id, st_id):
            if not os.path.isdir(i):
                _hf_gate(f"Table Transformer weights '{i}'")
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        _TATR.update(dev=dev, proc=AutoImageProcessor.from_pretrained(det_id),
                     det=TableTransformerForObjectDetection.from_pretrained(det_id).to(dev).eval(),
                     st=TableTransformerForObjectDetection.from_pretrained(st_id).to(dev).eval())
    T = _TATR

    def detect(model, img, thr):
        enc = T["proc"](images=img, return_tensors="pt").to(T["dev"])
        with torch.no_grad():
            out = model(**enc)
        r = T["proc"].post_process_object_detection(out, threshold=thr, target_sizes=[img.size[::-1]])[0]
        return [(model.config.id2label[int(l)], [float(x) for x in b]) for l, b in zip(r["labels"], r["boxes"])]

    k = DPI / 72
    pages = []
    for i, p in enumerate(_open(data), 1):
        hidden = hidden_spans(p) if sentinel else []
        raw = [Word(w[4], w[0] * k, w[1] * k, w[2] * k, w[3] * k) for w in p.get_text("words")
               if not any(fitz.Rect(w[:4]).intersects(r) for r, _ in hidden)]
        modality = "NATIVE" if sum(len(w.text) for w in raw) >= 50 else "SCANNED"
        words = raw if modality == "NATIVE" else (ocr(p) if ocr else [])  # all in pixel space @150dpi
        img = Image.open(io.BytesIO(_png(p))).convert("RGB")
        tables = sorted((b for lab, b in detect(T["det"], img, 0.7) if lab.startswith("table")), key=lambda b: b[1])
        lines, confs, rest = [], [], list(words)
        cy = lambda w: (w.y0 + w.y1) / 2
        cx = lambda w: (w.x0 + w.x1) / 2
        for tb in tables:
            before = [w for w in rest if cy(w) < tb[1]]
            rest = [w for w in rest if cy(w) >= tb[1]]
            l, c = build_lines(before)
            lines += l
            confs += c
            inside = [w for w in rest if tb[0] <= cx(w) <= tb[2] and tb[1] <= cy(w) <= tb[3]]
            rest = [w for w in rest if w not in inside]
            pad = 10
            crop_box = (max(tb[0] - pad, 0), max(tb[1] - pad, 0), tb[2] + pad, tb[3] + pad)
            struct = detect(T["st"], img.crop(tuple(int(x) for x in crop_box)), 0.6)
            rows = sorted((b for lab, b in struct if lab == "table row"), key=lambda b: b[1])
            cols = sorted((b for lab, b in struct if lab == "table column"), key=lambda b: b[0])
            if not rows or not cols or not inside:
                l, c = build_lines(inside)  # structure failed: do not drop the words
                lines += l
                confs += c
                continue
            ox, oy = crop_box[0], crop_box[1]
            grid = [[[] for _ in cols] for _ in rows]
            for w in inside:
                r = min(range(len(rows)), key=lambda j: _dist(cy(w), rows[j][1] + oy, rows[j][3] + oy))
                c_ = min(range(len(cols)), key=lambda j: _dist(cx(w), cols[j][0] + ox, cols[j][2] + ox))
                grid[r][c_].append(w)
            for row in grid:
                cells = [" ".join(w.text for w in sorted(c, key=lambda w: w.x0)) for c in row]
                cells = [c for c in cells if c]
                if cells:
                    lines.append(" | ".join(cells))
                    confs.append(min((w.conf for c in row for w in c), default=1.0))
        l, c = build_lines(rest)
        pg = Page(i, modality, [w for w in words], lines + l, confs + c)
        pg.hidden_text = [t for _, t in hidden]
        pages.append(pg)
    return pages


# ---------------------------------------------------------------- T2.4 compact doc VLMs
def parse_smoldocling(data: bytes, sentinel: bool = True, ocr=ocr_rapid) -> list[Page]:
    """T2.4 SmolDocling-256M via docling's VlmPipeline. Needs `pip install docling` (with VLM extras); weights
    (ds4sd/SmolDocling-256M-preview, Apache-2.0 / docling MIT) download gated by ALLOW_HF_DOWNLOAD. 256M runs on CPU
    slowly; GPU recommended. `ocr` is unused (the VLM reads pixels). Limit: known to drop signs/digits on dense tables."""
    try:
        from docling.datamodel import vlm_model_specs
        from docling.datamodel.base_models import DocumentStream, InputFormat
        from docling.datamodel.pipeline_options import VlmPipelineOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption
        from docling.pipeline.vlm_pipeline import VlmPipeline
        from docling_core.types.doc import TableItem
    except (ImportError, AttributeError) as e:
        raise Unavailable(f"T2.4 SmolDocling needs a recent docling with VLM pipeline: {e}") from e
    _hf_gate("SmolDocling weights")
    _open(data)
    opts = VlmPipelineOptions(vlm_options=vlm_model_specs.SMOLDOCLING_TRANSFORMERS)
    try:
        conv = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_cls=VlmPipeline,
                                                                                   pipeline_options=opts)})
        res = conv.convert(DocumentStream(name="x.pdf", stream=io.BytesIO(data))).document
    except Exception as e:
        raise Unavailable(f"SmolDocling run failed (weights/GPU/runtime): {type(e).__name__}: {e}") from e
    by_page: dict[int, list[tuple[float, str]]] = {}
    for item, _ in res.iterate_items():
        if not getattr(item, "prov", None):
            continue
        pno, top = item.prov[0].page_no, -item.prov[0].bbox.t
        if isinstance(item, TableItem):
            for ri, row in enumerate(item.data.grid):
                by_page.setdefault(pno, []).append((top + ri * 0.01, " | ".join(c.text for c in row if c.text)))
        elif getattr(item, "text", ""):
            by_page.setdefault(pno, []).append((top, item.text))
    return _pages_from_lines(data, {k: [t for _, t in sorted(v)] for k, v in by_page.items()}, sentinel, 0.8)


def parse_paddleocr_vl(data: bytes, sentinel: bool = True, ocr=ocr_rapid) -> list[Page]:
    """T2.4 PaddleOCR-VL (0.9B; Apache-2.0). Needs `paddleocr>=3.2` + `paddlepaddle(-gpu)`; weights auto-download from
    the Paddle/HF hubs, gated by ALLOW_HF_DOWNLOAD. Requires a CUDA paddle build unless PADDLEOCR_VL_ALLOW_CPU=1.
    Markdown output is converted to lines (HTML/markdown tables -> ' | ' rows). Limit: API changes between paddleocr versions."""
    try:
        import paddle
        from paddleocr import PaddleOCRVL
    except ImportError as e:
        raise Unavailable(f"T2.4 PaddleOCR-VL needs paddlepaddle and paddleocr>=3.2: {e}") from e
    if not paddle.device.is_compiled_with_cuda() and not os.getenv("PADDLEOCR_VL_ALLOW_CPU"):
        raise Unavailable("PaddleOCR-VL needs a CUDA paddle build (or set PADDLEOCR_VL_ALLOW_CPU=1, very slow)")
    _hf_gate("PaddleOCR-VL weights")
    doc = _open(data)
    try:
        pipe = PaddleOCRVL()
        by_page = {}
        with tempfile.TemporaryDirectory() as td:
            for i, p in enumerate(doc, 1):
                f = Path(td) / f"p{i}.png"
                f.write_bytes(_png(p))
                res = pipe.predict(str(f))
                by_page[i] = _md_lines("\n".join(r.markdown["markdown_texts"] for r in res))
    except Exception as e:
        raise Unavailable(f"PaddleOCR-VL run failed: {type(e).__name__}: {e}") from e
    return _pages_from_lines(data, by_page, sentinel, 0.8)


def parse_mineru(data: bytes, sentinel: bool = True, ocr=ocr_rapid) -> list[Page]:
    """T2.4 MinerU via its CLI (`mineru -p in.pdf -o out -b $MINERU_BACKEND`, default 'pipeline'), reading
    *_content_list.json. LICENSE: older MinerU/checkpoints are AGPL-3.0; use only an Apache-2.0-compatible build and
    verify the weights' licence before deployment. Needs the `mineru` executable on PATH and its weights
    (download via `mineru-models-download`; this adapter never downloads). GPU recommended for vlm backends."""
    exe = shutil.which("mineru")
    if not exe:
        raise Unavailable("T2.4 MinerU needs the `mineru` CLI on PATH (pip install 'mineru[all]') plus downloaded weights")
    _open(data)
    import json
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "in.pdf"
        src.write_bytes(data)
        r = subprocess.run([exe, "-p", str(src), "-o", str(Path(td) / "out"), "-b", os.getenv("MINERU_BACKEND", "pipeline")],
                           capture_output=True, text=True, timeout=int(os.getenv("MINERU_TIMEOUT", "600")))
        found = sorted(Path(td, "out").rglob("*_content_list.json"))
        if r.returncode or not found:
            raise Unavailable(f"MinerU failed (weights missing / GPU?): {(r.stderr or r.stdout)[-300:]}")
        items = json.loads(found[0].read_text(encoding="utf-8"))
    by_page: dict[int, list[str]] = {}
    for it in items:
        body = it.get("table_body") if it.get("type") == "table" else it.get("text")
        if body:
            by_page.setdefault(int(it.get("page_idx", 0)) + 1, []).extend(_md_lines(body))
    return _pages_from_lines(data, by_page, sentinel, 0.8)


# ---------------------------------------------------------------- T2.5 frontier VLM
def parse_frontier_vlm(data: bytes, sentinel: bool = True, ocr=None) -> list[Page]:
    """T2.5 each page -> PNG -> OpenAI-compatible vision chat (base64 data URL) -> transcribed lines, tables as
    ' | ' rows. Provider PARSE_VLM_PROVIDER (default 'anthropic', any key of ap.extract.PROVIDERS), model override
    PARSE_VLM_MODEL. Needs the API key. Costs money per page. Limit: VLMs can hallucinate numbers; the VLM exposes no
    confidence, so line_conf is a flat 0.9. The sentinel only filters lines that quote hidden text."""
    from .. import extract
    prov = os.getenv("PARSE_VLM_PROVIDER", "anthropic")
    if prov not in extract.PROVIDERS:
        raise Unavailable(f"PARSE_VLM_PROVIDER '{prov}' not in {list(extract.PROVIDERS)}")
    base, key_env, model = extract.PROVIDERS[prov]
    key = os.getenv(key_env) if key_env else "local"
    if not key:
        raise Unavailable(f"{key_env} not set (needed for T2.5 frontier VLM parsing)")
    try:
        from openai import OpenAI
    except ImportError as e:
        raise Unavailable("openai package not installed") from e
    client = OpenAI(base_url=base, api_key=key, timeout=120)
    model = os.getenv("PARSE_VLM_MODEL", model)
    ask = ("Transcribe this invoice page exactly, top to bottom, one text line per output line. Render every table row "
           "as cells joined by ' | '. Copy numbers, signs and brackets exactly; do not summarise, correct or add text. "
           "Output only the transcription.")
    by_page = {}
    for i, p in enumerate(_open(data), 1):
        url = "data:image/png;base64," + base64.b64encode(_png(p)).decode()
        try:
            r = client.chat.completions.create(model=model, temperature=0, messages=[{"role": "user", "content": [
                {"type": "text", "text": ask}, {"type": "image_url", "image_url": {"url": url}}]}])
        except Exception as e:
            raise Unavailable(f"{prov} vision call failed: {type(e).__name__}: {e}") from e
        by_page[i] = _md_lines(r.choices[0].message.content or "")
    return _pages_from_lines(data, by_page, sentinel, 0.9)


# ---------------------------------------------------------------- T2.6 / T2.7 arithmetic + diff
_TOT = re.compile(r"sub\s*-?total|taxable\s+value|grand\s+total|total|amount\s+due|balance", re.I)
_NUM = re.compile(r"\(?-?\d[\d,]*(?:\.\d+)?\)?")
_TOL = Decimal("1.00")


def _nums(line: str) -> list[Decimal]:
    return [n for n in (parse_amount(t) for t in _NUM.findall(line)) if n is not None][-6:]


def _row_check(line: str):
    """True/False if the line is an item row (' | ' and >= 3 numbers, not a total) and some q*r == a (within 1.00);
    None if it is not an item row. Tax-inclusive amount columns can give false negatives."""
    if " | " not in line or _TOT.search(line):
        return None
    n = _nums(line)
    if len(n) < 3:
        return None
    return any(abs(n[i] * n[j] - n[k]) <= _TOL for i, j, k in itertools.combinations(range(len(n)), 3))


def _sum_check(lines: list[str]):
    """True/False: sum of item-row amounts (last number) == Sub Total / Taxable Value; None if not checkable."""
    items = [_nums(l)[-1] for l in lines if _row_check(l) is not None]
    target = [_nums(l)[-1] for l in lines if re.search(r"sub\s*-?total|taxable\s+value", l, re.I) and _nums(l)]
    if not items or not target:
        return None
    return abs(sum(items) - target[0]) <= _TOL


def _norm(l: str) -> str:
    return re.sub(r"[\s|]+", "", l.lower())


def _merge_page(a: Page, b: Page) -> Page:
    """Keep agreed lines; on disagreement prefer the side whose item rows pass qty*rate==amount, tie -> pymupdf (a)."""
    la, lb = a.lines, b.lines
    out, conf, agree, dis, res = [], [], 0, 0, 0
    score = lambda ls: sum(1 for l in ls if _row_check(l))
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, [_norm(l) for l in la], [_norm(l) for l in lb],
                                                      autojunk=False).get_opcodes():
        if op == "equal":
            out += la[i1:i2]
            conf += a.line_conf[i1:i2]
            agree += i2 - i1
            continue
        dis += 1
        if op == "delete":
            take = "a"
        elif op == "insert":
            take = "b" if any(_row_check(l) for l in lb[j1:j2]) else None
        else:
            sa, sb = score(la[i1:i2]), score(lb[j1:j2])
            take = "b" if sb > sa else "a"
            res += sa != sb
        if take == "a":
            out += la[i1:i2]
            conf += a.line_conf[i1:i2]
        elif take == "b":
            out += lb[j1:j2]
            conf += b.line_conf[j1:j2]
    LAST_DIFF_STATS[a.number] = {"agree": agree, "disagree": dis, "resolved_by_arith": res}
    return Page(a.number, a.modality, a.words, out, conf, a.hidden_text, a.image_png)


def parse_dual_diff(data: bytes, sentinel: bool = True, ocr=ocr_rapid) -> list[Page]:
    """T2.6 run parse_pymupdf and parse_docling, align lines per page (difflib on normalised text), keep agreed lines,
    resolve conflicting table rows by qty*rate==amount (tie -> PyMuPDF). Per-page counts land in module-level
    LAST_DIFF_STATS (not thread-safe). Needs docling (2x latency). Limit: line-level alignment; cell-level splits that
    differ only by '|' are treated as equal."""
    pa = parse_pymupdf(data, sentinel, ocr)
    pb = parse_docling(data, sentinel, ocr)
    LAST_DIFF_STATS.clear()
    return [_merge_page(a, b) for a, b in zip(pa, pb)]


def parse_selective_diff(data: bytes, sentinel: bool = True, ocr=ocr_rapid) -> list[Page]:
    """T2.7 parse_pymupdf; escalate to parse_dual_diff only if an item row fails qty*rate==amount (beyond 1.00) or the
    item sum != Sub Total/Taxable Value. LAST_SELECTIVE['diffed'] records the choice. If docling is missing the
    escalation raises Unavailable (we do not silently return the unchecked parse)."""
    pages = parse_pymupdf(data, sentinel, ocr)
    lines = [l for p in pages for l in p.lines]
    ok = all(_row_check(l) is not False for l in lines) and _sum_check(lines) is not False
    LAST_SELECTIVE["diffed"] = not ok
    if ok:
        LAST_DIFF_STATS.clear()
        return pages
    return parse_dual_diff(data, sentinel, ocr)


# ---------------------------------------------------------------- T2.8 alt OCR
_DOCTR = None


def ocr_doctr(page: fitz.Page) -> list[Word]:
    """T2.8 alt: docTR (db_resnet50 + crnn_vgg16_bn by default; Apache-2.0). Needs python-doctr + torch. Weights are
    cached under DOCTR_CACHE_DIR (default ~/.cache/doctr/models); fetching them is gated by ALLOW_HF_DOWNLOAD.
    Word-level boxes in 150-dpi pixels (same space as ocr_rapid) with confidences."""
    global _DOCTR
    try:
        from doctr.models import ocr_predictor
    except ImportError as e:
        raise Unavailable("python-doctr not installed (pip install 'python-doctr[torch]')") from e
    if _DOCTR is None:
        cache = Path(os.getenv("DOCTR_CACHE_DIR", Path.home() / ".cache" / "doctr" / "models"))
        if not any(cache.glob("*.pt*")):
            _hf_gate("docTR weights")
        _DOCTR = ocr_predictor(pretrained=True)
    res = _DOCTR([_render(page, DPI)[:, :, :3]]).pages[0]
    h, w = res.dimensions
    return [Word(wd.value, wd.geometry[0][0] * w, wd.geometry[0][1] * h, wd.geometry[1][0] * w, wd.geometry[1][1] * h,
                 float(wd.confidence))
            for b in res.blocks for ln in b.lines for wd in ln.words]


PARSERS = {"table_transformer": parse_table_transformer, "smoldocling": parse_smoldocling,
           "paddleocr_vl": parse_paddleocr_vl, "mineru": parse_mineru, "frontier_vlm": parse_frontier_vlm,
           "dual_diff": parse_dual_diff, "selective_diff": parse_selective_diff}
OCRS = {"doctr": ocr_doctr}
