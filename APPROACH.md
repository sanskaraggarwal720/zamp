# How the invoice system works (approach explainer)

This is the short version. The full history, every experiment and every number are in `PROJECT_REPORT.md`.

## 1. The one idea: "AI reads, rules decide"

An invoice PDF comes in. A decision comes out:

| Decision | Meaning |
|---|---|
| `APPROVED` | Safe to pay |
| `NEEDS_REVIEW` | A person must check something |
| `AWAITING_INFO` | Ask the vendor for something missing |
| `BLOCKED` | Do not pay (for example over-billing or a changed bank account) |
| `DUPLICATE` | Already processed |
| `PROCESSING_FAILED` | The file could not be read |

The work is split into two jobs that are kept strictly apart:

1. **Reading** (extraction) finds the values printed on the invoice: number, date, vendor, PO, line items and totals.
   This can be done by regex rules or by an AI model. Whichever does it **must quote the exact line** each value came
   from. A value with no quote is thrown away.
2. **Deciding** is always done by plain, deterministic code: vendor master, duplicates, PO matching, tax arithmetic,
   tolerances and the policy table from `edgecase.md`. No AI ever decides whether to pay.

Why: an AI can misread or invent, but it can't approve a payment. The worst a bad AI read can do is make the
rules see a mismatch, which holds the invoice. The goal is **zero wrong approvals**, then as few needless holds as
possible.

## 2. What happens to one invoice (the 8 stages you see live in the app)

| # | Stage | What it does |
|---|---|---|
| 1 | **Ingest** | Checks the file (corrupt or password-protected → `PROCESSING_FAILED`), reads the text, runs OCR on scans (and turns rotated pages upright), removes hidden text (anti prompt-injection), and splits a PDF that holds several invoices |
| 2 | **Extract** | Reads the fields and the line-item table, each with its source quote (the three approaches below differ only here) |
| 3 | **Confidence** | A critical field read with low confidence → review |
| 4 | **Vendor** | Matches the vendor master (tax ID → name → fuzzy). The bank account must match the master, otherwise → `BLOCKED` |
| 5 | **Validate** | Document type (quote, pro-forma or credit note are not invoices), missing fields (never invented), right buyer entity, line maths, tax search (exclusive or inclusive, rate check), discounts, freight, previous balances |
| 6 | **Duplicates** | Exact duplicate, revised invoice, suspected duplicate, legitimate recurring bill, or a new financial-year number series |
| 7 | **PO match** | Finds the PO (explicit, typo-tolerant, several POs, or implied from evidence), matches lines with an optimiser (bundles, repeated lines, units of measure), and checks how much of the PO is already used, by amount and by line quantity |
| 8 | **Decide** | Policy table → decision, the person who should act, a drafted fix, and a plain-English explanation. Then an **atomic commit**: duplicates and PO capacity are re-checked under a DB lock, so two uploads can't spend the same PO twice. Every step is written to a hash-chained audit log |

## 3. The three ways to do stage 2 (reading)

Stages 1 and 3–8 are identical in all three. Only the reader changes.

### A. Rules only (no AI)
- A layout-generic regex reader. It finds the item table by its column headers (not fixed positions), reads totals
  labels by meaning ("Grand Total", "Amount payable", "Total (incl. GST)" → total), and quotes every value.
- **Pros:** instant (about 0.1 s per invoice), free, fully private, deterministic.
- **Cons:** a truly new layout that no rule anticipated could be misread. The validation stages then hold it, never
  approve it.

### B. AI-first (AI reads every invoice)
- The whole invoice text goes to an LLM. It returns JSON with a quote for every field, and our code re-checks the
  quotes.
- **Pros:** handles any layout.
- **Cons:** 30–100× slower, uses API quota or a GPU on every invoice, and small models invent values. It was not more
  accurate than the hybrid with any model we tested, so it is **not the chosen approach**.

### C. Hybrid, "AI as backup": **the best approach, and the one we use**
- Rules read first. The AI is called **only when the rules are unsure**: a critical field (number, date, total) is
  missing, no line items were found, or the line items don't add up to the subtotal.
- The AI only fills the gaps. Its values must pass the grounding checks (section 4).
- If the AI is unavailable (no key, quota used up, server down), the invoice is processed with the rules-only result.
  Nothing breaks, and nothing is approved on a guess.
- **Pros:** about as fast and cheap as rules (most invoices never call the AI), with AI help on scans and odd layouts.
- **Measured (Qwen3-14B as the AI):** 100% on all 4 test sets (126 invoices), 0 wrong approvals, 0 needless holds.

