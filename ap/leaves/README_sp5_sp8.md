# SP5 / SP7 / SP8 / T9 leaves (not yet wired into `ap/pipeline.py`)

| Function | File | Tree id | Needs | Enabling | Limits |
|---|---|---|---|---|---|
| `resolve_vendor_dense(ctx, con)` | `ap/leaves/vendor_ml.py` | T5.4 | sentence-transformers, models `VENDOR_EMBED_MODEL` / `VENDOR_CROSS_ENCODER` | `ALLOW_HF_DOWNLOAD=1`; call instead of `vendor_dup.resolve_vendor` | Cosine thresholds (`VENDOR_DENSE_MIN_COS` 0.35, `VENDOR_CONFLICT_COS` 0.55) are uncalibrated; tax ID exact still wins; no address in master so none used |
| `check_identity_graph(ctx, con)` | `ap/leaves/vendor_ml.py` | T5.6 | networkx | call instead of `vendor_dup.check_bank` | History edges come from stored `trace` JSON (seed history has none); invoice email domain is not extracted, so email nodes are master-only |
| `lines_three_way(ctx, con, policy, sim)` + `ensure_schema`, `seed_grs`, `GRS` | `ap/leaves/three_way.py` | T7.7 | GR rows (`seed_grs(con, GRS)`) | `po_match.LINES.update(three_way.LINES)`, cfg `lines: "three_way"` | Raises `Unavailable` when no GRs loaded; qty not cumulative across earlier invoices; re-matches lines by similarity >= 0.6; SVC- exempt |
| `decide_blackbox(ctx, pol)`, `train_blackbox`, `rows_from_db` | `ap/leaves/policy_ml.py` | T8.2 | scikit-learn, joblib, model file in `BLACKBOX_POLICY_MODEL` | call in `policy.decide` before severity resolution when policy == "blackbox" | Negative control: no reasons, no control guarantees. Veto guard keeps BLOCKED/DUPLICATE/FAILED; it may relax soft holds. Model file is loaded with joblib (trusted files only) |
| `route(ctx)` | `ap/leaves/policy_ml.py` | T8.4 | none | use instead of `policy.route_to` string | Picks the most severe failing finding; static table, unknown codes fall back to the finding's `route_to` |
| `poll_once`, `main` | `adapters/imap_watcher.py` | T9.3 | httpx, IMAP account | env `IMAP_HOST`, `IMAP_USER`, `IMAP_PASSWORD` (+ optional port, mailbox, `POLL_SEC`, `API_BASE_URL`) | PDFs only; at-least-once delivery (a crash between POST and the idempotency insert re-sends that one attachment) |

Tests: `pytest tests/` (money, T9.1 concurrency, T8.7 audit, T8.6 override, corpus end-to-end).
