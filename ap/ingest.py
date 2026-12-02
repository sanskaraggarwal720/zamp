"""SP1 (ingest, triage, segmentation) and SP2 (layout/OCR). Each function is one tree leaf."""
import hashlib
import re
from statistics import median

import fitz
import numpy as np

from .models import Document, Page, Word


class IngestError(Exception):
    pass


class Unavailable(Exception):
    """Raised by leaves that need a model, dataset or API key that is not present. Never silently skipped."""


# ---------- helpers
def build_lines(words: list[Word], gap_cells: float = 12.0) -> tuple[list[str], list[float]]:
    """Group words into visual lines (y overlap), split cells on large x gaps with ' | '."""
    if not words:
        return [], []
    h = median(w.y1 - w.y0 for w in words) or 10
    rows: list[list[Word]] = []
    for w in sorted(words, key=lambda w: ((w.y0 + w.y1) / 2, w.x0)):
        yc = (w.y0 + w.y1) / 2
        if rows and abs(yc - rows[-1][-1].__dict__.get("_yc", yc)) <= 0.6 * h:
            w.__dict__["_yc"] = rows[-1][-1].__dict__["_yc"]
            rows[-1].append(w)
        else:
            w.__dict__["_yc"] = yc
            rows.append([w])
    lines, confs = [], []
    for r in rows:
        r.sort(key=lambda w: w.x0)
        out = r[0].text
        for a, b in zip(r, r[1:]):
            out += (" | " if b.x0 - a.x1 > 1.5 * h else " ") + b.text
        lines.append(out)
        confs.append(min(w.conf for w in r))
    return lines, confs


def _render(page: fitz.Page, dpi=150) -> np.ndarray:
    pix = page.get_pixmap(dpi=dpi)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)


_OCR = None


def ocr_rapid(page: fitz.Page) -> list[Word]:
    """T2.8 RapidOCR (ONNX, CPU). Returns phrase-level boxes with confidences."""
    global _OCR
    try:
        from rapidocr import RapidOCR
    except ImportError as e:
        raise Unavailable("rapidocr not installed") from e
    if _OCR is None:
        _OCR = RapidOCR()
    img = _render(page)
    words = _rapid_words(img)
    tall = sum(1 for w in words if (w.y1 - w.y0) > 1.5 * (w.x1 - w.x0) and len(w.text) > 2)
    if words and tall > 0.4 * len(words):  # A4: page scanned sideways -> try both quarter turns, keep the most confident
        cands = [_rapid_words(np.ascontiguousarray(np.rot90(img, k))) for k in (1, 3)]
        words = max(cands, key=_upright_score)
    return words


def _upright_score(ws) -> float:
    """Upright invoices have header words (invoice, GSTIN, bill to) above the totals. OCR confidence alone cannot
    tell 90 from 270 degrees: both read cleanly."""
    import re
    yc = lambda pat: [(w.y0 + w.y1) / 2 for w in ws if re.search(pat, w.text, re.I)]
    head, tail = yc(r"invoice|gstin|bill\s*to|tax\s*id"), yc(r"total|payable|amount\s*due")
    if not head or not tail:
        return sum(w.conf * len(w.text) for w in ws) / 1e6
    return sum(tail) / len(tail) - sum(head) / len(head)


def _rapid_words(img) -> list[Word]:
    r = _OCR(img)
    words = []
    for box, txt, s in zip(r.boxes if r.boxes is not None else [], r.txts or [], r.scores or []):
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        words.append(Word(txt, min(xs), min(ys), max(xs), max(ys), float(s)))
    return words


def ocr_tesseract(page: fitz.Page) -> list[Word]:
    """T2.8 alt: Tesseract via pytesseract (needs the tesseract binary)."""
    try:
        import pytesseract
        from PIL import Image
        img = Image.fromarray(_render(page, 200))
        d = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
    except Exception as e:
        raise Unavailable(f"tesseract unavailable: {e}") from e
    return [Word(t, x, y, x + w, y + hh, max(float(c), 0) / 100) for t, x, y, w, hh, c in
            zip(d["text"], d["left"], d["top"], d["width"], d["height"], d["conf"]) if t.strip()]


# ---------- SP1 sentinel (T1.7 / research A1)
def hidden_spans(page: fitz.Page) -> list[tuple[fitz.Rect, str]]:
    """Text a human cannot see: white/near-white colour, < 3pt size, or outside the page."""
    out = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                c = s["color"]
                rgb = ((c >> 16) & 255, (c >> 8) & 255, c & 255)
                r = fitz.Rect(s["bbox"])
                if s["text"].strip() and (min(rgb) > 235 or s["size"] < 3 or not r.intersects(page.rect)):
                    out.append((r, s["text"]))
    return out


