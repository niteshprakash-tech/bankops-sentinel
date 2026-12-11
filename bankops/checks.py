"""Health checks a payments production-support team runs every few minutes.

Each check returns a CheckResult. Thresholds live in THRESHOLDS so they can
be tuned without touching the SQL.
"""

from __future__ import annotations

from typing import Callable

import psycopg

from .incidents import CheckResult

THRESHOLDS = {
    "stuck_batch_minutes": 30,      # a batch PROCESSING longer than this is stuck
    "rtgs_sla_minutes": 30,         # RTGS should settle within 30 minutes
    "neft_sla_minutes": 60,         # NEFT: next half-hourly batch plus margin
    "failure_rate_pct": 5.0,        # failed / all transfers in the last hour
    "min_volume_for_rate": 20,      # don't alarm on a rate from tiny volumes
    "long_query_seconds": 30,       # active statement running longer than this
    "connection_usage_pct": 80.0,   # used / max_connections
    "replica_lag_seconds": 60,
}


def check_stuck_batches(conn: psycopg.Connection) -> CheckResult:
    t = THRESHOLDS["stuck_batch_minutes"]
    rows = conn.execute(
        """
        SELECT b.batch_id, b.channel,
               round(extract(epoch FROM now() - b.started_at) / 60) AS minutes,
               count(t.transfer_id) AS transfers,
               coalesce(sum(t.amount), 0) AS amount
        FROM settlement_batches b
        LEFT JOIN transfers t ON t.batch_id = b.batch_id
        WHERE b.status = 'PROCESSING' AND b.started_at < now() - make_interval(mins => %s)
        GROUP BY b.batch_id
        ORDER BY b.started_at
        """,
        (t,),
    ).fetchall()
    if not rows:
        return CheckResult("stuck_batches", True, "No settlement batch is stuck.")
    batches = [{"batch_id": r[0], "channel": r[1], "minutes": int(r[2]),
                "transfers": r[3], "amount": str(r[4])} for r in rows]
    total = sum(b["transfers"] for b in batches)
    return CheckResult(
        "stuck_batches", False,
        f"{len(rows)} settlement batch(es) stuck in PROCESSING for over {t} min, "
        f"holding {total} transfer(s).",
        impact=1, urgency=1 if total >= 10 else 2,
        details={"batches": batches},
    )


def check_settlement_backlog(conn: psycopg.Connection) -> CheckResult:
    rows = conn.execute(
        """
        SELECT channel, count(*), coalesce(sum(amount), 0),
               round(max(extract(epoch FROM now() - created_at)) / 60)
        FROM transfers
        WHERE status IN ('PENDING', 'QUEUED') AND batch_id IS NULL
          AND created_at < now() - make_interval(mins =>
                CASE channel WHEN 'RTGS' THEN %s ELSE %s END)
        GROUP BY channel
        """,
        (THRESHOLDS["rtgs_sla_minutes"], THRESHOLDS["neft_sla_minutes"]),
    ).fetchall()
    if not rows:
        return CheckResult("settlement_backlog", True, "No transfer is past its settlement SLA.")
    detail = {r[0]: {"count": r[1], "amount": str(r[2]), "oldest_minutes": int(r[3])} for r in rows}
    rtgs = "RTGS" in detail
    count = sum(d["count"] for d in detail.values())
    return CheckResult(
        "settlement_backlog", False,
        f"{count} transfer(s) waiting past SLA ({', '.join(detail)}).",
        impact=1 if rtgs else 2, urgency=1 if rtgs else 2,
        details=detail,
    )


def check_failure_rate(conn: psycopg.Connection) -> CheckResult:
    total, failed = conn.execute(
        """
        SELECT count(*), count(*) FILTER (WHERE status = 'FAILED')
        FROM transfers WHERE created_at > now() - interval '1 hour'
        """
    ).fetchone()
    rate = (failed / total * 100) if total else 0.0
    limit = THRESHOLDS["failure_rate_pct"]
    details = {"total_last_hour": total, "failed_last_hour": failed, "failure_rate_pct": round(rate, 2)}
    if total < THRESHOLDS["min_volume_for_rate"] or rate <= limit:
        return CheckResult("failure_rate", True, f"Failure rate {rate:.1f}% (limit {limit}%).",
                           details=details)
    reasons = conn.execute(
        """
        SELECT coalesce(failure_reason, 'unknown'), count(*) FROM transfers
        WHERE status = 'FAILED' AND created_at > now() - interval '1 hour'
        GROUP BY 1 ORDER BY 2 DESC LIMIT 3
        """
    ).fetchall()
    details["top_reasons"] = {r[0]: r[1] for r in reasons}
    return CheckResult(
        "failure_rate", False,
        f"Failure rate {rate:.1f}% in the last hour (limit {limit}%). Top reason: {reasons[0][0]}.",
        impact=2, urgency=1 if rate > 3 * limit else 2,
        details=details,
    )


