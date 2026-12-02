# Datasets, approaches and everything done

## The problem statement (PS-1, quoted from `ASA Case Study — Candidate Guide.pdf`)

> **PS-1 · FINANCE / AP: Invoice processing, from PDF to decision**
>
> A mid-size company receives hundreds of vendor invoices every month — all by email, all as PDFs. Someone on the AP
> team opens each one, finds the matching purchase order in a spreadsheet, checks whether the numbers line up, and
> decides what to do with it. It's repetitive, it's slow, and it's the kind of work where a tired person on a Friday
> afternoon makes expensive mistakes.
>
> The invoices themselves are messy. Different vendors format them differently. Some are clean PDFs with
> machine-readable text. Some are scanned images. Line items might be itemised or bundled. Tax might be embedded or
> separated. PO references might be explicit or implied. And sometimes critical information is just missing — no
> invoice number, no date, no clear total.
>
> On the other side is a procurement system with its own logic — approved vendors, PO amounts, tolerance thresholds,
> duplicate detection rules. Matching an invoice to a PO isn't always obvious. A vendor might split a single PO into
> multiple invoices. Amounts might be close but not exact. The process has to make a decision — and be able to
> explain it.
>
> Build a process that takes an invoice as input and produces a clear, reasoned decision as output — with everything
> that happened in between visible. You decide what to extract, how to validate, what rules matter, and what the
> output looks like.
>
> **Edge cases — you define them.** Design and build 2–4 edge cases of your own. They should be realistic scenarios
> where the process has to behave differently from the happy path — situations that reveal how flexible and
> deliberate your logic is. Don't pick trivial ones. The edge cases you choose tell us how well you understand the
> problem.

**What must be submitted (from the same guide):**

1. **A working automated process, live and runnable.** It takes real inputs, runs the logic and produces a real
   output. The UI is graded:
   - a **live run view** showing each stage as it executes;
   - a **dashboard** showing history, status and outputs across runs.
2. **A 5-minute demo video:** the happy path running live, then at least one edge case, narrated.
3. **Later:** a live demo in the interview (happy path plus the prepared edge cases).

**Rules from the FAQ:**
- Any tools or AI are allowed, except Zamp or Pace.
- Synthetic test data is allowed ("make a few realistic invoice PDFs and a PO dataset").

---

One place for:
- every approach we tried;
- how the test data was made and what each set contains;
- what we found.

Exact result tables are in `PROJECT_REPORT.md` and `eval/*.md`. The chosen design is explained in `APPROACH.md`.

---

## Part 1: The approaches

### 1.1 Starting material

| File | What it gave us |
|---|---|
| `ASA Case Study — Candidate Guide.pdf` | The brief: PS-1, PDF → reasoned decision, every stage visible, live link, 2–4 non-trivial edge cases |
| `research.md` | Literature review: 8 sub-problems (SP1–SP8), about 40 published approaches, novel ideas A1–D3 |
| `collection.md` | The "arena" winning spec (`a016`), used as the **baseline** to beat |
| `edgecase.md` | Edge-case inventory (categories A–L), the 4 chosen cases EC1–EC4, and the decision policy. This is the **answer key** for our test sets |

### 1.2 The pipeline: 8 swappable stages

Ingest → Extract → Confidence → Vendor → Validate → Duplicates → PO match → Decide (with atomic commit and audit
log). Every stage is a slot. An experiment swaps **one** slot and keeps the rest, so any change in the score comes
from that slot alone.

### 1.3 The experiment tree (75 experiments, `experiment_tree.md`)

Each row lists what was tried in that slot, and the winner.

