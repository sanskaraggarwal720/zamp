# LLM / ML leaves (SP4, SP6, SP7)

Files: `confidence_ml.py` (exports `CONFIDENCE`, `GATES`), `llm_checks.py` (exports `MATH`, `AGENTS`).
Provider for every LLM call: env `CONF_LLM_PROVIDER` (`anthropic` default | `gemini` | `local`).
Nothing is wired into `pipeline.py`/`DEFAULT`; merge the dicts into `confidence.CONFIDENCE`, `validate.MATH`, `po_match.LINES`
(agents have the lines-leaf signature) and add a gate lookup (see Limits) to enable one.

| Function | Tree id | Needs | Enable | Limits |
|---|---|---|---|---|
| `conf_logprobs` | T4.1 | provider with logprobs (`local`; `gemini` model-dependent). Anthropic has none | `CONF_LLM_PROVIDER=local`, `LOCAL_LLM_URL`, `LOCAL_LLM_MODEL` | Unavailable if no logprobs returned; value not reproduced by the LLM gets 0.3; token spans located by text search |
| `conf_self_consistency` | T4.3 | any provider + key | `K` (default 5), temp 0.7 | k calls per invoice (cost, latency); samples without verbatim quote count as disagreement |
| `conf_extractconf` | T4.4 | any provider; optional `EXTRACTCONF_MODEL` (LightGBM file) | `train_extractconf(rows, labels, path)` then set env | 1 Hunter call per critical field + 1 Mapper call; non-critical fields keep `ev.conf`; without model: hand-set logistic, WARN `EXTRACTCONF_FALLBACK`, uncalibrated; `matches_extracted` feature added to the paper's set |
| `features_for`, `train_extractconf` | T4.4 | lightgbm | labels = pipeline value correct (1/0) | needs labelled data (corpus/DocILE); none shipped |
| `calibrate_conformal`, `save_threshold`, `load_threshold`, `gate_conformal` | T4.6 | calibration scores + correctness, `CONFORMAL_THRESHOLDS` json `{field: t, "default": t}` | calibrate per field on held-out data, save, set env | guarantee needs exchangeable data; returns 1.01 (reject all) if alpha unattainable; selection of smallest qualifying t is on the same calibration set |
| `conf_cross_arch` | T4.7 | local LLM server + `CROSS_MAPPER_PROVIDER` (non-local, e.g. `gemini`) + its key | env above | Hunter is a text LLM (no image/layout input in this code); same fallback as T4.4 |
| `gate_dollar_conformal` | T4.8 | `policy["review_cost_inr"]` | add key to POLICY | accepts iff `(1-p)*at_risk < review_cost`; at_risk = `EXPOSURE[field] * net` (total/subtotal 1.0, tax 0.18, vendor 0.10, invoice_no 0.05, dates 0.01 are assumptions); net 0 means accept |
| `math_llm_check` | T6.6 | any provider | | NEGATIVE CONTROL: also runs `math_regime_search`, which stays authoritative; LLM disagreement is WARN `LLM_MATH_CHECK`, never FAIL |
| `math_factor_graph` | T6.5 | numpy | | Gaussian MAP, closed form; sets `net_amount` from the reconciled subtotal even on mismatch; FAIL `ARITHMETIC_MISMATCH` names the suspect field; no `ocr_beam`-style digit search; discount/freight taken exact |
| `lines_llm_agent` | T7.6 | provider + db | | runs only when `ctx.po is None` and `PO_AMBIGUOUS`/`NO_PO_FOUND` exists; INFO `AGENT_SUGGESTION` only, never sets `ctx.po`; unknown po_ids dropped |

Gates have signature `(ctx, base)` (`gate_dollar_conformal` also takes optional `policy`), but `pipeline.py` calls
`confidence.gate(ctx, cfg["conf_gate"], ...)` directly: dispatching through `GATES` needs a one-line change there.
All leaves raise `ap.ingest.Unavailable` with the missing key/model/file. None of this has been run or tested.
