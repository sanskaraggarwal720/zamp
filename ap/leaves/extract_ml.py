"""SP3 trained-model extractors T3.4-T3.8. All return ap.models.Invoice with grounded Evidence (value, quote line, page, conf);
values that cannot be located in the document lines are dropped. Missing deps/weights/words raise ap.ingest.Unavailable.
Heavy libs (torch, transformers, ultralytics, fitz, PIL) are imported inside functions. HF downloads need ALLOW_HF_DOWNLOAD=1.

LICENSING: extract_yolo needs `ultralytics` (AGPL-3.0). Fine for internal research; shipping it inside a network-served or
distributed product needs an Ultralytics enterprise licence or the AGPL source-offer obligation. Swap in a permissive detector if so.
"""
import importlib
import io
import json
import os
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..extract import OWN_TAX_ID, P, extract_regex
from ..ingest import Unavailable
from ..models import FIELDS, Document, Evidence, Invoice, Word
from ..money import AMOUNT_RE, norm_name, parse_amount

MONEY = {"subtotal", "tax_amount", "total", "previous_balance", "amount_due", "discount", "freight"}
LABELS = ["O"] + [f"{p}-{f}" for f in FIELDS for p in "BI"]  # BIO tags over our FIELDS (used by train/ scripts)
_AMT = re.compile(AMOUNT_RE)
_CACHE: dict = {}


# ---------------- shared helpers
def _sq(s) -> str:
    return re.sub(r"\s+", "", str(s)).lower()


def _need(*pkgs):
    mods = []
    for p in pkgs:
        try:
            mods.append(importlib.import_module(p))
        except ImportError as e:
            raise Unavailable(f"missing python package '{p}': pip install {p.split('.')[0]} ({e})") from e
    return mods


def model_ref(env: str, default: str | None = None, hint: str = "") -> str:
    """Local dir/file from env, or an HF id only when ALLOW_HF_DOWNLOAD is set."""
    ref = os.getenv(env, default)
    if not ref:
        raise Unavailable(f"set {env} to a fine-tuned model path ({hint})")
    if not Path(ref).exists() and not os.getenv("ALLOW_HF_DOWNLOAD"):
        raise Unavailable(f"{env}={ref} is not a local path; set ALLOW_HF_DOWNLOAD=1 to download it from Hugging Face")
    return ref


def rows(words: list[Word]) -> list[list[Word]]:
    """Group words into visual rows (same baseline +-60% of height), each left to right, top to bottom."""
    out: list[list] = []  # [y_centre_of_first_word, height, words]
    for w in sorted(words, key=lambda w: (w.y0 + w.y1) / 2):
        yc = (w.y0 + w.y1) / 2
        if out and abs(yc - out[-1][0]) <= 0.6 * max(out[-1][1], 1e-6):
            out[-1][2].append(w)
        else:
            out.append([yc, w.y1 - w.y0, [w]])
    return [sorted(r[2], key=lambda w: w.x0) for r in out]


def doc_rows(doc: Document) -> list[tuple[int, list[list[Word]]]]:
    out = [(p.number, rows(p.words)) for p in doc.pages if p.words]
    if not out:
        raise Unavailable("Page.words is empty: needs native-PDF words or OCR words with boxes (run ingest/OCR first)")
    return out


def page_dims(words: list[Word]) -> tuple[float, float]:
    # shortcut: Page has no size; assume A4 points (595x842) unless words overflow it (pixel coords) -> use extents.
    mx, my = max(w.x1 for w in words), max(w.y1 for w in words)
    return (595.0, 842.0) if mx <= 600 and my <= 850 else (mx + 1, my + 1)


def norm_box(w: Word, dims) -> list[int]:
    W, H = dims
    c = lambda v: max(0, min(1000, int(1000 * v)))
    return [c(w.x0 / W), c(w.y0 / H), c(w.x1 / W), c(w.y1 / H)]