## 4. How we stop the AI from making things up

An AI value is kept only if **all** of these hold:

1. The quoted line really exists on the page.
2. The value is inside the quoted line. For dates, our code re-reads the date from the quote, because models misread
   years.
3. The quoted line carries the right label:
   - the invoice number must come from an "Invoice No / Bill No / Document No" line, not a PO line;
   - the total must come from a total-type line, not "Subtotal".

   Added after the small-model tests: Qwen 1.7B–8B "found" an invoice number on invoices that had none by quoting
   the PO line. That caused wrong approvals.
4. If the model's output is unusable twice, nothing is extracted, so the invoice is held, never approved.

## 5. The four pipelines we are delivering

| | Reader | Needs | Status |
|---|---|---|---|
| 1 | **Rules** (A) | Nothing | 100% on all 4 sets, 0 wrong approvals |
| 2 | **Dual-parser rules**: PyMuPDF; if the maths fails, Docling re-reads the PDF | Nothing | 100% on all 4 sets, 0 wrong approvals |
| 3 | **Hybrid with Groq** (`openai/gpt-oss-120b`) | Free Groq key (Space secret) | 100% on all 4 sets, 0 wrong approvals |
| 4 | **Hybrid with Gemini** (`gemini-3.5-flash-lite`) | Free Gemini key (Space secret) | 100% on all 4 sets, 0 wrong approvals |

AI-first is scored too, for comparison only.

**Hosting:** each pipeline is the same code with a different setting (`AP_EXTRACTOR=regex` or `hybrid`, plus
`HYBRID_PROVIDER=groq` or `gemini`). All four run on Hugging Face's free CPU tier. The API pipelines need no GPU,
because the model runs at Groq or Google.

**Privacy note:** pipelines 1–2 never send invoice data anywhere. Pipelines 3–4 send the text of *unsure* invoices
only (hybrid) to Groq or Google.

### Privacy: the same system with no data leaving the company

If invoices may not be sent to an outside API, the AI reader can run locally. The code does not change, only the
setting:
- Start the bundled OpenAI-compatible server (`llm_server.py`) with an open model on the company's own GPU.
- Set `HYBRID_PROVIDER=local` and `LOCAL_LLM_URL=http://<host>:<port>/v1`.

Every safety check (quotes, labels, agreement vote, guards) stays the same, because it runs in our code, not in the
model.

| Option | Where invoice data goes | What it needs | Measured |
|---|---|---|---|
| Rules only | Nowhere | Any CPU | 100% on our 4 sets; external sets: see `DATASETS_AND_APPROACHES.md` §2.4 |
| Local Qwen3-14B (text) | Nowhere (company GPU) | ~30 GB GPU memory, ~25 s per invoice when called | 100% / 0 wrong approvals on our 4 sets (hybrid); external sets: running |
| Local vision model (e.g. Qwen3-VL-8B) | Nowhere | ~20 GB GPU memory | Not yet tested: the planned stand-in for Gemini's page-image reading |
| Gemini / Groq API | The provider | A key | Results in §2.4 |

**Things to say if asked:**
- **Training on our data:** free API tiers may allow the provider to use the data to improve its products. A
  production deployment would use a paid tier, an enterprise agreement or the local option.
- **What leaves the building:** in hybrid mode, only invoices the rules were unsure about are sent. In consensus mode,
  every invoice is sent.
- **Rules first:** the reader is a replaceable component. The decision logic, audit trail and money checks never
  depend on a third party.

## 6. How we know it works

- **Four synthetic test sets with known right answers**, 126 invoices in all:
  - development (26);
  - held-out layouts never tuned on (26);
  - blind layouts first seen at test time (26);
  - a stress set of 48 covering every `edgecase.md` category (A–L).
- **Metrics:** decision accuracy, **wrong approvals** (must be 0), needless holds, and time. Each run uses a fresh
  database.
- **Tests:** 54 automated tests (money and date parsing, audit chain, concurrency, overrides, end-to-end, AI
  grounding).

## 7. Where things are

| What | Where |
|---|---|
| Pipeline code | `ap/` (one file per stage; `ap/pipeline.py` wires them) |
| Readers | `ap/extract.py` (`extract_regex`, `make_llm_extractor`, `extract_hybrid`) |
| Web app (live stages and dashboard) | `app/` |
| Test data generators | `corpus/` |
| Scoring | `eval/run_pipelines.py`; results in `eval/PIPELINES*.md` |
| Full report | `PROJECT_REPORT.md` |
