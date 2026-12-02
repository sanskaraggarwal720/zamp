"""Vendor master, PO book and invoice history. Scenario numbers refer to edgecase.md."""
from decimal import Decimal as D

TODAY = "2026-11-30"

VENDORS = [
    # id, name, aliases, tax_id, bank_account, status, locale, currency, email_domain
    ("V01", "ABC Technologies Pvt Ltd", "ABC Technologies|ABC Tech", "29ABCTE1234F1Z5", "50100200304821", "ACTIVE", "IN", "INR", "abctech.in"),
    ("V02", "Tech Solutions Pvt Ltd", "Tech Solutions", "27TECHS5678K1Z2", "60200300405512", "ACTIVE", "IN", "INR", "techsolutions.in"),
    ("V03", "Northwind Office Supplies", "Northwind", "07NWOSP2468L1Z9", "11122233344455", "ACTIVE", "IN", "INR", "northwind.in"),
    ("V04", "Globex Infrastructure Ltd", "Globex", "33GLOBX1357M1Z1", "99988877766601", "ACTIVE", "IN", "INR", "globex.in"),
    ("V05", "Umbrella Facility Services", "Umbrella Facilities", "29UMBRF9753N1Z4", "44455566677702", "ACTIVE", "IN", "INR", "umbrella.in"),
    ("V06", "Stark Workstations Pvt Ltd", "Stark Workstations", "24STARK8642P1Z7", "31313131313103", "ACTIVE", "IN", "INR", "stark.in"),
    ("V08", "Initech Cloud Services", "Initech", "29INITC1122Q1Z3", "70700800909911", "ACTIVE", "IN", "INR", "initech.cloud"),
    ("V09", "Wayne Exports Inc", "Wayne Exports", "US-EIN-84-1234567", "021000021998877", "ACTIVE", "US", "USD", "wayne.com"),
    ("V10", "Hooli Hardware", "Hooli", "29HOOLI4455R1Z8", "12121212121210", "INACTIVE", "IN", "INR", "hooli.in"),
]