def check_ledger_balance(conn: psycopg.Connection) -> CheckResult:
    """Every settled transfer must have one debit and one credit of equal amount."""
    rows = conn.execute(
        """
        SELECT t.utr,
               coalesce(sum(l.amount) FILTER (WHERE l.direction = 'D'), 0) AS debits,
               coalesce(sum(l.amount) FILTER (WHERE l.direction = 'C'), 0) AS credits
        FROM transfers t
        LEFT JOIN ledger_entries l ON l.transfer_id = t.transfer_id
        WHERE t.status = 'SETTLED'
        GROUP BY t.transfer_id, t.utr, t.amount
        HAVING coalesce(sum(l.amount) FILTER (WHERE l.direction = 'D'), 0) <> t.amount
            OR coalesce(sum(l.amount) FILTER (WHERE l.direction = 'C'), 0) <> t.amount
        LIMIT 50
        """
    ).fetchall()
    if not rows:
        return CheckResult("ledger_balance", True, "Ledger balanced for all settled transfers.")
    return CheckResult(
        "ledger_balance", False,
        f"{len(rows)} settled transfer(s) have unbalanced ledger entries.",
        impact=1, urgency=2,
        details={"utrs": [{"utr": r[0], "debits": str(r[1]), "credits": str(r[2])} for r in rows]},
    )


def check_long_running_queries(conn: psycopg.Connection) -> CheckResult:
    t = THRESHOLDS["long_query_seconds"]
    rows = conn.execute(
        """
        SELECT pid, usename, round(extract(epoch FROM now() - query_start)) AS secs,
               left(query, 120)
        FROM pg_stat_activity
        WHERE state = 'active' AND pid <> pg_backend_pid()
          AND query_start < now() - make_interval(secs => %s)
        ORDER BY query_start
        """,
        (t,),
    ).fetchall()
    if not rows:
        return CheckResult("long_running_queries", True, f"No query running longer than {t}s.")
    return CheckResult(
        "long_running_queries", False,
        f"{len(rows)} query(ies) running longer than {t}s; longest {int(rows[0][2])}s.",
        impact=2, urgency=2,
        details={"queries": [{"pid": r[0], "user": r[1], "seconds": int(r[2]), "sql": r[3]} for r in rows]},
    )


def check_blocking_locks(conn: psycopg.Connection) -> CheckResult:
    rows = conn.execute(
        """
        SELECT blocked.pid, blocking.pid, left(blocked.query, 120)
        FROM pg_stat_activity blocked
        JOIN LATERAL unnest(pg_blocking_pids(blocked.pid)) AS b(pid) ON true
        JOIN pg_stat_activity blocking ON blocking.pid = b.pid
        """
    ).fetchall()
    if not rows:
        return CheckResult("blocking_locks", True, "No session is blocked by another.")
    return CheckResult(
        "blocking_locks", False,
        f"{len(rows)} session(s) blocked by locks.",
        impact=2, urgency=1,
        details={"blocked": [{"pid": r[0], "blocked_by": r[1], "sql": r[2]} for r in rows]},
    )


def check_connection_usage(conn: psycopg.Connection) -> CheckResult:
    used, maximum = conn.execute(
        "SELECT (SELECT count(*) FROM pg_stat_activity), current_setting('max_connections')::int"
    ).fetchone()
    pct = used / maximum * 100
    limit = THRESHOLDS["connection_usage_pct"]
    details = {"used": used, "max": maximum, "pct": round(pct, 1)}
    if pct <= limit:
        return CheckResult("connection_usage", True, f"{pct:.0f}% of connections in use.", details=details)
    return CheckResult("connection_usage", False,
                       f"{pct:.0f}% of connections in use (limit {limit}%).",
                       impact=2, urgency=1 if pct > 95 else 2, details=details)


def check_replication_lag(conn: psycopg.Connection) -> CheckResult:
    rows = conn.execute(
        """
        SELECT application_name, client_addr::text,
               coalesce(extract(epoch FROM replay_lag), 0)
        FROM pg_stat_replication
        """
    ).fetchall()
    if not rows:
        return CheckResult("replication_lag", True, "No standby configured; check skipped.", skipped=True)
    t = THRESHOLDS["replica_lag_seconds"]
    lagging = [{"standby": r[0], "addr": r[1], "lag_seconds": float(r[2])} for r in rows if r[2] > t]
    if not lagging:
        return CheckResult("replication_lag", True, f"All standbys within {t}s.")
    return CheckResult("replication_lag", False,
                       f"{len(lagging)} standby(s) lagging more than {t}s; DR copy is behind.",
                       impact=2, urgency=2, details={"standbys": lagging})


ALL_CHECKS: list[Callable[[psycopg.Connection], CheckResult]] = [
    check_stuck_batches,
    check_settlement_backlog,
    check_failure_rate,
    check_ledger_balance,
    check_long_running_queries,
    check_blocking_locks,
    check_connection_usage,
    check_replication_lag,
]


def run_all(conn: psycopg.Connection) -> list[CheckResult]:
    results = []
    for check in ALL_CHECKS:
        try:
            results.append(check(conn))
        except psycopg.Error as exc:  # a broken check must not hide the others
            results.append(CheckResult(check.__name__.removeprefix("check_"), False,
                                       f"Check could not run: {exc}", impact=2, urgency=2))
    return results
