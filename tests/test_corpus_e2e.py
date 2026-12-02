"""Every manifest case through run_file with DEFAULT config, mirroring eval.harness (shared DB: history accumulates in manifest order)."""
import json
from pathlib import Path

import pytest

from ap import db
from ap.pipeline import DEFAULT, run_file
from corpus.seed import HISTORY, POS, VENDORS

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = json.loads((ROOT / "corpus" / "manifest.json").read_text())
IDS = [(c["file"], i) for c in MANIFEST for i in range(len(c["expect"]))]


@pytest.fixture(scope="module")
def results(corpus):
    con = db.connect(":memory:")
    db.seed(con, VENDORS, POS, HISTORY)
    out = {}
    for case in MANIFEST:
        out[case["file"]] = run_file((corpus / case["file"]).read_bytes(), case["file"], con, DEFAULT)
    out["_con"] = con
    return out


@pytest.mark.parametrize("file,i", IDS)
def test_case(results, file, i):
    case = next(c for c in MANIFEST if c["file"] == file)
    exp, ctxs = case["expect"][i], results[file]
    assert i < len(ctxs), f"{file}: expected document #{i} missing"
    ctx = ctxs[i]
    assert ctx.decision.value == exp["decision"], ctx.explanation
    codes = [f.code for f in ctx.findings if f.status in ("FAIL", "WARN", "PASS")]
    for r in exp.get("reasons", []):
        assert r in codes, f"{file}: reason {r} not in {codes}"


def test_no_false_approvals_and_audit_ok(results):
    bad = [c["file"] for c in MANIFEST for e, x in zip(c["expect"], results[c["file"]])
           if x.decision.value == "APPROVED" and e["decision"] != "APPROVED"]
    assert not bad
    assert db.verify_audit(results["_con"])
