# Next steps: how to improve the external-set results

This plan is based on what actually failed on the 316 external documents (`eval/real_v3_gemini.json`), plus a short
literature check (sources at the end).

## 1. What fails today (hybrid = rules + Gemini)

| Error class | Count | Example | Root cause |
|---|---|---|---|
| Photo / handwriting: field **missing** | ~45 fields | `ieb/photo-*`, handwritten books | OCR text is broken (perspective, blur). Neither the rules nor the LLM can read what OCR lost |
| Vendor **wrong** | 29 IEB, 54 GST | buyer or slogan taken as vendor; GST regional | Vendor taken from "the first header line", not from the seller block or tax ID |
| Dual-currency invoice: total and currency **wrong** | 8 | `currency-dual-usd-zar-*`: read USD 179.62, key ZAR 3314.20 | Two totals on the page; we pick the first instead of abstaining |
| Currency symbol not mapped | 6 | `K` (ZMW), `NS` (OCR of N$), `RS.` | Symbol table is incomplete and case-sensitive |
| Credit note: number **wrong** | 5 | read `TI044370` (the original invoice) instead of `CRN-42418` | Reader does not know a credit note has its own number label |
| A date read as the invoice number | 3 | number `02/08/2025` | No guard against it |
| Real invoices (invoice2data) missing number and date | ~15 | French, German, Dutch labels | Labels only in English and Indian formats |

**Key finding: agreement is a strong confidence signal.**
- Rules and Gemini give the same value on 74% of fields (925 of 1257). Only 11 of those were wrong (1.2%), and almost
  all of them are the dual-currency trap.
- Gemini alone gets 22 fields wrong.
- So "both agree → auto; disagree or only one read it → review" gives near-zero wrong values. What is lost is
  automation, not safety.

## 2. What the research says

- **Vision models vs OCR + LLM:**
  - Recent benchmarks find that strong multimodal LLMs reading the page image directly match or beat OCR + text LLM,
    and that OCR can even hurt the strongest models (arXiv 2603.02789, 2509.04469).
  - The gap is largest on photos and scans: exactly our "missing" bucket.
  - Noisy-document benchmarks report that OCR errors corrupt values even when the right key is found (2609.17538).
- **Grounding is the weak point of multimodal models** (UNIKIE-BENCH, 2602.07038). Our quote / bounding-box grounding
  stays: the image helps the model *find* the value; the OCR text and coordinates *prove* it.
- **Practitioners still report that a good OCR pipeline beats vision-only models on clean documents.** That supports
  keeping hybrid, not replacing it.
- **Open models:**
  - Qwen3-VL scores about 84 on key-information extraction in the Nanonets IDP benchmark (235B model).
  - Small OCR-specialised models (Qianfan-OCR 4B) report beating it.
  - These are the candidates for the "shrink later" step.
- **Fine-tuning:** the DocILE baselines (LayoutLMv3) need thousands of labelled documents. Fine-tuning is worth it
  only for distilling into a small model, after the large-model pipeline is good.

## 3. The improved approach: "two readers, agreement decides"

```
PDF / photo ─┬─ OCR text + boxes ── rules reader ────────┐
             │                                             ├─ per-field vote ─► agree: use value (grounded)
             └─ page image + OCR text ── vision LLM reader ┘                  disagree or one empty: hold for review
                                         (Gemini Flash-Lite; Qwen-VL later)
```

- **The LLM sees the image as well as the OCR text,** so photos and handwriting become readable.
- **Every LLM value must still be found in the OCR text** (fuzzy match for OCR noise), with its bounding box.
  Otherwise it is treated as unverified. A value nobody can point to on the page is never auto-approved.
- **Per-field vote:** agreement means confident, disagreement means NEEDS_REVIEW with both readings shown in the UI.
  This replaces "hybrid only calls the LLM when unsure": one LLM call per invoice is affordable (Gemini, 500/day).
- **Hard abstain rules,** to avoid confident mistakes:
  - two currencies or two "total" lines in different currencies → AWAITING_INFO;
  - an invoice number that parses as a date → drop it;
  - a credit note → use its own number label.

## 4. Work plan, in order (cheapest gain first)

| # | Step | Effort | Expected gain |
|---|---|---|---|
| 1 | Generic reader fixes (all of section 1's small classes, 5 parts listed below the table) | ~2 h | About 20 fewer wrong values; i2d number/date up |
| 2 | Per-field agreement vote and confidence ("two readers") + UI shows both readings | ~3 h | Wrong values on auto-accepted fields to ≈0; report coverage vs error |
| 3 | Vendor from the seller block and tax ID (GSTIN, VAT, ABN), matched against the master by ID first | ~2 h | Vendor 56% → 80%+ on GST; fewer unknown-vendor holds |
| 4 | Vision input for Gemini (page image + OCR), fuzzy OCR grounding | ~3 h | Photo/handwritten "missing" bucket roughly halved |
| 5 | Image clean-up before OCR (deskew, perspective, contrast with OpenCV) | ~1 h | Helps rules and LLM on photos, no API cost |
| 6 | Re-run Qwen3-14B and Qwen3-VL-8B on the same sets; decide the free-hosting model | HPC | Choose the model to shrink to |
| 7 | Only then: LoRA-distil a small model on the big model's agreed outputs (+ DocILE if access is granted) | days | Same accuracy with no API |

Step 1 covers five things:
- currency map: K→ZMW, N$/NS→NAD, case-insensitive;
- dual-currency abstain;
- the "number is not a date" guard;
- the credit-note label;
- French, German and Dutch labels (Facture n°, Rechnungsnummer, Factuurnummer, Datum).

**How to measure success:** report two numbers per field, not one accuracy figure.
- **Coverage:** the share of fields filled automatically.
- **Error rate on what was filled:** the dangerous number.

The target is under 0.5% error at 80%+ coverage on IEB and GST. It must be honestly labelled: these sets are
synthetic, and only invoice2data (11 documents) is real.

## Sources
- [Multi-Modal Vision vs. Text-Based Parsing for Invoice Processing (arXiv 2509.04469)](https://arxiv.org/html/2509.04469v1)
- [Benchmark of multimodal LLMs on business documents (arXiv 2603.02789)](https://arxiv.org/html/2603.02789)
- [From Pixels to Pairs: key-value extraction in noisy documents (arXiv 2609.17538)](https://arxiv.org/pdf/2609.17538)
- [UNIKIE-BENCH (arXiv 2602.07038)](https://www.arxiv.org/pdf/2602.07038)
- [Invoice information extraction: methods and evaluation (arXiv 2510.15727)](https://arxiv.org/pdf/2510.15727)
- [Nanonets IDP Core Bench](https://benchmarking.nanonets.com/benchmarks/idp)
- [DocILE benchmark (arXiv 2302.05658)](https://arxiv.org/pdf/2302.05658)
