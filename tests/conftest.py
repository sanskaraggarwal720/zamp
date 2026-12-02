import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ap import db  # noqa: E402
from ap.money import loose_invoice_no, norm_invoice_no  # noqa: E402
from corpus.seed import HISTORY, POLICY, POS, VENDORS  # noqa: E402


@pytest.fixture
def con():
    c = db.connect(":memory:")
    db.seed(c, VENDORS, POS, HISTORY)
    return c


@pytest.fixture(scope="session")
def corpus():
    pdfs = ROOT / "corpus" / "pdfs"
    if not pdfs.exists() or not any(pdfs.glob("*.pdf")):
        from corpus import generate
        generate.main()
    return pdfs


@pytest.fixture
def pol():
    return POLICY


@pytest.fixture
def mkrow():
    """Factory for a ledger row ready for db.commit."""
    def make(no, vendor="V02", po="PO-2026-202", net="300000", decision="APPROVED", sha=None):
        return dict(file_sha256=sha or f"sha-{no}", file_name=f"{no}.pdf", vendor_id=vendor, invoice_number=no,
                    norm_no=norm_invoice_no(no), loose_no=loose_invoice_no(no), invoice_date="2026-11-20", billing_period=None,
                    po_id=po, net=net, total=net, currency="INR", decision=decision, reason_codes=json.dumps([]),
                    explanation="", lines_sig="", route_to=None, trace=None)
    return make