# ---------- SP2 parsers: file bytes -> list[Page]
def parse_pymupdf(data: bytes, sentinel: bool = True, ocr=ocr_rapid) -> list[Page]:
    """T2.1 native text via PyMuPDF words; scanned pages (<50 chars) go to OCR. sentinel=T1.7."""
    doc = _open(data)
    pages = []
    for i, p in enumerate(doc, 1):
        raw = p.get_text("words")
        hidden = hidden_spans(p) if sentinel else []
        words = [Word(w[4], *w[:4]) for w in raw
                 if not any(fitz.Rect(w[:4]).intersects(r) for r, _ in hidden)]
        if sum(len(w.text) for w in words) < 50:
            pg = Page(i, "SCANNED", ocr(p) if ocr else [])
        else:
            pg = Page(i, "NATIVE", words)
        pg.hidden_text = [t for _, t in hidden]
        pg.lines, pg.line_conf = build_lines(pg.words)
        pages.append(pg)
    return pages


def parse_docling(data: bytes, sentinel: bool = True, ocr=ocr_rapid) -> list[Page]:
    """T2.2 Docling (layout model + TableFormer). Tables become ' | ' rows. Falls back to OCR for scans."""
    try:
        from docling.datamodel.base_models import DocumentStream
        from docling.document_converter import DocumentConverter
        from docling_core.types.doc import TableItem
    except ImportError as e:
        raise Unavailable("docling not installed") from e
    import io
    _open(data)  # same integrity guard as the other parsers (corrupt/encrypted -> IngestError)
    global _DOCLING
    if "_DOCLING" not in globals():
        _DOCLING = DocumentConverter()
    res = _DOCLING.convert(DocumentStream(name="x.pdf", stream=io.BytesIO(data))).document
    fz = _open(data)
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
    pages = []
    for i, p in enumerate(fz, 1):
        hidden = [t for _, t in hidden_spans(p)] if sentinel else []
        lines = [t for _, t in sorted(by_page.get(i, []))]
        if sentinel:
            lines = [l for l in lines if not any(h.strip() and h.strip() in l for h in hidden)]
        modality = "NATIVE" if sum(map(len, lines)) >= 50 else "SCANNED"
        pg = Page(i, modality, lines=lines, line_conf=[1.0] * len(lines), hidden_text=hidden)
        if modality == "SCANNED" and ocr:
            pg.words = ocr(p)
            pg.lines, pg.line_conf = build_lines(pg.words)
        pages.append(pg)
    return pages


def _open(data: bytes) -> fitz.Document:
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as e:
        raise IngestError(f"UNREADABLE_PDF: {e}") from e
    if doc.needs_pass:
        raise IngestError("ENCRYPTED_PDF: password protected; request an accessible copy")
    if doc.page_count == 0 or doc.page_count > 50:
        raise IngestError(f"BAD_PAGE_COUNT: {doc.page_count}")
    return doc


def parse_gpu_vlm(data, **_):
    """T2.4 compact doc VLMs (SmolDocling / PaddleOCR-VL / MinerU) and T2.3 Table Transformer: need GPU + weights."""
    raise Unavailable("T2.3/T2.4 need CUDA torch + model weights (HPC). Local torch has no CUDA.")


PARSERS = {"pymupdf": parse_pymupdf, "docling": parse_docling, "gpu_vlm": parse_gpu_vlm}
OCRS = {"rapidocr": ocr_rapid, "tesseract": ocr_tesseract}  # T2.8; docTR added by ap/leaves/parse_ml


# ---------- SP1 segmentation: pages -> documents
_CONT = re.compile(r"\(continued\)|page\s*([2-9]|\d{2,})\s*of\s*\d+", re.I)


def segment_single(name, sha, pages):
    """Naive: one file = one invoice (what most simple pipelines assume)."""
    return [Document(name, sha, pages, segment=f"pages 1-{len(pages)}")]


def segment_rules(name, sha, pages):
    """T1.1: new document unless the page is a continuation ('(continued)', 'Page k of N' with k>1)."""
    groups: list[list[Page]] = []
    for p in pages:
        text = "\n".join(p.lines)
        if groups and _CONT.search(text):
            groups[-1].append(p)
        else:
            groups.append([p])
    return [Document(name, sha, g, segment=f"pages {g[0].number}-{g[-1].number} of {len(pages)}") for g in groups]


def segment_unavailable(*_):
    """T1.2-T1.6 learned / VLM / RICoT segmenters: need labelled bundles, GPU or API."""
    raise Unavailable("learned page-stream segmentation needs labelled data + GPU (T1.2-T1.6)")


SEGMENTERS = {"single": segment_single, "rules": segment_rules, "learned": segment_unavailable}


def ingest(data: bytes, name: str, parser="pymupdf", segmenter="rules", sentinel=True, ocr="rapidocr") -> list[Document]:
    if not data or len(data) > 15 * 2 ** 20:
        raise IngestError("INVALID_FILE_SIZE")
    sha = hashlib.sha256(data).hexdigest()
    pages = PARSERS[parser](data, sentinel=sentinel, ocr=OCRS[ocr])
    docs = SEGMENTERS[segmenter](name, sha, pages)
    for d in docs:
        d.pdf_bytes = data
        if any(p.hidden_text for p in d.pages):
            d.flags.append("HIDDEN_TEXT")
        if any(p.modality == "SCANNED" for p in d.pages):
            d.flags.append("SCANNED")
    return docs
