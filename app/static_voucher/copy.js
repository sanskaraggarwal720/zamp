/* AP Checkpoint's own vocabulary: the language of a payment voucher, not of a software pipeline */
window.COPY = {
  stages: [["ingest", "Document received"], ["extract", "Values typed in"], ["confidence", "Both readers agree"],
    ["vendor", "Vendor on file"], ["validation", "Sums and GST"], ["duplicates", "Not paid before"],
    ["po_match", "Within the order"], ["decision", "Voucher signed"]],
  dec: { APPROVED: "Cleared for payment", NEEDS_REVIEW: "On hold", AWAITING_INFO: "Waiting on vendor",
    BLOCKED: "Payment stopped", DUPLICATE: "Already paid", PROCESSING_FAILED: "Unreadable" },
  st: { PENDING: "Blank", RUNNING: "Checking…", PASS: "Cleared", WARN: "Query raised", FAIL: "Exception" },
  labels: {
    "No purchase order was matched to this invoice.": "No order on file covers this invoice.",
    "Purchase order": "Order no.", "PO amount": "Order value", "Already approved against it": "Already booked",
    "Remaining before this invoice": "Balance before this bill", "This invoice (before tax)": "This bill, before GST",
    "Over / under": "Against the balance", "Over by ": "Exceeds by ", "Under by ": "Within, leaves ",
    "Exactly the remaining amount": "Uses the exact balance",
    "Vendor not recognised": "Unknown supplier", "no invoice number": "no bill number",
    "Who acts next": "Sent to", "Recommended fix": "What would clear it", "Reason codes": "Exception codes",
    "No issues found": "No exceptions", "Checks performed": "Sign-offs", "Purchase order comparison": "Against the order",
    "What we read from the invoice": "Typed from the bill", "Field": "Entry", "Value": "As typed",
    "Source in document": "Line on the page", "Confidence": "Agreement", "Nothing could be read.": "Nothing legible on the page.",
    "Case": "Bill", "Expected": "Should end as", "Start here: the 4-step demo": "Walkthrough, in this order",
    "This file could not be previewed.": "No preview for this file.", "Decision: ": "Voucher: ",
    "Invoices processed": "Vouchers", "Approved with no human touch": "Cleared untouched", "Held for a person": "On hold",
    "Blocked": "Stopped", "Duplicates stopped": "Repeat bills caught", "Value kept from risky payment": "Value not paid out",
    "Audit trail intact ✓": "Audit chain verified", "Audit trail BROKEN ✕": "Audit chain broken",
    "When": "Logged", "Outcome": "Voucher", "Vendor": "Supplier", "Invoice": "Bill no.", "PO": "Order",
    "Net": "Before GST", "Total": "Payable", "Why": "Reason", "No invoices match.": "No vouchers match.",
    "Status": "State", "Usage": "Drawn down", "Amount": "Value", "Remaining": "Balance", "Invoices": "Bills booked",
    "View details": "Open voucher", "Reason for your decision (required)": "Note for the audit log (required)",
    "Approve": "Clear for payment", "Block": "Stop payment",
    "Nothing is waiting. Run a sample that needs review to see it here.": "No vouchers are on hold.",
    "Please enter a note explaining your decision.": "Write a note for the audit log first.",
    "Reset all demo data to its starting state?": "Clear every voucher and start the books again?"
  }
};
