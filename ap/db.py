"""SQLite store: vendor master, POs, invoice ledger, hash-chained audit log.
Commit of a decision is atomic (BEGIN IMMEDIATE): duplicate re-check + PO capacity re-check + insert (T9.1)."""
import hashlib
import json
import sqlite3
import threading
from decimal import Decimal

from .money import loose_invoice_no, norm_invoice_no, norm_name, norm_po

SCHEMA = """
CREATE TABLE IF NOT EXISTS vendors(vendor_id TEXT PRIMARY KEY, name TEXT, norm_name TEXT, aliases TEXT, tax_id TEXT,
  bank_account TEXT, status TEXT, locale TEXT, currency TEXT, email_domain TEXT);
CREATE TABLE IF NOT EXISTS pos(po_id TEXT PRIMARY KEY, norm_po TEXT, vendor_id TEXT, status TEXT, currency TEXT,
  po_date TEXT, description TEXT, amount TEXT);
CREATE TABLE IF NOT EXISTS po_lines(po_id TEXT, line_no INT, description TEXT, sku TEXT, qty TEXT, unit_price TEXT, amount TEXT,
  pack INT DEFAULT 1);
CREATE TABLE IF NOT EXISTS invoices(id INTEGER PRIMARY KEY AUTOINCREMENT, file_sha256 TEXT, file_name TEXT,
  vendor_id TEXT, invoice_number TEXT, norm_no TEXT, loose_no TEXT, invoice_date TEXT, billing_period TEXT,
  po_id TEXT, net TEXT, total TEXT, currency TEXT, decision TEXT, reason_codes TEXT, explanation TEXT,
  lines_sig TEXT, route_to TEXT, trace TEXT, lines_json TEXT, po_alloc TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS ix_inv_dup ON invoices(vendor_id, norm_no);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, invoice_id INT, event TEXT, payload TEXT,
  prev_hash TEXT, hash TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
"""
_lock = threading.Lock()