| Slot | Options tried | Winner and why |
|---|---|---|
| Page splitting | Page-continuation rules, LLM splitter, gradient-boosted page classifier | Rules: same accuracy, 4–18× faster |
| Hidden-text sentinel | On / off | **On**: without it, an invoice with hidden "approve this" text **was approved** |
| PDF reading | PyMuPDF + RapidOCR, Tesseract, Docling, Table Transformer, SmolDocling, PaddleOCR-VL | PyMuPDF + RapidOCR. Docling 77%, Table Transformer 73%, SmolDocling 23% |
| Extraction | Regex, LLM (Qwen local, Gemini, Groq, Anthropic), hybrid, Donut, trained token classifiers | Qwen3-14B and the later layout-generic regex both reached 100%. Donut 23% |
| Confidence | Self-reported, token log-probabilities, 5-sample self-consistency, two-parser agreement, Hunter-Mapper, expected-loss gate | Self-reported. Log-probs and self-consistency matched it at 200–1000× the cost |
| Vendor | Rules (tax ID → name → fuzzy), dense embeddings, identity graph | Rules. Bank account must match the master |
| Arithmetic | Static sums, tax-mode search, tax-regime search, LLM checker, factor graph | Tax-regime search. Static sums 92% |
| Duplicates | Exact key, `a016` rule, Fellegi–Sunter, Isolation Forest, classified | Classified (confirmed / revision / suspected / recurring / new-FY). Exact key gave 1 false approval |
| PO match | Totals only, greedy lines, **MILP line allocation**, LLM agent, 3-way match | MILP. Totals only gave 2 false approvals |
| Line similarity | rapidfuzz, TF-IDF, sentence embeddings | rapidfuzz. Embeddings gave 1 false approval |
| Policy | `a016`, `edgecase.md` table, expected-loss, black-box model | `edgecase.md` table |

Baseline vs ours, at the time of the tree run:

| Pipeline | Development | Held-out |
|---|---|---|
| `collection.md` spec | 77% with **2 false approvals** | 19% |
| Our pipeline + Qwen3-14B | 100% / 0 | 100% / 0 |

### 1.4 Stress-testing loop (regex pipeline)

The loop: run every set, explain each failure, fix the root cause in the shared engine, rerun everything.

| Stage | Stress | Blind |
|---|---|---|
| Start | 40% | 23% |
| After all fixes | 100% | 100% |

Blind was **92% on first contact**, before any tuning on it.

About 15 controls were added because stress cases exposed them, among them:
- buyer entity;
- tax rate vs tax charged;
- freight not on the PO;
- cumulative line quantity;
- retrospective PO;
- multi-PO allocation;
- financial-year number restart;
- unit-of-measure packs;
- scan orientation.

### 1.5 The three reading strategies (details in `APPROACH.md`)

| Strategy | Result |
|---|---|
| **Rules only** | 100% on all 126 synthetic invoices, 0.1 s each, no AI |
| **AI-first** (LLM reads every invoice) | Up to 100× slower. Small models invent values |
| **Hybrid** (rules first, LLM only when unsure) | **Chosen**. 100% with Qwen3-14B |

### 1.6 Local model size sweep (for free hosting)

| Model | Seconds per invoice | Accuracy and false approvals (FA) |
|---|---|---|
| Qwen2.5-1.5B | 72 on free CPU | Broken JSON |
| Qwen3-1.7B | 208 on free CPU | Hybrid 96–100%, 1 FA |
| Qwen2.5-3B | 9.7 on GPU | Lost when the HPC disk filled |
| Qwen3-4B | 27.6 on GPU | Hybrid 96%, 1–2 FA |
| Qwen3-8B | 27.8 on GPU | Hybrid 96–98%, 1 FA |
| Qwen3-14B | – | 100%, 0 FA |

**Every false approval had the same cause:** on an invoice with no number or no total, the model invented one and
quoted another real line (the PO line or the subtotal) as proof.

**Fix:** the quoted line must carry the field's own label, and the value must be inside it. A re-score of every size
with the fix is running on the HPC.

### 1.7 API models (free keys)

Groq `openai/gpt-oss-120b` and Gemini `gemini-3.5-flash-lite` (3 keys each, with rotation). Cells: accuracy / false
approvals / false holds.

