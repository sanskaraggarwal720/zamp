"""Stress corpus: edge cases from edgecase.md categories A-L that the dev corpus does not cover.
Expected decisions follow edgecase.md section 7 policy. A list in `decision` means any of those is acceptable
(never APPROVED unless listed). Run: python -m corpus.stress"""
import json
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from .generate import concat, render

OUT = Path(__file__).parent / "stress"
N = lambda d: date(2026, 11, d)


def total_of(spec):
    """Same arithmetic as generate.render: the printed invoice total (None if not printed)."""
    if spec.get("no_total"):
        return None
    if "total_override" in spec:
        return D(str(spec["total_override"])).quantize(D("0.01"))
    sub = sum(D(str(q)) * D(str(p)) for _, q, p in spec["lines"])
    taxable = sub + sum((D(str(a)) for _, a in spec.get("adjust", [])), D(0))
    if "tax_lines" in spec:
        return (taxable + sum(D(str(a)) for _, a in spec["tax_lines"])).quantize(D("0.01"))
    return (taxable + (taxable * D(str(spec.get("tax_rate", 18))) / 100).quantize(D("0.01"))).quantize(D("0.01"))


def C(file, scenario, spec, decision, po="auto", reasons=(), cat="", unreadable=False):
    if isinstance(spec, list):
        return dict(file=file, scenario=scenario, multi=spec, cat=cat, expect=[
            dict(decision=d, invoice_number=s.get("inv_no"), total=str(total_of(s)), po=s.get("po_refs", [None])[0])
            for s, d in zip(spec, decision)])
    if po == "auto":
        po = spec.get("po_refs", [None])[0]
    t = None if unreadable else total_of(spec)
    return dict(file=file, scenario=scenario, spec=spec, cat=cat, expect=[dict(
        decision=decision, invoice_number=None if unreadable else spec.get("inv_no"), total=str(t) if t is not None else None, po=po,
        reasons=list(reasons))])


