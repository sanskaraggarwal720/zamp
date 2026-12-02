from datetime import date
from decimal import Decimal as D

import pytest

from ap.money import (loose_invoice_no, norm_invoice_no, norm_name, norm_po, parse_amount, parse_date)


@pytest.mark.parametrize("s,want", [
    ("1,00,000.00", D("100000.00")),       # Indian grouping
    ("1,00,00,000.00", D("10000000.00")),
    ("100,000.00", D("100000.00")),        # western grouping
    ("Rs. 1,234.50", D("1234.50")),
    ("1.250,50", D("1250.50")),            # EU format
    ("12.345,67", D("12345.67")),
    ("(500.00)", D("-500.00")),            # parentheses negative
    ("-500", D("-500.00")),
    ("750", D("750.00")),
])
def test_parse_amount(s, want):
    assert parse_amount(s) == want


def test_parse_amount_eu_locale():
    assert parse_amount("1.250", locale="EU") == D("1250.00")


@pytest.mark.parametrize("s", [None, "", "abc"])
def test_parse_amount_unparseable(s):
    assert parse_amount(s) is None


def test_dates():
    assert parse_date("05/06/2026") == (date(2026, 6, 5), True)           # ambiguous d/m vs m/d
    assert parse_date("05/06/2026", "US") == (date(2026, 5, 6), True)
    assert parse_date("13/06/2026") == (date(2026, 6, 13), False)
    assert parse_date("05/05/2026") == (date(2026, 5, 5), False)          # both readings equal
    assert parse_date("2026-06-05") == (date(2026, 6, 5), False)
    assert parse_date("Jun 05, 2026") == (date(2026, 6, 5), False)
    assert parse_date("not a date") == (None, False)
    assert parse_date(None) == (None, False)


def test_invoice_numbers():
    assert norm_invoice_no("INV2026001") == norm_invoice_no("INV-2026-001") == norm_invoice_no("inv 2026 001") == "INV2026001"
    assert loose_invoice_no("INV/2026/0042") == loose_invoice_no("INV-2026-042") == "INV202642"
    assert norm_invoice_no(None) is None


def test_po_normalisation_incl_ocr_o_for_zero():
    assert norm_po("PO-2026-101") == norm_po("P.O.# 2026-101") == norm_po("2026-101") == "2026101"
    assert norm_po("PO-2O26-1O1") == "2026101"     # letter O inside digits read as zero
    assert norm_po("") is None


def test_norm_name():
    assert norm_name("ABC Technologies Pvt. Ltd.") == norm_name("ABC Technologies") == "abc technologies"
    assert norm_name("Smith & Sons LLC") == "smith and sons"
