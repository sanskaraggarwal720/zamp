"""T9.1: BEGIN IMMEDIATE + re-check inside the lock. Separate connection per thread on a file DB."""
import json
import threading

from ap import db
from ap.pipeline import _recheck
from corpus.seed import HISTORY, POLICY, POS, VENDORS


def _race(tmp_path, rows):
    path = str(tmp_path / "race.sqlite")
    db.seed(db.connect(path), VENDORS, POS, HISTORY)
    barrier, out, errs = threading.Barrier(len(rows)), [], []

    def worker(row):
        c = db.connect(path)
        barrier.wait()
        try:
            out.append(db.commit(c, row, _recheck(POLICY)))
        except Exception as e:  # surfaced below
            errs.append(e)

    ts = [threading.Thread(target=worker, args=(r,)) for r in rows]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs, errs
    return out, db.connect(path)


def test_two_invoices_one_po_capacity(tmp_path, mkrow):
    # PO-2026-202 authorises 500,000; each invoice nets 300,000 -> only one fits
    out, c = _race(tmp_path, [mkrow("RACE-A"), mkrow("RACE-B")])
    assert sorted(r["decision"] for r in out) == ["APPROVED", "BLOCKED"]
    loser = next(r for r in out if r["decision"] == "BLOCKED")
    assert "CONCURRENT_CAPACITY_EXCEEDED" in json.loads(loser["reason_codes"])
    assert db.committed(c, "PO-2026-202") == 300000
    assert db.verify_audit(c)


def test_same_invoice_number_concurrently(tmp_path, mkrow):
    out, c = _race(tmp_path, [mkrow("SAME-1", vendor="V03", po=None, net="1000", sha="h1"),
                              mkrow("SAME-1", vendor="V03", po=None, net="1000", sha="h2")])
    assert sorted(r["decision"] for r in out) == ["APPROVED", "DUPLICATE"]
    loser = next(r for r in out if r["decision"] == "DUPLICATE")
    assert "CONCURRENT_DUPLICATE" in json.loads(loser["reason_codes"])
    assert db.verify_audit(c)