| Pipeline | Development | Stress | Held-out | Blind | Time (whole stress set) |
|---|---|---|---|---|---|
| **Hybrid + Groq** | 100% / 0 / 0 | 100% / 0 / 0 | 100% / 0 / 0 | 100% / 0 / 0 | 56 s |
| **Hybrid + Gemini** | 100% / 0 / 0 | 100% / 0 / 0 | 100% / 0 / 0 | 100% / 0 / 0 | 20 s |
| AI-first + Groq | 100% | 96% / 0 / 2 | 100% | 88% / 0 / 3 | 588 s |
| AI-first + Gemini | 100% | 98% / 0 / 1 | 100% | 92% / 0 / 2 | 148 s |

AI-first never approved wrongly. It only held good invoices for review: discount, two tax rates, a scan, an
implied PO, an outstanding balance.

### 1.8 Engineering around it

- Web app: live stage stream (SSE) plus a dashboard.
- Atomic commit under a DB lock: a concurrency test checks that two invoices can't double-spend one PO.
- Hash-chained audit log.
- Human override that requires a note.
- 54 automated tests.
- Hugging Face Space scaffold (Gradio SDK, free CPU / ZeroGPU).

---

## Part 2: The datasets

### 2.1 How the synthetic sets were made

Everything is generated by our own Python code, so every invoice has an exact answer key.

1. **Master data first** (`corpus/seed.py`, `corpus/stress_seed.py`):
   - 25 vendors: name, aliases, GSTIN, bank account, status, currency, domain;
   - about 117 POs: lines with item codes, quantities, prices, pack sizes; statuses OPEN / CANCELLED / CLOSED;
   - 18 earlier invoices in the history (approved, rejected, previous financial year), so duplicate and
     cumulative-billing cases have something to collide with.
2. **A scenario list.** Each scenario is one row from `edgecase.md`, written as a spec. For example:
   `vendor=V05, inv_no=INV-2026-001, po_refs=[PO-2026-601], lines=[...], tax=18%`, plus the **expected decision,
   reason codes and key fields**.
3. **A renderer** (`corpus/generate.py`, `render()`) draws the spec as a PDF with ReportLab. The spec controls:
   - the layout (label wording, column order, date format, number style);
   - extra blocks (bill-to first, notes, previous balance, after-total lines);
   - file-level tricks:
     - password, corrupt bytes;
     - hidden white text;
     - several invoices in one file;
     - scanned versions (rendered to an image at low DPI, with noise, blur or rotation, then wrapped back into a
       PDF, so the OCR path is exercised).
4. **A manifest** (`manifest.json`) per set stores the expected result for every invoice. The harness compares
   against it.

### 2.2 What each synthetic set contains

| Set | Files / invoices | Layouts | Contents |
|---|---|---|---|
| **Development** (`corpus/pdfs`) | 25 / 26 | A, B, C | Happy paths (itemised, scanned, within tolerance) and EC1–EC4 (implied PO, cumulative over-billing, duplicates/revisions/recurring, bundles). Controls: offsetting prices, changed bank account, unknown or inactive vendor, PO of another vendor, outstanding balance, arithmetic error, missing number, pro-forma, currency mismatch, prompt injection, 2 invoices in one PDF, corrupt file |
| **Held-out** (`corpus/heldout`) | 25 / 26 | D, E (never seen while writing the reader) | Same scenarios, new wording, Rate-before-Qty, extra S.No/HSN columns, other date formats |
| **Blind** (`corpus/blind`) | 25 / 26 | F, G (scored once before any fix) | Same scenarios, two more unseen layouts |
| **Stress** (`corpus/stress`) | 46 / 48 | Mixed | One invoice per hard case in `edgecase.md` A–L (list below) |

Stress cases by category:
- **A, ingestion:** mixed native and scanned, blurry, rotated, password, invoice + challan, vendor statement,
  3 invoices in one file.
- **B, extraction:** missing date, missing total, many dates and references, PO with letter O, bill-to first,
  scan with no number.