# po_id, vendor_id, status, currency, po_date, description, lines[(desc, sku, qty, unit_price)]
POS = [
    ("PO-2026-101", "V01", "OPEN", "INR", "2026-08-01", "IT support retainer FY26 (billed in instalments)", [("IT support services", "SVC-ITS", 1, 100000)]),
    ("PO-2026-110", "V01", "OPEN", "INR", "2026-09-01", "Antivirus licences", [("Antivirus licence annual", "AV-1Y", 50, 1000)]),
    ("PO-2026-120", "V01", "OPEN", "INR", "2026-10-01", "Network switches", [("Managed network switch 24-port", "NSW-24", 4, 15000)]),
    ("PO-2026-201", "V02", "OPEN", "INR", "2026-10-05", "Laptops for sales team", [("Enterprise laptop 14in i7", "LTP-E14", 10, 50000)]),
    ("PO-2026-202", "V02", "OPEN", "INR", "2026-10-05", "Monitors for sales team", [("27in IPS monitor", "MON-27", 10, 50000)]),
    ("PO-2026-203", "V02", "OPEN", "INR", "2026-10-07", "Laptops for support team", [("Enterprise laptop 14in i7", "LTP-E14", 10, 50000)]),
    ("PO-2026-204", "V04", "OPEN", "INR", "2026-10-07", "Laptops for ops team", [("Enterprise laptop 14in i7", "LTP-E14", 10, 50000)]),
    ("PO-2026-301", "V03", "OPEN", "INR", "2026-10-10", "Printer paper", [("A4 copier paper ream", "PAP-A4", 200, 250)]),
    ("PO-2026-302", "V03", "OPEN", "INR", "2026-10-10", "Toner", [("Laser toner cartridge black", "TNR-BK", 40, 3000)]),
    ("PO-2026-303", "V03", "OPEN", "INR", "2026-10-12", "Office chairs", [("Ergonomic office chair", "CHR-ERG", 8, 2500)]),
    ("PO-2026-304", "V03", "OPEN", "INR", "2026-10-12", "Stationery", [("Stationery kit", "STN-KIT", 100, 150)]),
    ("PO-2026-305", "V03", "OPEN", "INR", "2026-10-15", "Whiteboards", [("Magnetic whiteboard 4x3", "WBD-43", 5, 5000)]),
    ("PO-2026-306", "V03", "OPEN", "INR", "2026-10-15", "Storage furniture", [("Steel filing cabinet", "CAB-ST", 4, 6000), ("LED desk lamp", "LMP-LED", 8, 1000), ("Wooden bookshelf", "SHF-WD", 2, 4000)]),
    ("PO-2026-401", "V06", "OPEN", "INR", "2026-10-20", "Workstation set - design", [("Laptop", "WS-LTP", 1, 45000), ("Monitor", "WS-MON", 1, 12000), ("Keyboard", "WS-KBD", 1, 2000), ("Mouse", "WS-MSE", 1, 1000)]),
    ("PO-2026-402", "V06", "OPEN", "INR", "2026-10-20", "Workstation set - finance", [("Laptop", "WS-LTP", 1, 45000), ("Monitor", "WS-MON", 1, 12000), ("Keyboard", "WS-KBD", 1, 2000), ("Mouse", "WS-MSE", 1, 1000)]),
    ("PO-2026-403", "V06", "OPEN", "INR", "2026-10-21", "Docking stations", [("USB-C docking station", "DCK-UC", 10, 5000)]),
    ("PO-2026-404", "V06", "OPEN", "INR", "2026-10-21", "Webcams", [("HD webcam", "CAM-HD", 20, 2500)]),
    ("PO-2026-501", "V04", "OPEN", "INR", "2026-10-25", "Laptops and monitors - HQ", [("Enterprise laptop 14in i7", "LTP-E14", 8, 50000), ("27in IPS monitor", "MON-27", 10, 10000)]),
    ("PO-2026-502", "V04", "OPEN", "INR", "2026-10-25", "Structured cabling", [("Structured cabling work", "SVC-CBL", 1, 100000)]),
    ("PO-2026-601", "V05", "OPEN", "INR", "2026-11-01", "Facility services November", [("Housekeeping services", "SVC-HK", 1, 80000), ("Security services", "SVC-SEC", 1, 40000)]),
    ("PO-2026-602", "V05", "OPEN", "INR", "2026-11-01", "Grounds services November", [("Pest control", "SVC-PST", 1, 12000), ("Garden maintenance", "SVC-GDN", 1, 8000)]),
    ("PO-2026-603", "V05", "OPEN", "INR", "2026-11-02", "Deep cleaning", [("Deep cleaning - 3 floors", "SVC-DC", 1, 30000)]),
    ("PO-2026-701", "V09", "OPEN", "INR", "2026-11-03", "Imported server racks", [("42U server rack", "RCK-42", 2, 90000)]),
    ("PO-2026-801", "V08", "OPEN", "INR", "2026-01-01", "SaaS subscription FY26", [("Helpdesk SaaS subscription monthly", "SAAS-HD", 12, 25000)]),
    ("PO-2026-901", "V10", "OPEN", "INR", "2026-09-01", "Hard drives", [("2TB SSD", "SSD-2T", 10, 9000)]),
]

# Already-processed invoices (committed, not necessarily paid). net = pre-tax comparable amount.
# vendor_id, invoice_number, invoice_date, po_id, net, total, decision, billing_period, lines_sig
HISTORY = [
    ("V01", "INV-001", "2026-09-05", "PO-2026-101", D("40000"), D("47200"), "APPROVED", None, "it support services"),
    ("V01", "INV-002", "2026-10-05", "PO-2026-101", D("45000"), D("53100"), "APPROVED", None, "it support services"),
    ("V01", "INV-2026-001", "2026-11-15", "PO-2026-110", D("50000"), D("59000"), "APPROVED", None, "antivirus licence annual"),
    ("V08", "ICS-2026-10", "2026-10-01", "PO-2026-801", D("25000"), D("29500"), "APPROVED", "2026-10", "helpdesk saas subscription monthly"),
]

# Stress-corpus master data (corpus/stress.py): separate vendors V11-V18, so dev results are unaffected.
from .stress_seed import HISTORY as _SH, POS as _SP, VENDORS as _SV  # noqa: E402

VENDORS += _SV
POS += _SP
HISTORY += _SH

# Policy (edgecase.md section 7). Illustrative; configurable.
POLICY = {
    "tolerance_pct": D("0.02"),
    "tolerance_abs": D("1000"),
    "line_price_tolerance_pct": D("0.02"),
    "implied_po_auto_approve": True,      # edgecase.md: approve only if uniquely supported
    "implied_margin": 0.15,
    "implied_min_score": 0.75,
    "min_field_conf": 0.80,
    "near_dup_days": 7,
    "review_cost_inr": D("500"),          # analyst cost per review, for expected-loss gate (T8.3)
}
