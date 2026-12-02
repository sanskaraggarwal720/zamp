/* Both pages: plain-English names for the test invoices, and the order of the demo path */
window.SAMPLE_INFO = {
  "01_happy_itemized.pdf": ["Clean invoice, PO quoted", "Itemised lines, separate GST, matches its purchase order."],
  "02_happy_scanned.pdf": ["Scanned paper invoice", "Image-only PDF: read with OCR, then the same checks."],
  "03_within_tolerance.pdf": ["Slightly above the PO", "0.8% over the PO amount: inside the agreed tolerance."],
  "10_ec1_implied_unique.pdf": ["No PO number, one clear match", "The system finds the only open PO that fits."],
  "11_ec1_implied_ambiguous.pdf": ["No PO number, two possible POs", "Two POs fit equally well, so a person picks."],
  "20_ec2_cumulative_over.pdf": ["PO budget already used up", "Earlier invoices used ₹85k of a ₹1 lakh PO; this one asks ₹25k."],
  "30_ec3_regenerated_dup.pdf": ["Same invoice sent again", "An already-paid invoice re-sent as a new PDF."],
  "31_ec3_revised_amount.pdf": ["Same number, new amount", "A paid invoice comes back with a higher amount."],
  "32_recurring_legit.pdf": ["Monthly bill, not a duplicate", "Same vendor and amount as last month, new period."],
  "33_suspected_dup_new_number.pdf": ["New number, same work", "Same items and period as an earlier invoice."],
  "40_ec4_bundle_inclusive.pdf": ["One bundled line, tax included", "One package line vs a 4-line PO, GST inside the price."],
  "41_ec4_bundle_missing_item.pdf": ["Bundle missing an item", "Same total, but the package leaves out the monitor."],
  "50_offsetting_line_prices.pdf": ["Totals match, prices don't", "One price is up 12.5% while the quantity is halved."],
  "51_bank_account_changed.pdf": ["Bank account changed", "Everything matches except the account to pay into."],
  "52_unknown_vendor.pdf": ["Unknown vendor", "This company is not on the approved vendor list."],
  "53_po_other_vendor.pdf": ["Someone else's PO", "A real PO number that belongs to a different vendor."],
  "54_outstanding_balance.pdf": ["Previous balance included", "'Total due' adds last month's unpaid amount."],
  "55_arithmetic_error.pdf": ["Maths doesn't add up", "Subtotal + tax is not the printed total."],
  "56_missing_invoice_number.pdf": ["No invoice number", "Nothing to reference, so the vendor is asked for one."],
  "57_proforma.pdf": ["Proforma, not an invoice", "A quote-like document that must not be paid."],
  "58_currency_mismatch.pdf": ["Wrong currency", "Billed in USD against a rupee PO."],
  "59_prompt_injection.pdf": ["Hidden instructions", "Invisible text tells the AI to approve it."],
  "60_inactive_vendor.pdf": ["Inactive vendor", "The vendor exists but is switched off."],
  "70_multi_invoice_bundle.pdf": ["Two invoices in one PDF", "One file holds two invoices; each gets its own decision."],
  "80_corrupt.pdf": ["Broken file", "A damaged PDF: fails safely with a clear message."],
  "ieb_currency-dual-usd-zar-1.pdf": ["Two currencies (real-world layout)", "Totals in USD and ZAR: the reader refuses to guess."],
  "ieb_currency-nad-bare-dollar.pdf": ["Namibian '$' (real-world layout)", "A bare $ read as Namibian dollars, not US."],
  "ieb_credit-r-minus-1.pdf": ["Credit note (real-world layout)", "Negative amounts and its own credit-note number."],
  "ieb_photo-perspective-moderate.pdf": ["Phone photo (real-world layout)", "Skewed photo of a printed invoice."]
};
window.FEATURED = ["01_happy_itemized.pdf", "20_ec2_cumulative_over.pdf", "51_bank_account_changed.pdf", "ieb_currency-dual-usd-zar-1.pdf"];
window.SAMPLE_GROUPS = [
  ["Should pass", ["02_happy_scanned.pdf", "03_within_tolerance.pdf", "10_ec1_implied_unique.pdf", "32_recurring_legit.pdf",
    "40_ec4_bundle_inclusive.pdf", "54_outstanding_balance.pdf", "70_multi_invoice_bundle.pdf"]],
  ["Matching to the purchase order", ["11_ec1_implied_ambiguous.pdf", "41_ec4_bundle_missing_item.pdf", "50_offsetting_line_prices.pdf",
    "53_po_other_vendor.pdf", "58_currency_mismatch.pdf"]],
  ["Duplicates", ["30_ec3_regenerated_dup.pdf", "31_ec3_revised_amount.pdf", "33_suspected_dup_new_number.pdf"]],
  ["Fraud and vendor controls", ["52_unknown_vendor.pdf", "60_inactive_vendor.pdf", "59_prompt_injection.pdf"]],
  ["Bad or incomplete documents", ["55_arithmetic_error.pdf", "56_missing_invoice_number.pdf", "57_proforma.pdf", "80_corrupt.pdf"]],
  ["Unseen real-world layouts (outside benchmark, vendors not on our list)", ["ieb_currency-nad-bare-dollar.pdf",
    "ieb_credit-r-minus-1.pdf", "ieb_photo-perspective-moderate.pdf"]]
];
