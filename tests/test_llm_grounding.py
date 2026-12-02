import json

from ap.extract import _from_llm_json
from ap.models import Document, Page

DOC = Document("x", "h", [Page(1, "NATIVE", lines=["Tax Invoice", "PO Number: PO-2026-0101", "Invoice No: INV-77",
                                                   "Invoice Date: 12/11/2026", "Subtotal 1,00,000.00", "Grand Total 1,18,000.00"])])


def ext(fields):
    return _from_llm_json(json.dumps({"fields": fields}), DOC, "t")


def test_invented_fields_citing_other_lines_are_dropped():
    i = ext({"invoice_number": {"value": "PO-2026-0101", "quote": "PO Number: PO-2026-0101"},
             "total": {"value": "100000", "quote": "Subtotal 1,00,000.00"}})
    assert not i.fields
    assert not ext({"invoice_number": {"value": "INV-99", "quote": "Invoice No: INV-77"}}).fields


def test_grounded_fields_are_kept():
    i = ext({"invoice_number": {"value": "INV-77", "quote": "Invoice No: INV-77"},
             "total": {"value": "118000", "quote": "Grand Total 1,18,000.00"},
             "invoice_date": {"value": "12/11/2026", "quote": "Invoice Date: 12/11/2026"}})
    assert set(i.fields) == {"invoice_number", "total", "invoice_date"}
