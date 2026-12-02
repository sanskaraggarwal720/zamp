import pytest

from ap import db
from ap.pipeline import _recheck
from corpus.seed import POLICY

R = _recheck(POLICY)


def _held(con, mkrow, no, net, po="PO-2026-202", decision="NEEDS_REVIEW"):
    return db.commit(con, mkrow(no, po=po, net=net, decision=decision), R)["id"]


def test_override_held_invoice_to_approved(con, mkrow):
    i = _held(con, mkrow, "OVR-1", "100000")
    assert db.override(con, i, "APPROVED", "alice", "buyer confirmed", R) == "APPROVED"
    assert con.execute("SELECT decision FROM invoices WHERE id=?", (i,)).fetchone()[0] == "APPROVED"
    assert con.execute("SELECT event FROM audit ORDER BY id DESC LIMIT 1").fetchone()[0] == "OVERRIDE"
    assert db.verify_audit(con)


def test_override_to_rejection_allowed_without_capacity(con, mkrow):
    i = _held(con, mkrow, "OVR-2", "900000")
    assert db.override(con, i, "BLOCKED", "alice", "reject", R) == "BLOCKED"


def test_override_refused_when_capacity_exceeded(con, mkrow):
    i = _held(con, mkrow, "OVR-3", "900000")  # PO-202 authorises 500,000
    with pytest.raises(ValueError, match="override refused"):
        db.override(con, i, "APPROVED", "alice", "please", R)
    assert con.execute("SELECT decision FROM invoices WHERE id=?", (i,)).fetchone()[0] == "NEEDS_REVIEW"


def test_override_refused_for_empty_note(con, mkrow):
    i = _held(con, mkrow, "OVR-4", "1000")
    for note in ("", "   "):
        with pytest.raises(ValueError, match="note required"):
            db.override(con, i, "APPROVED", "alice", note, R)


def test_override_refused_for_approved_invoice(con, mkrow):
    i = _held(con, mkrow, "OVR-5", "1000", decision="APPROVED")
    with pytest.raises(ValueError, match="only held"):
        db.override(con, i, "BLOCKED", "alice", "undo", R)
