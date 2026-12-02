"""Guards applied to every reader: currency by country, credit-note numbers, date-as-number, dual-currency totals."""
from ap.extract import Evidence, Invoice, _guards, extract_consensus, extract_regex, norm_ccy
from ap.models import Document, Page


def doc(*lines):
    return Document("t.pdf", "x", [Page(1, "NATIVE", lines=list(lines), line_conf=[1.0] * len(lines))])


def test_norm_ccy():
    assert norm_ccy("$") == "USD" and norm_ccy("$", "Windhoek, Namibia") == "NAD"
    assert norm_ccy("Rs.") == "INR" and norm_ccy("N$") == "NAD" and norm_ccy("eur") == "EUR"
    assert norm_ccy("K") is None and norm_ccy("K", "Lusaka, Zambia") == "ZMW"
    assert norm_ccy("Kwacha?") is None


def test_credit_note_uses_its_own_number():
    d = doc("Acme (Pty) Ltd", "Credit Note No: | CRN-42418", "Refer Inv No: | TI044370", "TOTAL CREDIT | R -100,00")
    inv = extract_regex(d)
    assert inv.v("invoice_number") == "CRN-42418" and inv.doc_type == "CREDIT_NOTE"


def test_date_is_not_an_invoice_number():
    inv = Invoice(fields={"invoice_number": Evidence("02/08/2025", "x", 1, 0.9)})
    assert _guards(inv, doc("Invoice")).v("invoice_number") is None


def test_two_currency_totals_are_not_guessed():
    d = doc("Vaalrand (Pty) Ltd", "Invoice #: | 2026/8313", "TOTAL USD | US$ 179.62", "TOTAL AMOUNT PAYABLE | ZAR | R 3 314,20")
    inv = extract_regex(d)
    assert inv.v("total") is None and inv.v("currency") is None
    assert any("2 currencies" in w for w in inv.warnings)


def test_vendor_skips_address_and_prefers_legal_entity():
    d = doc("550 Market Street", "Brightware Software Inc", "BILL TO", "Buyer Corp Ltd")
    assert extract_regex(d).v("vendor_name") == "Brightware Software Inc"


def test_consensus_without_second_reader_never_auto_accepts(monkeypatch):
    monkeypatch.setenv("HYBRID_PROVIDER", "local")
    monkeypatch.setenv("LOCAL_LLM_URL", "http://127.0.0.1:9/v1")  # nothing listens: reader unavailable
    inv = extract_consensus(doc("Acme Ltd", "Invoice No: INV-1", "Total | 100.00"))
    assert inv.v("invoice_number") == "INV-1" and all(e.conf <= 0.8 for e in inv.fields.values())