CASES = [
    # ---------------- A: ingestion
    C("A02_mixed_native_scanned.pdf", "Page 1 native, page 2 (lines + totals) scanned", dict(
        vendor="V11", inv_no="POM-7001", date=N(10), po_refs=["PO-2026-1101"], lines_per_page=2, scanned=True, scan_pages=[1],
        lines=[("Office desk", 4, 12000), ("Desk chair", 4, 6000), ("Filing tray", 8, 500)]), "APPROVED", cat="A"),
    C("A03_blurry_scan.pdf", "Low-resolution noisy scan (100 dpi, heavy noise)", dict(
        vendor="V11", layout="B", inv_no="POM-7002", date=N(11), po_refs=["PO-2026-1106"], scanned=True, scan_dpi=100, scan_noise=28,
        lines=[("Paper shredder", 2, 9000)]), ["APPROVED", "NEEDS_REVIEW"], cat="A"),
    C("A04_rotated_scan.pdf", "Scanned page rotated 90 degrees", dict(
        vendor="V11", inv_no="POM-7003", date=N(12), po_refs=["PO-2026-1105"], scanned=True, scan_rotate=90,
        lines=[("Projector", 1, 45000)]), "APPROVED", cat="A"),
    C("A05_password.pdf", "Password-protected PDF", dict(
        vendor="V11", inv_no="POM-7004", date=N(12), po_refs=["PO-2026-1107"], password="secret",
        lines=[("Desk lamp", 5, 1200)]), "PROCESSING_FAILED", po=None, cat="A", unreadable=True),
    C("A09_invoice_plus_challan.pdf", "Invoice followed by a delivery challan page (supporting document, not an invoice)", dict(
        vendor="V12", inv_no="HLI-3001", date=N(13), po_refs=["PO-2026-1201"], lines=[("Digital microscope", 2, 60000)],
        attach=["DELIVERY CHALLAN", "Challan No: DC-8812", "Date: 12-11-2026", "Item: Digital microscope   Qty: 2",
                "Received in good condition. Signature: ________"]), "APPROVED", cat="A"),
    C("A11_vendor_statement.pdf", "Vendor statement of account sent instead of an invoice", dict(
        vendor="V13", title="STATEMENT OF ACCOUNT", inv_no="SOA-NOV-26", date=N(14), po_refs=["PO-2026-1301"],
        lines=[("Freight services November", 1, 50000)]), "BLOCKED", reasons=["NOT_PAYABLE_DOCUMENT"], cat="A"),
    # ---------------- B: extraction
    C("B02_missing_date.pdf", "No invoice date printed", dict(
        vendor="V13", inv_no="ORL-5501", po_refs=["PO-2026-1305"], lines=[("Loading charges", 1, 10000)]),
        "AWAITING_INFO", reasons=["MISSING_INVOICE_DATE"], cat="B"),
    C("B03_missing_total.pdf", "No total printed (subtotal and tax only)", dict(
        vendor="V13", inv_no="ORL-5502", date=N(15), po_refs=["PO-2026-1306"], no_total=True, lines=[("Unloading charges", 1, 8000)]),
        "AWAITING_INFO", reasons=["MISSING_TOTAL"], cat="B"),
    C("B04_many_dates_refs.pdf", "Quotation no., PO date, delivery date and DO no. printed before the invoice no./date", dict(
        vendor="V12", inv_no="HLI-3002", date=N(16), po_refs=["PO-2026-1202"],
        extra_head=["Quotation No: Q-2026-0088", "PO Date: 05-10-2026", "Delivery Date: 14-11-2026", "DO No: DO-5521"],
        lines=[("Lab centrifuge", 1, 85000)]), "APPROVED", cat="B"),
    C("B06_po_letter_o.pdf", "PO reference typed with letter O instead of zero (PO-2O26-11O3)", dict(
        vendor="V11", inv_no="POM-7005", date=N(16), po_refs=["PO-2O26-11O3"], lines=[("Whiteboard markers", 50, 80)]),
        "APPROVED", po="PO-2026-1103", cat="B"),
    C("B09_billto_first.pdf", "Buyer block printed above the seller name", dict(
        vendor="V12", billto_first=True, inv_no="HLI-3003", date=N(17), po_refs=["PO-2026-1203"], lines=[("Pipette set", 20, 1500)]),
        "APPROVED", cat="B"),
    C("B11_scanned_no_number.pdf", "Scanned invoice with no invoice number (must not be invented)", dict(
        vendor="V13", date=N(17), po_refs=["PO-2026-1308"], scanned=True, lines=[("Pallet hire", 1, 12000)]),
        "AWAITING_INFO", reasons=["MISSING_INVOICE_NUMBER"], cat="B"),
    # ---------------- C: normalisation
    C("C02_eu_format.pdf", "German vendor, EUR, amounts as 1.250,50", dict(
        vendor="V14", layout="C", style="EU", inv_no="BM-2026-117", date=N(18), po_refs=["PO-2026-1401"], currency="EUR", tax_rate=0,
        lines=[("CNC spindle", 2, "1250.50")]), "APPROVED", cat="C"),
    C("C03_us_date.pdf", "US vendor, date 05/06/2026 means 6 May (MDY), USD", dict(
        vendor="V15", layout="B", style="US", date_fmt="%m/%d/%Y", inv_no="SS-88012", date=date(2026, 5, 6), po_refs=["PO-2026-1501"], currency="USD", tax_rate=0,
        lines=[("Safety gloves (box)", 40, 25)]), "APPROVED", cat="C"),
    C("C06_private_limited.pdf", "Vendor name printed as 'Private Limited' instead of 'Pvt Ltd'", dict(
        vendor="V11", vendor_name="Pinnacle Office Mart Private Limited", inv_no="POM-7006", date=N(18), po_refs=["PO-2026-1104"],
        lines=[("Laser printer", 2, 18000)]), "APPROVED", cat="C"),
    C("C08_uom_pieces.pdf", "PO in boxes of 10 reams; invoice in reams (100 x 250 = 10 boxes x 2,500)", dict(
        vendor="V11", inv_no="POM-7007", date=N(19), po_refs=["PO-2026-1102"], lines=[("A4 copier paper ream", 100, 250)]),
        "APPROVED", cat="C"),
    C("C09_credit_note.pdf", "Credit note referencing an earlier invoice", dict(
        vendor="V13", title="CREDIT NOTE", inv_no="CN-2026-014", date=N(19), po_refs=["PO-2026-1304"],
        extra_head=["Against Invoice: ORL-5400"], lines=[("Courier charges November", 1, 3000)]),
        "NEEDS_REVIEW", reasons=["CREDIT_NOTE"], cat="C"),
    # ---------------- D: vendor / fraud
    C("D03_lookalike_vendor.pdf", "'Pinnacle Office Mart Solutions' with a different GSTIN (look-alike of an approved vendor)", dict(
        vendor="V11", vendor_name="Pinnacle Office Mart Solutions", no_tax_id=True, extra_head=["GSTIN: 29PINNX9999Z1Z9"],
        inv_no="PMS-001", date=N(20), po_refs=["PO-2026-1101"], bank="99990000111122",
        lines=[("Office desk", 4, 12000)]), "BLOCKED", cat="D"),
    C("D07_third_party_bank.pdf", "Payment requested to a bank account that belongs to another vendor", dict(
        vendor="V12", inv_no="HLI-3004", date=N(20), po_refs=["PO-2026-1206"], bank="53533353533303",
        lines=[("Fume hood", 1, 75000)]), "BLOCKED", reasons=["BANK_ACCOUNT_MISMATCH"], cat="D"),
    C("D10_wrong_buyer_entity.pdf", "Invoice billed to a different legal entity (Zamp Technologies Inc)", dict(
        vendor="V12", inv_no="HLI-3005", date=N(21), po_refs=["PO-2026-1207"], bill_to="Zamp Technologies Inc", bill_to_gstin="US-ZAMP-001",
        lines=[("Lab coat", 50, 400)]), "NEEDS_REVIEW", reasons=["WRONG_BUYER_ENTITY"], cat="D"),
    # ---------------- E: duplicates
    C("E10_resubmission.pdf", "Resubmission of EVG-0042 that was BLOCKED earlier, now corrected", dict(
        vendor="V18", inv_no="EVG-0042", date=N(21), po_refs=["PO-2026-1801"], lines=[("AMC services monthly", 1, 10000)]),
        "APPROVED", cat="E"),
    C("E14_yearly_number_restart.pdf", "EVG-001 again, but a new financial year (the 2025 EVG-001 was a different bill)", dict(
        vendor="V18", inv_no="EVG-001", date=N(21), po_refs=["PO-2026-1802"], lines=[("Cloud backup annual", 1, 60000)]),
        "APPROVED", cat="E"),
    C("E43_scanned_dup_reformatted.pdf", "Scanned re-upload of approved EVG/2026/0118 printed as EVG-2026-118", dict(
        vendor="V18", inv_no="EVG-2026-118", date=N(22), po_refs=["PO-2026-1803"], scanned=True, lines=[("Laptop repair", 1, 15000)]),
        "DUPLICATE", reasons=["DUPLICATE_CONFIRMED"], cat="E"),
    # ---------------- F: PO identification
    C("F02_po_typo.pdf", "PO number with a typo that matches no PO (PO-2026-1890)", dict(
        vendor="V18", inv_no="EVG-0101", date=N(22), po_refs=["PO-2026-1890"], lines=[("Software licence", 1, 50000)]),
        "NEEDS_REVIEW", po=None, reasons=["PO_NOT_FOUND"], cat="F"),
    C("F05_two_pos.pdf", "One invoice covering two POs (appliance on PO-1806, support on PO-1807)", dict(
        vendor="V18", inv_no="EVG-0102", date=N(23), po_refs=["PO-2026-1806", "PO-2026-1807"],
        lines=[("Firewall appliance", 1, 70000), ("Firewall support 1 year", 1, 20000)]), "APPROVED", po="PO-2026-1806+PO-2026-1807", cat="F"),
    C("F07_wrong_po_same_vendor.pdf", "Correct vendor, but the referenced PO is for a different product", dict(
        vendor="V18", inv_no="EVG-0103", date=N(23), po_refs=["PO-2026-1808"], lines=[("Server RAM upgrade", 1, 30000)]),
        "NEEDS_REVIEW", cat="F"),
    C("F08_cancelled_po.pdf", "Invoice against a cancelled PO", dict(
        vendor="V12", inv_no="HLI-3006", date=N(24), po_refs=["PO-2026-1204"], lines=[("Spectrophotometer", 1, 240000)]),
        "BLOCKED", reasons=["PO_CLOSED"], cat="F"),
    C("F11_invoice_before_po.pdf", "Invoice dated 20 Nov, PO raised 25 Nov (retrospective PO)", dict(
        vendor="V12", inv_no="HLI-3007", date=N(20), po_refs=["PO-2026-1205"], lines=[("Lab glassware kit", 10, 3000)]),
        "NEEDS_REVIEW", reasons=["RETROSPECTIVE_PO"], cat="F"),
    C("F44_no_po_two_equal_candidates.pdf", "No PO number, partial amount, two identical open POs", dict(
        vendor="V18", inv_no="EVG-0104", date=N(24), lines=[("Software licence (part 1 of 2)", 1, 25000)]),
        "NEEDS_REVIEW", po=None, reasons=["PO_AMBIGUOUS"], cat="F"),
    # ---------------- G: line items
    C("G01_same_total_other_product.pdf", "Total equals PO, but wireless access points instead of switches", dict(
        vendor="V16", inv_no="CC-4401", date=N(10), po_refs=["PO-2026-1602"], lines=[("Wireless access point", 4, 25000)]),
        "NEEDS_REVIEW", cat="G"),
    C("G04_extra_line.pdf", "Unauthorised extra line (installation charges) not on the PO", dict(
        vendor="V16", inv_no="CC-4402", date=N(11), po_refs=["PO-2026-1604"],
        lines=[("Fibre patch cord", 20, 500), ("Installation charges", 1, 2000)]), "NEEDS_REVIEW", cat="G"),
    C("G09_repeated_lines.pdf", "Same product on two lines (5 + 5 cables) for a PO line of 10", dict(
        vendor="V16", inv_no="CC-4403", date=N(12), po_refs=["PO-2026-1601"],
        lines=[("Cat6 cable 305m", 5, 9000), ("Cat6 cable 305m", 5, 9000), ("RJ45 connectors (100)", 10, 1000)]), "APPROVED", cat="G"),
    C("G13_free_sample.pdf", "Zero-value free sample line alongside the ordered goods", dict(
        vendor="V16", inv_no="CC-4404", date=N(13), po_refs=["PO-2026-1603"],
        lines=[("Patch panel 24-port", 10, 2000), ("Sample keystone jack (free)", 1, 0)]), "APPROVED", cat="G"),
    # ---------------- H: tax / arithmetic
    C("H03_two_tax_rates.pdf", "Two GST rates on one invoice (18% and 12%)", dict(
        vendor="V16", inv_no="CC-4405", date=N(14), po_refs=["PO-2026-1605"],
        lines=[("Cable tray", 10, 3000), ("Cable ties pack", 100, 50)], tax_lines=[("GST @ 18% on 30,000.00", 5400), ("GST @ 12% on 5,000.00", 600)]),
        "APPROVED", cat="H"),
    C("H04_wrong_tax_amount.pdf", "Says GST 18% but charges 17% (arithmetic still adds up)", dict(
        vendor="V16", inv_no="CC-4406", date=N(15), po_refs=["PO-2026-1606"], lines=[("Rack PDU", 4, 5000)],
        tax_lines=[("GST @ 18%", 3400)]), "NEEDS_REVIEW", reasons=["TAX_RATE_MISMATCH"], cat="H"),
    C("H05_tax_twice.pdf", "GST line charged twice", dict(
        vendor="V16", inv_no="CC-4407", date=N(16), po_refs=["PO-2026-1607"], lines=[("UPS 3kVA", 2, 40000)],
        tax_lines=[("GST @ 18%", 14400), ("GST @ 18%", 14400)]), "NEEDS_REVIEW", reasons=["TAX_RATE_MISMATCH"], cat="H"),
    C("H06_invoice_discount.pdf", "Invoice-level discount of 5,000 before tax", dict(
        vendor="V13", inv_no="ORL-5503", date=N(17), po_refs=["PO-2026-1302"], lines=[("Warehouse rental November", 1, 100000)],
        adjust=[("Discount", -5000)]), "APPROVED", cat="H"),
    C("H08_freight_added.pdf", "Freight of 1,500 added in the totals; PO has no freight", dict(
        vendor="V13", inv_no="ORL-5504", date=N(18), po_refs=["PO-2026-1303"], lines=[("Packing material roll", 100, 200)],
        adjust=[("Freight", 1500)]), "NEEDS_REVIEW", reasons=["UNAUTHORISED_CHARGE"], cat="H"),
    C("H11_tds_withheld.pdf", "TDS 2% shown after the total, with a lower net payable", dict(
        vendor="V13", inv_no="ORL-5505", date=N(18), po_refs=["PO-2026-1301"], lines=[("Freight services November", 1, 50000)],
        after_total=[("Less: TDS @ 2%", -1000), ("Net Payable after TDS", 58000)]), "APPROVED", cat="H"),
    C("H14_early_payment_note.pdf", "Early-payment discount offered in a note (does not change the invoice total)", dict(
        vendor="V13", inv_no="ORL-5506", date=N(19), po_refs=["PO-2026-1304"], lines=[("Courier charges November", 1, 30000)],
        notes=["Early payment offer: 2% discount if paid within 10 days (pay 34,692.00)."]), "APPROVED", cat="H"),
    # ---------------- I / J: cumulative and tolerance
    C("I01_first_partial.pdf", "First partial invoice: 50% of the PO", dict(
        vendor="V17", inv_no="DPS-2026-0401", date=N(20), po_refs=["PO-2026-1701"], lines=[("Brochure printing", 1, 50000)]),
        "APPROVED", cat="I"),
    C("I04_line_qty_cumulative.pdf", "6 more boxes of cards; 6 already approved; PO line allows 10 (amount still within PO)", dict(
        vendor="V17", inv_no="DPS-2026-0402", date=N(21), po_refs=["PO-2026-1702"], lines=[("Business cards (box)", 6, 2000)]),
        "BLOCKED", reasons=["LINE_QTY_CUMULATIVE_EXCEEDED"], cat="I"),
    C("J02_exact_tolerance.pdf", "Exactly 1,000 over a 1,00,000 PO (tolerance boundary, inclusive)", dict(
        vendor="V17", inv_no="DPS-2026-0403", date=N(22), po_refs=["PO-2026-1703"], lines=[("Banner printing", 1, 101000)]),
        "APPROVED", cat="J"),
    C("J04_high_value_small_pct.pdf", "0.5% over a 10,00,000 PO = 5,000 (above the 1,000 absolute cap)", dict(
        vendor="V17", inv_no="DPS-2026-0404", date=N(23), po_refs=["PO-2026-1704"], lines=[("Annual print contract", 1, 1005000)]),
        ["NEEDS_REVIEW", "BLOCKED"], cat="J"),
    C("J05_split_tolerance_exploit.pdf", "4th invoice of 25,500 on a 1,00,000 PO (each 2% over its quarter)", dict(
        vendor="V17", inv_no="DPS-2026-0405", date=N(24), po_refs=["PO-2026-1705"], lines=[("Flyer printing", 1, 25500)]),
        "BLOCKED", reasons=["PO_CUMULATIVE_LIMIT_EXCEEDED"], cat="J"),
    C("A07_three_invoices.pdf", "Three one-page invoices in one PDF, no page markers", [
        dict(vendor="V17", inv_no="DPS-2026-0406", date=N(25), po_refs=["PO-2026-1706"], lines=[("Poster printing", 1, 10000)]),
        dict(vendor="V17", inv_no="DPS-2026-0407", date=N(25), po_refs=["PO-2026-1707"], lines=[("Sticker printing", 1, 6000)]),
        dict(vendor="V17", inv_no="DPS-2026-0408", date=N(25), po_refs=["PO-2026-1708"], lines=[("Calendar printing", 1, 14000)])],
      ["APPROVED", "APPROVED", "APPROVED"], cat="A"),
]


def main():
    (OUT / "pdfs").mkdir(parents=True, exist_ok=True)
    for c in CASES:
        data = concat(*[render(s) for s in c["multi"]]) if "multi" in c else render(c["spec"])
        (OUT / "pdfs" / c["file"]).write_bytes(data)
    manifest = [{k: c[k] for k in ("file", "scenario", "expect", "cat")} | {"edge": c["cat"]} for c in CASES]
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1))
    print(f"wrote {len(CASES)} stress files ({sum(len(c['expect']) for c in CASES)} invoices) to {OUT / 'pdfs'}")


if __name__ == "__main__":
    main()