- **C, normalisation:** EU numbers, US dates, Pvt Ltd vs Private Limited, boxes vs pieces, credit note.
- **D, vendor:** look-alike name, third-party bank, wrong buyer entity.
- **E, duplicates:** resubmission after rejection, yearly number restart, scanned reformatted duplicate.
- **F, PO:** typo, two POs, wrong PO, cancelled PO, invoice before PO, two equal candidates.
- **G, lines:** same total but different product, extra line, repeated lines, free sample.
- **H, tax and charges:** two rates, wrong tax, tax twice, discount, freight, TDS, early-payment note.
- **I/J, tolerance and cumulative:** first partial, cumulative line quantity, exact tolerance edge, high value but
  small %, split-invoice exploit.

### 2.3 The honest weakness of the synthetic sets

All four sets come from **one generator**. The layouts change label wording, column order and date formats, but they
share the same fonts, the same clean ReportLab look, the same vendors and the same kind of goods. They test the
**decision logic** well, because every edge case has a known right answer. They do **not** prove the reader works on
real-world invoices with logos, odd tables, photos, handwriting or foreign formats.

### 2.4 External sets (downloaded, `corpus/real_fetch.py` → `corpus/real/`)

Only **invoice2data is real**. Their own dataset cards (checked in `deep-research-report.md`) state that IEB and
Indian GST are **synthetic, made by other people's generators**. That still tests what our own sets can't (layouts,
photos, handwriting, foreign formats we never wrote), but it is not real-supplier evidence.

| Set | Source | What it contains | Answer key |
|---|---|---|---|
| **IEB** | `drew-ipp/invoice-extraction-benchmark` (Hugging Face, CC-BY-4.0) | 181 documents, 113 PDFs + 68 images. Categories: clean (31), **photos** (45: perspective, blur, low resolution, cropped), **scans** (15: noise), currency (19: NAD, ZAR, EUR decimals, mixed), freight (16), tax (14), credit notes (10), multipage (10), **handwritten** (8), hard (13: e.g. 2 invoices in one PDF, wrong VAT). Vendors from US, UK, DE, FR, NL, South Africa, Namibia | vendor, number, dates, currency, subtotal, tax, total, line amounts, document type |
| **invoice2data** | `invoice-x/invoice2data` test files (GitHub, MIT) | **Real** invoices: Amazon Web Services, Flipkart, OYO, Coolblue, Free (fibre), QualityHosting, Saeco, Netpresse, Azure Interior and more | issuer, number, date, amount, currency |
| **Indian GST** | `Divya52/indian-gst-invoices` (Hugging Face, CC-BY-4.0) | Indian GST tax-invoice images in many styles, including a **regional** subset and a **prompt-injection** subset | exact JSON per image |

**Metric on these sets: field-reading accuracy, not decisions.** These invoices have no POs or vendors in our
master, so the right decision would always be "unknown vendor → review". What can be measured is whether the
invoice number, date, total, currency and vendor are read correctly, by:
- rules only;
- hybrid (rules + Qwen);
- AI-first (Gemini, Groq, Qwen3-14B).

#### Results: Gemini 3.5 Flash-Lite, 316 documents (`eval/REAL_V3_GEMINI.md`)

Each cell shows the share read correctly, with WRONG values in brackets. A WRONG value is the dangerous case. The rest
were MISSING: the reader abstained and the invoice goes to review.

**First contact (rules only, before any fix):** about 0% on number, date and total for IEB and Indian GST. The rules
had only ever seen our own layout. The fixes listed below are all generic (no per-file rules).

**IEB** (181 docs, synthetic, many layouts and photos):

| Reader | Number | Date | Total | Currency | Vendor | All 5 right |
|---|---|---|---|---|---|---|
| Rules, first fixes | 77% (7) | 73% (4) | 57% (**39**) | 48% (5) | 79% (38) | 24% |
| Rules, now | 77% (7) | 73% (4) | 81% (10) | 70% (5) | 84% (29) | 37% |
| **Hybrid (rules + Gemini)** | 79% (7) | 88% (4) | **94% (6)** | 87% (10) | 84% (29) | **54%** |
| AI-first (Gemini) | 70% (**0**) | 88% (**0**) | 93% (5) | 85% (13) | 91% (2) | 54% |

