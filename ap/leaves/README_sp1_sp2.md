# SP1 / SP2 leaves (ap/leaves)

All leaves raise `ap.ingest.Unavailable` with the exact missing requirement; none fake output. Heavy libraries are imported inside the functions. Register via `SEGMENTERS` (segment_ml) and `PARSERS` / `OCRS` (parse_ml).

| Function | Tree | Needs | How to enable | Known limits |
|---|---|---|---|---|
| `segment_gbdt` (+ `train_gbdt`, `synth_bundles`) | T1.2 | CPU, `lightgbm`, labelled bundles | `synth_bundles(docs)` -> `train_gbdt(ex, path)`; `SEGMENT_GBDT_MODEL=path`, optional `SEGMENT_GBDT_THRESHOLD` | Synthetic bundles only teach header/number/page-marker cues; needs real labelled streams to be trusted |
| `segment_pairwise_layoutlm` | T1.3 | CUDA, torch, transformers, fine-tuned 2-label LayoutLMv3, `Page.words` + `Page.image_png` | `SEGMENT_LAYOUTLM_MODEL`, `SEGMENT_LAYOUTLM_PROCESSOR`, `ALLOW_HF_DOWNLOAD=1` for non-local ids | No checkpoint shipped; current parsers do not fill `image_png`; no training script |
| `segment_llm_fullstream` | T1.4 | API key | `SEGMENT_LLM_PROVIDER` (anthropic/gemini/local), `SEGMENT_PAGE_CHARS` | Cost grows with stream length; pages truncated to 2500 chars; bad JSON -> Unavailable |
| `segment_ricot` | T1.5 | LLM (API or local) | same as T1.4 | Prompt-only reimplementation; one LLM call per page; state summary is rule-built, not LLM-written |
| `segment_ricot_arith` | T1.6 | none required; LLM optional | same as T1.4 | Without LLM: rules + arithmetic only, Documents flagged `SEGMENT_NO_LLM`. Amount parsing needs 2-decimal numbers; item rows need >= 2 amounts |
| `parse_table_transformer` | T2.3 | torch, transformers, timm (CPU ok, CUDA faster) | `TATR_DET_MODEL`, `TATR_STRUCT_MODEL`, `ALLOW_HF_DOWNLOAD=1` | Poor on borderless tables; spanning cells not merged |
| `parse_smoldocling` | T2.4 | docling with VLM pipeline, weights; GPU advised | `ALLOW_HF_DOWNLOAD=1` | Can drop digits/minus signs; docling API drift |
| `parse_paddleocr_vl` | T2.4 | `paddleocr>=3.2`, paddlepaddle (CUDA build) | `ALLOW_HF_DOWNLOAD=1`, `PADDLEOCR_VL_ALLOW_CPU=1` to permit CPU | Unverified against current API; page-level only (no words) |
| `parse_mineru` | T2.4 | `mineru` CLI + pre-downloaded weights | `MINERU_BACKEND` (default pipeline), `MINERU_TIMEOUT` | Older MinerU/checkpoints AGPL-3.0: use an Apache-2.0 build; no words/confidence |
| `parse_frontier_vlm` | T2.5 | API key, `openai` | `PARSE_VLM_PROVIDER`, `PARSE_VLM_MODEL` | Hallucinated numbers; flat line_conf 0.9; per-page cost |
| `parse_dual_diff` | T2.6 | docling (+ ocr for scans) | call directly; stats in `LAST_DIFF_STATS` | 2x latency; line-level diff; stats dict is module-global |
| `parse_selective_diff` | T2.7 | as T2.6, only when triggered | `LAST_SELECTIVE["diffed"]` shows escalation | Tax-inclusive amount columns trigger false escalations; docs without item rows / Sub Total are never checked |
| `ocr_doctr` | T2.8 | python-doctr + torch | `DOCTR_CACHE_DIR`, `ALLOW_HF_DOWNLOAD=1` | Weights fetched on first use; CPU slow |

Not run or tested: everything here was only syntax-checked.
