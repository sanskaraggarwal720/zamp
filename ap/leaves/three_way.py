"""T7.7 three-way match: invoice line qty vs goods received. Wiring: `po_match.LINES.update(three_way.LINES)`
and cfg {"lines": "three_way"}; load GRs once with seed_grs(con, GRS) (it creates the table).
Out of scope (documented): cumulative invoiced qty across earlier approved invoices (needs per-line invoice history);
a line is compared only against the GR total for its PO line."""
from datetime import date, timedelta
from decimal import Decimal

from corpus.seed import POS

from ..ingest import Unavailable
from ..models import Decision
from ..po_match import SIM, lines_milp

S = "three_way"
SQL = """CREATE TABLE IF NOT EXISTS goods_receipts(gr_id TEXT, po_id TEXT, line_no INT, qty_received TEXT, received_date TEXT);
CREATE INDEX IF NOT EXISTS ix_gr_po ON goods_receipts(po_id, line_no);"""


def ensure_schema(con):
    con.executescript(SQL)


def seed_grs(con, rows):
    """rows: (gr_id, po_id, line_no, qty_received, received_date). Replaces existing receipts."""
    ensure_schema(con)
    con.execute("BEGIN")
    con.execute("DELETE FROM goods_receipts")
    con.executemany("INSERT INTO goods_receipts VALUES(?,?,?,?,?)", [(g, p, n, str(q), d) for g, p, n, q, d in rows])
    con.execute("COMMIT")


def _sample():
    """Every goods line fully received 7 days after PO date, except PO-501 monitors (5 of 10) and PO-306 bookshelf (none)."""
    out = []
    for po_id, _v, _s, _c, d, _desc, lines in POS:
        for i, (_ld, sku, qty, _p) in enumerate((l[:4] for l in lines), 1):
            if sku.startswith("SVC-") or (po_id, i) == ("PO-2026-306", 3):
                continue
            q = 5 if (po_id, i) == ("PO-2026-501", 2) else qty
            out.append((f"GR-{po_id[-3:]}-{i}", po_id, i, q, (date.fromisoformat(d) + timedelta(days=7)).isoformat()))
    return out


GRS = _sample()


def lines_three_way(ctx, con, policy, sim="rapidfuzz"):
    lines_milp(ctx, con, policy, sim)
    if not ctx.po or not ctx.invoice.lines:
        return
    ensure_schema(con)
    if not con.execute("SELECT 1 FROM goods_receipts LIMIT 1").fetchone():
        raise Unavailable("no goods receipts loaded (seed_grs)")
    simf = SIM[sim]
    for l in ctx.invoice.lines:
        # shortcut: re-matches by best similarity (>=0.6) because lines_milp does not expose its assignment
        s, pl = max(((simf(l.description, p["description"]), p) for p in ctx.po["lines"]), key=lambda t: t[0])
        if s < 0.6 or l.qty is None or (l.sku or "").startswith("SVC-") or (pl["sku"] or "").startswith("SVC-"):
            continue
        got = sum((Decimal(r[0]) for r in con.execute("SELECT qty_received FROM goods_receipts WHERE po_id=? AND line_no=?",
                                                       (ctx.po["po_id"], pl["line_no"]))), Decimal(0))
        if l.qty > got:
            ctx.add(S, "GOODS_NOT_RECEIVED", "FAIL", f"'{l.description}': invoiced qty {l.qty} but only {got} received against "
                    f"{ctx.po['po_id']} line {pl['line_no']}.", Decision.NEEDS_REVIEW, "buyer", invoiced=str(l.qty), received=str(got))


LINES = {"three_way": lines_three_way}