def page_image(doc: Document, page):
    """PIL RGB image: Page.image_png if ingest kept it, else re-render from the document's PDF bytes."""
    (Image,) = _need("PIL.Image")
    if page.image_png:
        return Image.open(io.BytesIO(page.image_png)).convert("RGB")
    try:
        import fitz
        pix = fitz.open(stream=doc.pdf_bytes, filetype="pdf")[page.number - 1].get_pixmap(dpi=144)
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    except Exception as e:
        raise Unavailable(f"no page image: Page.image_png is empty and {doc.file_name} cannot be rendered ({e})") from e


def ground(doc: Document, name: str, raw, conf: float, locale="IN") -> Evidence | None:
    """Locate raw in the document lines; return Evidence(quote=that line) or None (value dropped, B11)."""
    raw = str(raw).strip()
    if not raw or name not in FIELDS:
        return None
    if name in MONEY:
        val = parse_amount(raw, locale)
        if val is None:
            return None
        hit = lambda line: any(parse_amount(m.group(0), locale) == val for m in _AMT.finditer(line))
    else:
        try:
            val = Decimal(raw.rstrip("% ")) if name == "tax_rate" else [raw] if name == "po_refs" else raw
        except InvalidOperation:
            return None
        hit = lambda line: _sq(raw) in _sq(line)
    found = [(p.number, l) for p in doc.pages for l in p.lines if hit(l)]
    if not found:
        return None
    pg, line = found[-1] if name in MONEY else found[0]  # totals sit below the item table
    return Evidence(val, line.strip(), pg, round(conf, 3))


def _merge(inv: Invoice, name: str, ev: Evidence | None):
    if ev is None:
        return
    old = inv.fields.get(name)
    if name == "po_refs" and old:
        old.value += [r for r in ev.value if r not in old.value]
    elif old is None or ev.conf > old.conf:
        inv.fields[name] = ev


def spans_to_invoice(doc: Document, name: str, per_page, locale="IN") -> Invoice:
    """per_page: [(page_no, [(Word, 'B-total', conf), ...])] -> grounded Invoice via BIO span decoding."""
    inv = Invoice(extractor=name)
    for _, items in per_page:
        spans, cur = [], None
        for w, lab, c in items:
            f = lab[2:]
            if lab.startswith("I-") and cur and cur[0] == f:
                cur[1].append(w.text)
                cur[2].append(c)
            elif lab != "O":
                cur = [f, [w.text], [c]]
                spans.append(cur)
            else:
                cur = None
        for f, toks, cs in spans:
            _merge(inv, f, ground(doc, f, " ".join(toks), sum(cs) / len(cs), locale))
    return inv


def tag_document(doc: Document, name: str, predict, locale="IN", chunk=150) -> Invoice:
    """predict(page, words_chunk, all_words_in_reading_order) -> [(label, conf)] per chunk word."""
    per_page = []
    for pno, rws in doc_rows(doc):
        page = next(p for p in doc.pages if p.number == pno)
        ordered = [w for r in rws for w in r]
        preds = []
        for i in range(0, len(ordered), chunk):
            preds += predict(page, ordered[i:i + chunk], ordered)
        per_page.append((pno, [(w, p[0], p[1]) for w, p in zip(ordered, preds)]))
    return spans_to_invoice(doc, name, per_page, locale)


# ---------------- T3.4 Donut (OCR-free)
CORD_MAP = {"total.total_price": "total", "sub_total.subtotal_price": "subtotal", "sub_total.tax_price": "tax_amount",
            "sub_total.discount_price": "discount"}  # CORD-v2 output keys -> ours; fine-tuned models emit our FIELDS directly


def _flat(d, path=""):
    if isinstance(d, list):  # token2json may return a top-level list (several blocks)
        for x in d:
            yield from _flat(x, path) if isinstance(x, dict) else [(path, x)]
        return
    for k, v in d.items():
        p = f"{path}.{k}" if path else k
        for x in (v if isinstance(v, list) else [v]):
            if isinstance(x, dict):
                yield from _flat(x, p)
            else:
                yield p, x


