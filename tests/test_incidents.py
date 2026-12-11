import pytest

from bankops.incidents import CheckResult, priority, rca_template, sync_incident


@pytest.mark.parametrize("impact,urgency,expected", [
    (1, 1, "P1"), (1, 2, "P2"), (2, 1, "P2"), (2, 2, "P3"), (3, 3, "P4"),
])
def test_priority_matrix(impact, urgency, expected):
    assert priority(impact, urgency) == expected


def test_priority_rejects_bad_values():
    with pytest.raises(ValueError):
        priority(0, 1)


def test_incident_opens_updates_and_resolves(conn):
    failing = CheckResult("demo", False, "broken", impact=1, urgency=1)
    assert sync_incident(conn, failing) == "opened"
    assert sync_incident(conn, failing) == "updated"          # no duplicate incident
    assert conn.execute("SELECT count(*) FROM ops_incidents").fetchone()[0] == 1
    assert sync_incident(conn, CheckResult("demo", True, "fine")) == "resolved"
    assert sync_incident(conn, CheckResult("demo", True, "fine")) == "none"


def test_skipped_check_never_opens_incident(conn):
    assert sync_incident(conn, CheckResult("demo", True, "n/a", skipped=True)) == "none"


def test_rca_template_contains_key_sections(conn):
    sync_incident(conn, CheckResult("demo", False, "Batch stuck", impact=1, urgency=1,
                                    details={"batch_id": 7}))
    text = rca_template(conn, 1)
    assert "INC000001 (P1)" in text
    assert "Batch stuck" in text
    assert "5 whys" in text
    assert '"batch_id": 7' in text
