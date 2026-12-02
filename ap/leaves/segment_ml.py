"""SP1 learned / LLM page-stream segmenters (T1.2-T1.6). Same contract as ap.ingest.segment_rules.

Heavy libs (lightgbm, torch, transformers) are imported inside functions. Missing model/key/GPU -> ap.ingest.Unavailable.
"""
import json
import math
import os
import random
import re
from collections import Counter
from dataclasses import replace
from decimal import Decimal

from ..ingest import Unavailable
from ..models import Document, Page
from ..money import parse_amount

_INV = re.compile(r"(?:invoice|inv)\s*(?:no|number|num|#)?\s*[.:#-]*\s*([A-Z0-9/\-]*\d[A-Z0-9/\-]*)", re.I)
_PAGEOF = re.compile(r"page\s*(\d+)\s*(?:of|/)\s*(\d+)", re.I)
_CONT = re.compile(r"\(\s*continued\s*\)|continued\s+(?:from|on)", re.I)
_TOT = re.compile(r"sub\s*-?total|taxable\s+value|grand\s+total|total\s+(?:amount|due|payable)|amount\s+due|"
                  r"balance\s+due|net\s+payable|\btotal\b", re.I)
_AMT = re.compile(r"\(?-?\d[\d,]*\.\d{2}\)?")


def _text(p: Page) -> str:
    return "\n".join(p.lines)


def _inv(p: Page) -> str:
    m = _INV.search("\n".join(p.lines[:15]))
    return m.group(1).upper() if m else ""


def _pageof(p: Page):
    m = _PAGEOF.findall(_text(p))
    return (int(m[-1][0]), int(m[-1][1])) if m else None


def _docs(name, sha, pages, starts) -> list[Document]:
    groups: list[list[Page]] = []
    for p, s in zip(pages, starts):
        if s or not groups:
            groups.append([p])
        else:
            groups[-1].append(p)
    return [Document(name, sha, g, segment=f"pages {g[0].number}-{g[-1].number} of {len(pages)}") for g in groups]


# ---------------------------------------------------------------- T1.2 GBDT
def _tok(s):
    return re.findall(r"[a-z0-9]+", s.lower())


def _features(pages: list[Page]) -> list[list[float]]:
    """One vector per adjacent pair (pages[i-1], pages[i]), i = 1..n-1."""
    full = [Counter(_tok(_text(p))) for p in pages]
    head = [Counter(_tok(" ".join(p.lines[:6]))) for p in pages]
    n = len(pages)
    df = Counter(t for c in full for t in c)
    idf = {t: math.log((1 + n) / (1 + d)) + 1 for t, d in df.items()}

    def cos(a, b):
        dot = sum(a[t] * b[t] * idf[t] ** 2 for t in a.keys() & b.keys())
        na = math.sqrt(sum((v * idf[t]) ** 2 for t, v in a.items()))
        nb = math.sqrt(sum((v * idf[t]) ** 2 for t, v in b.items()))
        return dot / (na * nb) if na and nb else 0.0

    rows = []
    for i in range(1, n):
        a, b = pages[i - 1], pages[i]
        ia, ib, pa, pb = _inv(a), _inv(b), _pageof(a), _pageof(b)
        rows.append([
            cos(head[i - 1], head[i]), cos(full[i - 1], full[i]),
            float(bool(ia and ib and ia != ib)), float(bool(ia)), float(bool(ib)),
            float(pb[0]) if pb else 0.0, float(bool(pb and pb[0] > 1)), float(bool(pb and pb[0] == 1)),
            float(bool(pa and pa[0] == pa[1])), float(pb is not None),
            float(len(a.lines)), float(len(b.lines)),
            float(bool(a.lines and b.lines and a.lines[0] == b.lines[0])),
            float(bool(_CONT.search(_text(b)))),
            float(bool(_TOT.search(_text(a)))), float(bool(_TOT.search(_text(b)))),
        ])
    return rows