def extract_donut(doc: Document, locale="IN") -> Invoice:
    """T3.4. DONUT_MODEL (default naver-clova-ix/donut-base-finetuned-cord-v2, needs ALLOW_HF_DOWNLOAD) with prompt
    DONUT_TASK_PROMPT (default <s_cord-v2>; train/train_donut.py models use <s_ap>). Conf is a flat 0.7 (no token probs)."""
    torch, tf = _need("torch", "transformers")
    ref = model_ref("DONUT_MODEL", "naver-clova-ix/donut-base-finetuned-cord-v2")
    if ("donut", ref) not in _CACHE:
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        _CACHE["donut", ref] = (tf.DonutProcessor.from_pretrained(ref),
                                tf.VisionEncoderDecoderModel.from_pretrained(ref).to(dev).eval(), dev)
    proc, model, dev = _CACHE["donut", ref]
    prompt = os.getenv("DONUT_TASK_PROMPT", "<s_cord-v2>")
    inv = Invoice(extractor="donut")
    for page in doc.pages:
        pix = proc(page_image(doc, page), return_tensors="pt").pixel_values.to(dev)
        ids = proc.tokenizer(prompt, add_special_tokens=False, return_tensors="pt").input_ids.to(dev)
        with torch.no_grad():
            out = model.generate(pix, decoder_input_ids=ids, max_length=model.decoder.config.max_position_embeddings,
                                 pad_token_id=proc.tokenizer.pad_token_id, eos_token_id=proc.tokenizer.eos_token_id,
                                 use_cache=True, num_beams=1)
        seq = proc.batch_decode(out)[0].replace(proc.tokenizer.eos_token, "").replace(proc.tokenizer.pad_token, "")
        data = proc.token2json(re.sub(r"<.*?>", "", seq, count=1).strip())
        for path, raw in _flat(data):
            name = CORD_MAP.get(path) or (path.split(".")[-1] if path.split(".")[-1] in FIELDS else None)
            if name:
                _merge(inv, name, ground(doc, name, raw, 0.7, locale))
    return inv


# ---------------- T3.5 LayoutLMv3 / GeoLayoutLM, T3.7 RoBERTa
def _hf_tagger(env: str, use_boxes: bool):
    torch, tf = _need("torch", "transformers")
    ref = model_ref(env, hint="train with train/train_layoutlmv3.py" if use_boxes else "token-classification RoBERTa trained on the train/ JSONL")
    if (env, ref) not in _CACHE:
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        enc = (tf.AutoProcessor.from_pretrained(ref, apply_ocr=False) if use_boxes
               else tf.AutoTokenizer.from_pretrained(ref, add_prefix_space=True))
        _CACHE[env, ref] = (enc, tf.AutoModelForTokenClassification.from_pretrained(ref).to(dev).eval(), dev)
    return (torch, *_CACHE[env, ref])


def _make_predict(env: str, use_boxes: bool, doc: Document):
    torch, enc, model, dev = _hf_tagger(env, use_boxes)
    images = {}

    def predict(page, chunk, ordered):
        texts = [w.text for w in chunk]
        if use_boxes:
            if page.number not in images:
                images[page.number] = page_image(doc, page)
            dims = page_dims(ordered)
            e = enc(images[page.number], texts, boxes=[norm_box(w, dims) for w in chunk], truncation=True,
                    max_length=512, return_tensors="pt")
        else:
            e = enc(texts, is_split_into_words=True, truncation=True, max_length=512, return_tensors="pt")
        wid = e.word_ids(0)
        with torch.no_grad():
            probs = model(**e.to(dev)).logits[0].softmax(-1)
        out, seen = [("O", 0.0)] * len(chunk), set()
        for t, wi in enumerate(wid):  # first sub-token carries the word's label
            if wi is not None and wi not in seen:
                seen.add(wi)
                c, k = probs[t].max(0)
                out[wi] = (model.config.id2label[int(k)], float(c))
        return out
    return predict


def extract_layoutlmv3(doc: Document, locale="IN") -> Invoice:
    """T3.5. Fine-tuned LayoutLMv3 token classifier (env LAYOUTLMV3_MODEL, dir from train/train_layoutlmv3.py).
    Input: Page.words (boxes normalised to 0-1000), page image, BIO labels over FIELDS."""
    return tag_document(doc, "layoutlmv3", _make_predict("LAYOUTLMV3_MODEL", True, doc), locale)


