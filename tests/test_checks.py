import pytest

from bankops import checks
from bankops.seed import seed


def by_name(results):
    return {r.name: r for r in results}


def test_healthy_data_passes_business_checks(conn):
    seed(conn)
    results = by_name(checks.run_all(conn))
    for name in ("stuck_batches", "settlement_backlog", "failure_rate", "ledger_balance"):
        assert results[name].ok, results[name].summary


def test_stuck_batch_is_p1(conn):
    seed(conn, faults=("stuck_batch",))
    r = checks.check_stuck_batches(conn)
    assert not r.ok
    assert r.priority == "P1"
    assert r.details["batches"][0]["transfers"] == 12


def test_rtgs_backlog_is_p1(conn):
    seed(conn, faults=("backlog",))
    r = checks.check_settlement_backlog(conn)
    assert not r.ok
    assert r.priority == "P1"
    assert r.details["RTGS"]["count"] == 25


def test_failure_spike_reports_top_reason(conn):
    seed(conn, faults=("failure_spike",))
    r = checks.check_failure_rate(conn)
    assert not r.ok
    assert "Timeout from clearing interface" in r.details["top_reasons"]


def test_ledger_mismatch_finds_missing_credit(conn):
    seed(conn, faults=("ledger_mismatch",))
    r = checks.check_ledger_balance(conn)
    assert not r.ok
    assert r.details["utrs"][0]["credits"] == "0"


def test_replication_check_skips_without_standby(conn):
    r = checks.check_replication_lag(conn)
    assert r.skipped and r.ok


def test_unknown_fault_is_rejected(conn):
    with pytest.raises(ValueError):
        seed(conn, faults=("meteor",))