def train_gbdt(examples, path: str) -> int:
    """examples: list of (pages, labels); labels[i] True if pages[i] starts a new document (labels[0] ignored).
    Trains LightGBM on adjacent-page features and saves to `path`. Returns number of training pairs."""
    try:
        import lightgbm as lgb
    except ImportError as e:
        raise Unavailable("lightgbm not installed (pip install lightgbm)") from e
    X, y = [], []
    for pages, labels in examples:
        X += _features(pages)
        y += [int(bool(l)) for l in labels[1:len(pages)]]
    if len(set(y)) < 2:
        raise ValueError("training needs both boundary and non-boundary pairs")
    m = lgb.LGBMClassifier(n_estimators=200, learning_rate=0.05, num_leaves=15, min_child_samples=5, verbose=-1)
    m.fit(X, y)
    m.booster_.save_model(path)
    return len(y)


def synth_bundles(docs: list[Document], n: int = 200, max_docs: int = 4, seed: int = 0):
    """Build labelled training streams by concatenating single-invoice Documents (e.g. parsed from corpus/pdfs).
    Returns [(pages, labels)] ready for train_gbdt. Page numbers are renumbered; page text is untouched."""
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        pick = rng.sample(docs, min(len(docs), rng.randint(1, max_docs)))
        pages, labels = [], []
        for d in pick:
            for j, p in enumerate(d.pages):
                pages.append(replace(p, number=len(pages) + 1))
                labels.append(j == 0)
        out.append((pages, labels))
    return out


_GBDT = {}


def segment_gbdt(name, sha, pages):
    """T1.2 pairwise boundary classifier. Needs `pip install lightgbm` and SEGMENT_GBDT_MODEL=<file from train_gbdt>.
    SEGMENT_GBDT_THRESHOLD (default 0.5) is the boundary probability cut-off."""
    path = os.getenv("SEGMENT_GBDT_MODEL")
    if not path or not os.path.exists(path):
        raise Unavailable("T1.2 needs a trained model: set SEGMENT_GBDT_MODEL to a file written by "
                          "ap.leaves.segment_ml.train_gbdt (train on labelled bundles / synth_bundles)")
    try:
        import lightgbm as lgb
    except ImportError as e:
        raise Unavailable("lightgbm not installed (pip install lightgbm)") from e
    if path not in _GBDT:
        _GBDT[path] = lgb.Booster(model_file=path)
    X = _features(pages)
    thr = float(os.getenv("SEGMENT_GBDT_THRESHOLD", "0.5"))
    probs = _GBDT[path].predict(X) if X else []
    return _docs(name, sha, pages, [True] + [p >= thr for p in probs])


# ---------------------------------------------------------------- T1.3 LayoutLMv3 pairwise
def segment_pairwise_layoutlm(name, sha, pages):
    """T1.3 LayoutLMv3 sequence classifier over (tail of page i-1 words, head of page i words + page-i image).
    Needs CUDA, `transformers`+`torch`, a FINE-TUNED 2-label checkpoint in SEGMENT_LAYOUTLM_MODEL (label 1 = new doc),
    pages with .words and .image_png populated. Processor id: SEGMENT_LAYOUTLM_PROCESSOR (default microsoft/layoutlmv3-base).
    Non-local ids need ALLOW_HF_DOWNLOAD."""
    ckpt = os.getenv("SEGMENT_LAYOUTLM_MODEL")
    if not ckpt:
        raise Unavailable("T1.3 needs SEGMENT_LAYOUTLM_MODEL = a LayoutLMv3 checkpoint fine-tuned for page-pair boundary "
                          "(2 labels); none is shipped")
    proc_id = os.getenv("SEGMENT_LAYOUTLM_PROCESSOR", "microsoft/layoutlmv3-base")
    for ident in (ckpt, proc_id):
        if not os.path.isdir(ident) and not os.getenv("ALLOW_HF_DOWNLOAD"):
            raise Unavailable(f"T1.3 would download '{ident}' from Hugging Face: set ALLOW_HF_DOWNLOAD=1")
    try:
        import torch
        from transformers import AutoModelForSequenceClassification, LayoutLMv3Processor
    except ImportError as e:
        raise Unavailable("T1.3 needs torch and transformers") from e
    if not torch.cuda.is_available():
        raise Unavailable("T1.3 needs a CUDA GPU (torch.cuda.is_available() is False)")
    if any(p.image_png is None or not p.words for p in pages):
        raise Unavailable("T1.3 needs Page.words and Page.image_png on every page (parser must populate image_png)")
    import io
    from PIL import Image
    proc = LayoutLMv3Processor.from_pretrained(proc_id, apply_ocr=False)
    model = AutoModelForSequenceClassification.from_pretrained(ckpt).cuda().eval()

    def norm(p, w):
        W = max(x.x1 for x in p.words) or 1
        H = max(x.y1 for x in p.words) or 1
        return [int(1000 * w.x0 / W), int(1000 * w.y0 / H), int(1000 * w.x1 / W), int(1000 * w.y1 / H)]

    starts = [True]
    for a, b in zip(pages, pages[1:]):
        wa, wb = sorted(a.words, key=lambda w: (w.y0, w.x0))[-80:], sorted(b.words, key=lambda w: (w.y0, w.x0))[:150]
        words = [w.text for w in wa] + [w.text for w in wb]
        boxes = [norm(a, w) for w in wa] + [norm(b, w) for w in wb]
        img = Image.open(io.BytesIO(b.image_png)).convert("RGB")
        enc = proc(img, words, boxes=boxes, truncation=True, max_length=512, return_tensors="pt").to("cuda")
        with torch.no_grad():
            starts.append(int(model(**enc).logits.argmax(-1)) == 1)
    return _docs(name, sha, pages, starts)


