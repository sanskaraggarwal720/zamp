# SP3 trained / adaptive extractors (T3.4-T3.8)

Module: `ap/leaves/extract_ml.py` (`EXTRACTORS` dict). Contract: `fn(doc, locale="IN") -> Invoice`; every value is `Evidence(value, quote=source line, page, conf)`, grounded in `doc.pages[*].lines` (ungrounded values dropped); money is `Decimal` via `parse_amount`. Missing deps/weights/words raise `ap.ingest.Unavailable`.

| Function | Tree id | Needs | Enable / train | Limits |
|---|---|---|---|---|
| `extract_donut` | T3.4 | torch, transformers, page image (`Page.image_png` or re-render of `doc.file_name`), GPU advised | Default `naver-clova-ix/donut-base-finetuned-cord-v2` needs `ALLOW_HF_DOWNLOAD=1`; or `python -m train.train_donut` then `DONUT_MODEL=<dir> DONUT_TASK_PROMPT="<s_ap>"` | CORD-v2 is receipts: only total/subtotal/tax/discount map. Numeric drift expected; conf flat 0.7; one page at a time |
| `extract_layoutlmv3` | T3.5 | torch, transformers, `Page.words`, page image | `python -m train.make_dataset` -> `python -m train.train_layoutlmv3` -> `LAYOUTLMV3_MODEL=<dir>` | Needs real data (DocILE/FATURA) to be useful; 150-word chunks, 512 sub-token cap; page size assumed A4 points unless words overflow |
| `extract_geolayoutlm` | T3.5 alt | GeoLayoutLM checkout + `ap_geolayoutlm_hook.py` (`predict(words, boxes_0_1000, image) -> [(bio_label, conf)]`) | `GEOLAYOUTLM_REPO=<dir>` | Not on HF transformers; hook is yours to write |
| `extract_yolo` | T3.6 | `ultralytics` (**AGPL-3.0**), `Page.words`, page image | `python -m train.train_yolo` -> `YOLO_KILE_WEIGHTS=<best.pt>` | Licence; text read from word boxes inside detections (no crop OCR); scanned pages need OCR words |
| `extract_roberta` | T3.7 | torch, transformers, `Page.words` | Train any token-classifier on the same JSONL (words + labels; boxes ignored); `ROBERTA_KIE_MODEL=<dir>`. No dedicated train script yet | Text-only: no layout signal; same BIO labels (`extract_ml.LABELS`) |
| `extract_with_adapter`, `record_correction`, `vendor_keys` | T3.8 | Pure Python, `Page.words` | `record_correction(None, doc, "invoice_number", "INV-1")` on each human fix; store at `VENDOR_ADAPTER_PATH` (default `data/vendor_adapters.json`) | Anchor = label words left of value (<=3, cut at `:`) or words above it; exact label match; single-line values; vendor keyed by GSTIN else first-line name. Not the LC/BBS/RORE neural adapters |

Env summary: `ALLOW_HF_DOWNLOAD`, `DONUT_MODEL`, `DONUT_TASK_PROMPT`, `LAYOUTLMV3_MODEL`, `GEOLAYOUTLM_REPO`, `YOLO_KILE_WEIGHTS`, `ROBERTA_KIE_MODEL`, `VENDOR_ADAPTER_PATH`.

Training data (`train/`): `make_dataset.py` (synthetic corpus; DocILE via `DOCILE_DIR`, access request needed; FATURA loader is a stub), `train_layoutlmv3.py`, `train_donut.py`, `train_yolo.py`, `slurm_train.sh` (placeholders). Synthetic data (~40 PDFs, 3 layouts) only smoke-tests the pipeline; evaluate on held-out vendors/layouts, not the generator's own.