**Indian GST** (124 docs, synthetic):

| Reader | Number | Date | Total | Currency | Vendor | All 5 right |
|---|---|---|---|---|---|---|
| Rules, now | 73% (2) | 78% (0) | 90% (1) | 90% (0) | 56% (54) | 37% |
| Hybrid | 73% (2) | 78% (0) | 94% (1) | 98% (1) | 56% (54) | 37% |
| AI-first (Gemini) | 56% (2) | 77% (0) | 93% (0) | 96% (2) | 57% (29) | 27% |

**invoice2data** (11 real invoices): every reader reads only 18–60% of the fields correctly, and gets almost none wrong.
The set is too small to rank the readers.

**What this shows:**
- On layouts it has never seen, **the LLM is what lifts the total and the date**: on IEB, the total goes from 57% to
  94%. The confident mistakes on the total fell from 39 to 6.
- Hybrid now matches AI-first on IEB, because it also asks the LLM when the rules' totals don't add up. It is also
  cheaper and faster, and keeps working without the API.
- **Vendor is the weakest field.** The rules take the first header line, which is often a slogan or the buyer. The AI
  returns the legal entity ("WS Retail Services") where the answer key has the brand ("Flipkart"). In the pipeline a
  vendor that doesn't match the master is held for review, never approved, so this costs automation, not safety.
- **Currency WRONG values** are mostly documents with mixed currencies, or with a bare "$" where the key expects
  NAD/AUD/CAD.

**Groq (`gpt-oss-120b`):**
- Hybrid ran on all 316 documents, but on older code, so the results are not comparable.
- AI-first was stopped after 67 documents. The free tier's daily token cap made each call take 100–150 s, and 31
  documents failed outright. That measures the quota, not the model. Groq stays as the backup provider.

**Qwen3-14B (local, HPC):** running on the same sets with the same code; results will be added here.

#### Round 2: guards and "two readers, agreement decides" (`eval/REAL_V4_GEMINI.md`, plan in `NEXT_STEPS.md`)

**Changes:**
- currency read by the vendor's country;
- two-currency totals → abstain;
- credit-note numbers;
- the "a date is not an invoice number" guard;
- Dutch, German, French and Spanish labels and months;
- vendor from a legal-entity cell above "Bill to";
- a new `consensus` reader: rules and Gemini (with page images) both read; a field is auto-accepted only when they
  agree.

**The number that matters: errors among fields accepted with no human.** Key fields are number, date, total and
currency: 1,257 in all.

| Reader | Fields auto-accepted | Wrong among them |
|---|---|---|
| Rules only | 729 (58%) | 9 (1.2%) |
| **Consensus (rules + Gemini agree)** | **809 (64%)** | **0 (0.0%)**; 95% upper bound ≈ 0.4% (rule of three) |

**Consensus field accuracy** (correct, with WRONG count in brackets):

| Set | Number | Date | Total | Currency | Vendor | All 5 right |
|---|---|---|---|---|---|---|
| IEB (181) | 83% (0) | 88% (3) | 90% (2) | 96% (0) | 88% (22) | **65%** (hybrid was 54%) |
| GST (124) | 73% (0) | 79% (0) | 94% (1) | 97% (0) | 64% (45) | 48% (was 37%) |
| invoice2data (11, real) | 64% (0) | 73% (0) | 70% (0) | 91% (0) | 73% (3) | 18% |

The few WRONG values above all have confidence under 0.9, so they go to a human. They are not auto-accepted.

**Limits of this result:**
- On the free tier, consensus costs one Gemini call per invoice. The Gemini-only vision run that came after it hit the
  daily quota (299 of 316 calls refused), so it is not scored.
- Gemini answered on 284 of the 316 consensus documents. On the rest, the rules reading alone was used and held for
  review.
- Vendor names in Hindi and Kannada script (GST regional) are still the main gap: the OCR cannot read those scripts.