# ---------------------------------------------------------------- LLM plumbing
def _llm(prompt: str) -> str:
    from .. import extract
    prov = os.getenv("SEGMENT_LLM_PROVIDER", "anthropic")
    if prov not in extract.PROVIDERS:
        raise Unavailable(f"SEGMENT_LLM_PROVIDER '{prov}' not in {list(extract.PROVIDERS)}")
    return extract._llm_complete(prov, prompt)


def _json(raw: str) -> dict:
    m = re.search(r"\{.*\}", raw or "", re.S)
    try:
        return json.loads(m.group(0))
    except (AttributeError, ValueError) as e:
        raise Unavailable(f"LLM returned invalid JSON: {(raw or '')[:200]!r}") from e


# ---------------------------------------------------------------- T1.4 full stream
def segment_llm_fullstream(name, sha, pages):
    """T1.4 whole page stream (text, each page truncated to SEGMENT_PAGE_CHARS=2500) -> {"starts":[page numbers]}.
    Needs the provider key (SEGMENT_LLM_PROVIDER, default anthropic). Invalid/out-of-range JSON -> Unavailable."""
    cap = int(os.getenv("SEGMENT_PAGE_CHARS", "2500"))
    body = "\n".join(f"=== PAGE {p.number} ===\n{_text(p)[:cap]}" for p in pages)
    prompt = ("The following pages come from ONE PDF that may contain several separate invoices (an invoice can span "
              "several pages; continuation pages may lack a header). List the page numbers on which a NEW invoice "
              'begins. Reply with JSON only: {"starts":[1, ...]}\n\n' + body)
    d = _json(_llm(prompt))
    nums = {p.number for p in pages}
    try:
        s = {int(x) for x in d["starts"]}
    except (KeyError, TypeError, ValueError) as e:
        raise Unavailable(f"LLM JSON lacks a valid 'starts' list: {d}") from e
    if not s <= nums:
        raise Unavailable(f"LLM returned page numbers not in the file: {sorted(s - nums)}")
    s.add(pages[0].number)
    return _docs(name, sha, pages, [p.number in s for p in pages])


# ---------------------------------------------------------------- T1.5 / T1.6 RICoT
def _amounts(line: str) -> list[Decimal]:
    return [a for a in (parse_amount(t) for t in _AMT.findall(line)) if a is not None]


def _page_money(p: Page) -> tuple[Decimal, list[Decimal]]:
    """(sum of line-item amounts, all amounts printed on total-ish lines). Item row = non-total line with >= 2 decimals,
    amount = last one."""
    items, totals = Decimal(0), []
    for l in p.lines:
        a = _amounts(l)
        if _TOT.search(l):
            totals += a
        elif len(a) >= 2:
            items += a[-1]
    return items, totals


def _seg(p: Page) -> dict:
    s = {"start": p.number, "inv": "", "head": p.lines[:3], "n": 0, "sum": Decimal(0), "seen_total": False,
         "closed": False, "pageof": None}
    return _extend(s, p)


def _extend(s: dict, p: Page) -> dict:
    """Recurrent state update: the 'summary' carried between windows."""
    items, totals = _page_money(p)
    s["n"] += 1
    s["inv"] = s["inv"] or _inv(p)
    s["sum"] += items
    s["seen_total"] |= bool(totals)
    s["closed"] = s["sum"] > 0 and any(abs(s["sum"] - t) <= Decimal("0.01") for t in totals)
    s["pageof"] = _pageof(p) or s["pageof"]
    return s


