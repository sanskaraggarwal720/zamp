from ap import db
from ap.pipeline import _recheck
from corpus.seed import POLICY


def test_audit_chain_verifies_then_detects_tampering(con, mkrow):
    assert db.verify_audit(con)  # empty chain
    db.commit(con, mkrow("AUD-1", net="1000"), _recheck(POLICY))
    db.commit(con, mkrow("AUD-2", net="2000"), _recheck(POLICY))
    assert con.execute("SELECT COUNT(*) FROM audit").fetchone()[0] == 2
    assert db.verify_audit(con)
    con.execute("UPDATE audit SET payload=? WHERE id=1", ('{"decision": "APPROVED", "net": "1"}',))
    assert not db.verify_audit(con)