def extract_roberta(doc: Document, locale="IN") -> Invoice:
    """T3.7. Text-only token classifier on reading-order words (env ROBERTA_KIE_MODEL; same BIO labels, no boxes)."""
    return tag_document(doc, "roberta", _make_predict("ROBERTA_KIE_MODEL", False, doc), locale)


def extract_geolayoutlm(doc: Document, locale="IN") -> Invoice:
    """T3.5 alt. GeoLayoutLM is not in HF transformers. Clone it and set GEOLAYOUTLM_REPO to a dir that also contains
    `ap_geolayoutlm_hook.py` exposing  predict(words: list[str], boxes: list[[x0,y0,x1,y1]] (0-1000), image: PIL.Image)
    -> list[(bio_label, conf)]  (one per word, labels from ap.leaves.extract_ml.LABELS). The hook loads your checkpoint."""
    repo = os.getenv("GEOLAYOUTLM_REPO")
    if not repo or not (Path(repo) / "ap_geolayoutlm_hook.py").exists():
        raise Unavailable("set GEOLAYOUTLM_REPO to a GeoLayoutLM checkout containing ap_geolayoutlm_hook.py (see extract_geolayoutlm docstring)")
    if repo not in sys.path:
        sys.path.insert(0, repo)
    hook = importlib.import_module("ap_geolayoutlm_hook")
    images = {}

    def predict(page, chunk, ordered):
        images.setdefault(page.number, page_image(doc, page))
        dims = page_dims(ordered)
        return hook.predict([w.text for w in chunk], [norm_box(w, dims) for w in chunk], images[page.number])
    return tag_document(doc, "geolayoutlm", predict, locale)


# ---------------- T3.6 YOLOv8 field detector
def extract_yolo(doc: Document, locale="IN") -> Invoice:
    """T3.6. Ultralytics YOLOv8 (AGPL-3.0, see module docstring) with weights YOLO_KILE_WEIGHTS (local .pt from
    train/train_yolo.py; class names = FIELDS). Text in each detected box is read from Page.words; best box per field wins."""
    (ul,) = _need("ultralytics")
    w_path = os.getenv("YOLO_KILE_WEIGHTS")
    if not w_path or not Path(w_path).is_file():
        raise Unavailable("set YOLO_KILE_WEIGHTS to a trained YOLOv8 .pt file (train/train_yolo.py)")
    if w_path not in _CACHE:
        _CACHE[w_path] = ul.YOLO(w_path)
    model = _CACHE[w_path]
    inv = Invoice(extractor="yolo")
    for pno, rws in doc_rows(doc):
        page = next(p for p in doc.pages if p.number == pno)
        words = [w for r in rws for w in r]
        W, H = page_dims(words)
        res = model.predict(page_image(doc, page), conf=0.25, verbose=False)[0]
        for b in res.boxes:
            name, conf = res.names[int(b.cls)], float(b.conf)
            x0, y0, x1, y1 = b.xyxyn[0].tolist()
            inside = [w for w in words if x0 * W <= (w.x0 + w.x1) / 2 <= x1 * W and y0 * H <= (w.y0 + w.y1) / 2 <= y1 * H]
            text = " ".join(w.text for r in rows(inside) for w in r)
            _merge(inv, name, ground(doc, name, text, conf, locale))
    return inv


# ---------------- T3.8 few-shot vendor adapter (pure Python)
def _adapter_path() -> Path:
    return Path(os.getenv("VENDOR_ADAPTER_PATH", "data/vendor_adapters.json"))


def _load() -> dict:
    p = _adapter_path()
    return json.loads(p.read_text("utf-8")) if p.exists() else {}


def vendor_keys(doc: Document) -> list[str]:
    """Candidate adapter keys, best first: 'tax:<GSTIN>' (never the buyer's), then 'name:<first line, normalised>'."""
    lines = [l for p in doc.pages for l in p.lines if l.strip()]
    keys = []
    for l in lines:
        m = P["vendor_tax_id"].search(l)
        if m and m.group(1).upper() != OWN_TAX_ID:
            keys.append("tax:" + m.group(1).upper())
            break
    if lines:
        keys.append("name:" + norm_name(lines[0].split(" | ")[0]))
    return keys