def _rule(s: dict, p: Page):
    """Explicit textual markers only."""
    po = _pageof(p)
    if _CONT.search(_text(p)) or (po and po[0] > 1):
        return "CONTINUE"
    if po and po[0] == 1:
        return "NEW"
    inv = _inv(p)
    if inv and s["inv"] and inv != s["inv"]:
        return "NEW"
    return None


def _ricot_llm(s: dict, prev: list[Page], p: Page) -> str:
    state = (f"active segment: started page {s['start']}, {s['n']} page(s), invoice no '{s['inv'] or '?'}', "
             f"opening lines {s['head']}, running line-item sum {s['sum']}, total printed yet: {s['seen_total']}")
    ctx = "\n".join(f"--- previous page {q.number} ---\n{_text(q)[:800]}" for q in prev)
    prompt = (f"You segment a stream of PDF pages into separate invoices, one page at a time.\n{state}\n\n{ctx}\n"
              f"--- INCOMING page {p.number} ---\n{_text(p)[:2500]}\n\n"
              'Does the incoming page CONTINUE the active invoice or start a NEW one? '
              'Reply with JSON only: {"decision":"CONTINUE"} or {"decision":"NEW"}')
    d = _json(_llm(prompt)).get("decision")
    if d not in ("CONTINUE", "NEW"):
        raise Unavailable(f"LLM decision not CONTINUE/NEW: {d!r}")
    return d


def _ricot(name, sha, pages, arith: bool):
    seg, starts, llm_ok = _seg(pages[0]), [True], True
    for i in range(1, len(pages)):
        p = pages[i]
        verdict = None
        if llm_ok:
            try:
                verdict = _ricot_llm(seg, pages[max(0, i - 3):i][-2:], p)  # window = up to 2 previous pages + incoming
            except Unavailable:
                if not arith:
                    raise
                llm_ok = False
        if not arith:
            dec = verdict
        else:
            rule = _rule(seg, p)
            if rule:
                dec = rule
            elif seg["closed"]:  # accumulated items == a printed total: invoice is complete
                dec = "NEW"
            elif verdict:
                dec = verdict
            else:  # no LLM: open invoice (no total printed yet, same/no invoice no) keeps absorbing pages
                dec = "CONTINUE" if not seg["seen_total"] else "NEW"
        starts.append(dec == "NEW")
        seg = _seg(p) if dec == "NEW" else _extend(seg, p)
    docs = _docs(name, sha, pages, starts)
    if arith and not llm_ok:
        for d in docs:
            d.flags.append("SEGMENT_NO_LLM")
    return docs


def segment_ricot(name, sha, pages):
    """T1.5 RICoT-style recurrent segmentation (prompt-only reimplementation; no official code).
    Slide a window (2 previous pages + incoming page, stride 1) over the stream. Between windows we carry a recurrent
    summary of the ACTIVE segment (start page, invoice no, opening lines, page count, running line-item sum, whether a
    total was seen) that is rebuilt deterministically after each decision and injected in the next prompt. The LLM
    answers CONTINUE/NEW for the incoming page. Needs an LLM (SEGMENT_LLM_PROVIDER); failure -> Unavailable."""
    return _ricot(name, sha, pages, arith=False)


def segment_ricot_arith(name, sha, pages):
    """T1.6 = T1.5 + deterministic running line-item sum continuity. Precedence: explicit markers ('(continued)',
    'Page k of N' k>1 -> CONTINUE; 'Page 1 of N' or a different invoice number -> NEW) > arithmetic closure (sum of
    line amounts since segment start equals any amount on a Total/Sub Total/Taxable Value line -> next page is NEW)
    > LLM CONTINUE/NEW. WITHOUT an LLM (key missing / call fails) it runs rules + arithmetic only (an open invoice
    with no printed total absorbs the next page) and tags every Document with flag SEGMENT_NO_LLM."""
    return _ricot(name, sha, pages, arith=True)


SEGMENTERS = {"gbdt": segment_gbdt, "layoutlm_pairwise": segment_pairwise_layoutlm,
              "llm_fullstream": segment_llm_fullstream, "ricot": segment_ricot, "ricot_arith": segment_ricot_arith}