def connect(path: str) -> sqlite3.Connection:
    con = sqlite3.connect(path, timeout=10, isolation_level=None, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=5000")
    con.executescript(SCHEMA)
    return con


def seed(con, vendors, pos, history):
    con.execute("BEGIN")
    for t in ("vendors", "pos", "po_lines", "invoices", "audit"):
        con.execute(f"DELETE FROM {t}")
    for v in vendors:
        con.execute("INSERT INTO vendors VALUES(?,?,?,?,?,?,?,?,?,?)", (v[0], v[1], norm_name(v[1]), v[2], *v[3:]))
    for po_id, vid, status, cur, d, desc, lines in pos:
        total = sum(Decimal(str(l[2])) * Decimal(str(l[3])) for l in lines)
        con.execute("INSERT INTO pos VALUES(?,?,?,?,?,?,?,?)", (po_id, norm_po(po_id), vid, status, cur, d, desc, str(total)))
        for i, l in enumerate(lines, 1):
            ld, sku, qty, price = l[:4]
            pack = l[4] if len(l) > 4 else 1  # units per PO unit (C8 unit-of-measure conversion)
            con.execute("INSERT INTO po_lines VALUES(?,?,?,?,?,?,?,?)",
                        (po_id, i, ld, sku, str(qty), str(price), str(Decimal(str(qty)) * Decimal(str(price))), pack))
    for h in history:
        vid, no, d, po, net, total, dec, period, sig = h[:9]
        lines = json.dumps([{"description": a, "qty": str(b)} for a, b in h[9]]) if len(h) > 9 else None
        con.execute("""INSERT INTO invoices(file_sha256,file_name,vendor_id,invoice_number,norm_no,loose_no,invoice_date,
            billing_period,po_id,net,total,currency,decision,reason_codes,lines_sig,lines_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    ("seed-" + no, "history", vid, no, norm_invoice_no(no), loose_invoice_no(no), d, period, po,
                     str(net), str(total), "INR", dec, "[]", sig, lines))
    con.execute("COMMIT")


def vendors(con):
    return [dict(r) for r in con.execute("SELECT * FROM vendors")]


def po(con, po_id):
    r = con.execute("SELECT * FROM pos WHERE po_id=? OR norm_po=?", (po_id, norm_po(po_id))).fetchone()
    return _po_dict(con, r) if r else None


def open_pos(con, vendor_id):
    return [_po_dict(con, r) for r in con.execute(
        "SELECT * FROM pos WHERE vendor_id=? AND status IN ('OPEN','PARTIALLY_INVOICED')", (vendor_id,))]


def _po_dict(con, r):
    d = dict(r)
    d["amount"] = Decimal(d["amount"])
    d["lines"] = [dict(x, qty=Decimal(x["qty"]), unit_price=Decimal(x["unit_price"]), amount=Decimal(x["amount"]), pack=x["pack"] or 1)
                  for x in con.execute("SELECT * FROM po_lines WHERE po_id=? ORDER BY line_no", (d["po_id"],))]
    d["committed"] = committed(con, d["po_id"])
    d["remaining"] = d["amount"] - d["committed"]
    return d


def committed(con, po_id, exclude_id=None) -> Decimal:
    """Approved (committed, maybe unpaid) net against a PO. Multi-PO invoices store their split in po_alloc."""
    total = Decimal("0")
    for r in con.execute("SELECT net, po_id, po_alloc FROM invoices WHERE decision='APPROVED' AND id IS NOT ? AND "
                         "(po_id=? OR po_alloc LIKE ?)", (exclude_id, po_id, f'%"{po_id}"%')):
        if r["po_alloc"]:
            total += Decimal(json.loads(r["po_alloc"]).get(po_id, "0"))
        elif r["net"]:
            total += Decimal(r["net"])
    return total


def committed_line_qty(con, po_id, description) -> Decimal:
    """Quantity already approved for one PO line (I4), matched by description across stored invoice lines."""
    norm = lambda s: " ".join(s.lower().split())
    qty = Decimal("0")
    for r in con.execute("SELECT lines_json FROM invoices WHERE decision='APPROVED' AND po_id=? AND lines_json IS NOT NULL", (po_id,)):
        for l in json.loads(r["lines_json"]):
            if norm(l["description"]) == norm(description) and l.get("qty") not in (None, "None"):
                qty += Decimal(l["qty"])
    return qty


def held(con, po_id) -> Decimal:
    rows = con.execute("SELECT net FROM invoices WHERE po_id=? AND decision='NEEDS_REVIEW'", (po_id,))
    return sum((Decimal(r["net"]) for r in rows if r["net"]), Decimal("0"))


def history(con, vendor_id=None):
    sql = "SELECT * FROM invoices WHERE decision IN ('APPROVED','NEEDS_REVIEW','AWAITING_INFO')"
    args = ()
    if vendor_id:
        sql += " AND vendor_id=?"
        args = (vendor_id,)
    return [dict(r) for r in con.execute(sql, args)]


def by_hash(con, sha):
    r = con.execute("SELECT * FROM invoices WHERE file_sha256=? AND decision IN ('APPROVED','NEEDS_REVIEW')", (sha,)).fetchone()
    return dict(r) if r else None


def commit(con, row: dict, recheck) -> dict:
    """Atomic: run recheck(con, row) inside the write lock (dup + PO capacity), possibly downgrading the decision,
    then insert. recheck returns (decision, extra_reason or None)."""
    with _lock:  # sqlite BEGIN IMMEDIATE serialises writers; the lock also serialises threads sharing one connection
        con.execute("BEGIN IMMEDIATE")
        try:
            decision, extra = recheck(con, row)
            if extra:
                row["decision"] = decision
                row["reason_codes"] = json.dumps(json.loads(row["reason_codes"]) + [extra])
            cols = ",".join(row)
            cur = con.execute(f"INSERT INTO invoices({cols}) VALUES({','.join('?' * len(row))})", tuple(row.values()))
            row["id"] = cur.lastrowid
            _audit(con, row["id"], "DECISION", {k: row[k] for k in ("decision", "reason_codes", "po_id", "net")})
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
    return row


def _audit(con, invoice_id, event, payload):
    """T8.7: append-only hash chain. Tampering with any row breaks every later hash."""
    prev = con.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
    prev_hash = prev["hash"] if prev else "GENESIS"
    body = json.dumps(payload, sort_keys=True, default=str)
    h = hashlib.sha256(f"{prev_hash}|{invoice_id}|{event}|{body}".encode()).hexdigest()
    con.execute("INSERT INTO audit(invoice_id,event,payload,prev_hash,hash) VALUES(?,?,?,?,?)", (invoice_id, event, body, prev_hash, h))


def verify_audit(con) -> bool:
    prev = "GENESIS"
    for r in con.execute("SELECT * FROM audit ORDER BY id"):
        h = hashlib.sha256(f"{prev}|{r['invoice_id']}|{r['event']}|{r['payload']}".encode()).hexdigest()
        if r["prev_hash"] != prev or r["hash"] != h:
            return False
        prev = h
    return True


def override(con, invoice_id, action, actor, note, recheck):
    """T8.6: human decision on a held invoice. Re-runs dup + capacity checks atomically; never on non-held rows."""
    if not note.strip():
        raise ValueError("note required")
    with _lock:
        con.execute("BEGIN IMMEDIATE")
        try:
            r = con.execute("SELECT * FROM invoices WHERE id=?", (invoice_id,)).fetchone()
            if not r or r["decision"] not in ("NEEDS_REVIEW", "AWAITING_INFO"):
                raise ValueError("only held invoices can be overridden")
            row = dict(r)
            new = action
            if action == "APPROVED":
                missing = [k for k in ("vendor_id", "invoice_number", "invoice_date", "total") if not row.get(k)]
                if missing:  # never approve without the critical fields (B1-B3); request a corrected invoice instead
                    raise ValueError(f"override refused: missing {', '.join(missing)}; request a corrected invoice")
                new, extra = recheck(con, dict(row, decision="APPROVED", id=invoice_id))
                if extra:
                    raise ValueError(f"override refused: {extra}")
            con.execute("UPDATE invoices SET decision=? WHERE id=?", (new, invoice_id))
            _audit(con, invoice_id, "OVERRIDE", {"actor": actor, "note": note, "decision": new})
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
    return new