def _n(s) -> str:
    return re.sub(r"[,\s]", "", str(s)).lower()


def _find(row, toks):
    for i in range(len(row) - len(toks) + 1):
        if all(_n(row[i + k].text) == _n(t) for k, t in enumerate(toks)):
            return i


def record_correction(vendor_id: str | None, doc: Document, field: str, correct_value) -> dict:
    """Learn where `correct_value` sits relative to its label (left of it on the same row, else the words above it) and
    store the anchor under vendor_id (None -> vendor_keys(doc)[0]). Each repeat of the same anchor raises its count."""
    vendor_id = vendor_id or (vendor_keys(doc) or [None])[0]
    if not vendor_id:
        raise ValueError("cannot resolve a vendor id for this document")
    toks = str(correct_value).split()
    hits = [(rws, ri, i) for _, rws in doc_rows(doc) for ri, row in enumerate(rws) if (i := _find(row, toks)) is not None]
    if not hits:
        raise ValueError(f"value {correct_value!r} not found among the document words")
    rws, ri, i = hits[-1] if field in MONEY else hits[0]
    row = rws[ri]
    left = row[max(0, i - 3):i]
    cut = max([k for k, w in enumerate(left[:-1]) if w.text.endswith(":")], default=-1)
    left = left[cut + 1:]
    if left and re.search(r"[A-Za-z]", " ".join(w.text for w in left)):
        anchor = {"rel": "left", "label": " ".join(w.text.lower() for w in left)}
    else:
        v0, v1 = row[i].x0, row[i + len(toks) - 1].x1
        above = [w for w in rws[ri - 1] if w.x1 >= v0 - 5 and w.x0 <= v1 + 5] if ri else []
        if not above:
            raise ValueError("no label found left of or above the value")
        anchor = {"rel": "above", "label": " ".join(w.text.lower() for w in above)}
    anchor["ntok"] = len(toks)
    data = _load()
    lst = data.setdefault(vendor_id, {}).setdefault(field, [])
    old = next((a for a in lst if (a["rel"], a["label"], a["ntok"]) == (anchor["rel"], anchor["label"], anchor["ntok"])), None)
    if old:
        old["n"] += 1
    else:
        lst.append(anchor | {"n": 1})
    p = _adapter_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=1), "utf-8")
    return anchor


def _apply(a: dict, drows) -> str | None:
    lab, n = a["label"].split(), a["ntok"]
    for _, rws in drows:
        for ri, row in enumerate(rws):
            i = _find(row, lab)
            if i is None:
                continue
            if a["rel"] == "left":
                vals = row[i + len(lab):i + len(lab) + n]
            else:
                vals = [w for w in rws[ri + 1] if w.x0 >= row[i].x0 - 5][:n] if ri + 1 < len(rws) else []
            if len(vals) == n:
                return " ".join(w.text for w in vals)


def extract_with_adapter(doc: Document, locale="IN") -> Invoice:
    """T3.8. extract_regex, then override/fill fields from stored per-vendor anchors (most-confirmed anchor first).
    No adapter for the vendor, or no word boxes on the page -> plain regex result."""
    inv = extract_regex(doc, locale)
    inv.extractor = "vendor_adapter"
    store = _load()
    key = next((k for k in vendor_keys(doc) if k in store), None)
    if key is None:
        return inv
    try:
        drows = doc_rows(doc)
    except Unavailable:
        return inv
    for field, anchors in store[key].items():
        for a in sorted(anchors, key=lambda a: -a["n"]):
            raw = _apply(a, drows)
            ev = ground(doc, field, raw, 0.97, locale) if raw else None
            if ev:
                inv.fields[field] = ev
                break
    return inv


EXTRACTORS = {"donut": extract_donut, "layoutlmv3": extract_layoutlmv3, "geolayoutlm": extract_geolayoutlm,
              "yolo": extract_yolo, "roberta": extract_roberta, "vendor_adapter": extract_with_adapter}
