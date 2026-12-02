"""Held-out corpus: the same scenarios (and ground truth) as corpus/generate.py, rendered in layouts D and E that the
regex extractor was never written against (new label wording, Rate-before-Qty, extra S.No/HSN columns, other date
formats). Measures generalisation, not memorisation. Run: python -m corpus.generate_heldout"""
import copy
import json
from pathlib import Path

from .generate import CASES, concat, render

OUT = Path(__file__).parent / "heldout"
SWAP = {"A": "D", "B": "E", "C": "D"}


def main():
    (OUT / "pdfs").mkdir(parents=True, exist_ok=True)
    for c in CASES:
        c = copy.deepcopy(c)
        for s in ([c["spec"]] if "spec" in c else c.get("multi", [])):
            s["layout"] = SWAP[s.get("layout", "A")]
        data = c.get("raw") or (concat(*[render(s) for s in c["multi"]]) if "multi" in c else render(c["spec"]))
        (OUT / "pdfs" / c["file"]).write_bytes(data)
    manifest = [{k: c[k] for k in ("file", "scenario", "expect")} | {"edge": c.get("edge")} for c in CASES]
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1))
    print(f"wrote {len(CASES)} held-out files to {OUT / 'pdfs'}")


if __name__ == "__main__":
    main()
