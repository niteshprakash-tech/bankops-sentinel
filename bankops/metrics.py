"""Prometheus metrics: run the checks on a timer and expose the results."""

from __future__ import annotations

import time

from prometheus_client import Gauge, start_http_server

from .checks import run_all
from .db import connect
from .incidents import sync_incident

CHECK_OK = Gauge("bankops_check_ok", "1 if the check passed, 0 if it failed", ["check"])
OPEN_INCIDENTS = Gauge("bankops_open_incidents", "Open incidents by priority", ["priority"])
LAST_RUN = Gauge("bankops_last_run_timestamp", "Unix time of the last completed check run")


def run_once(conn) -> None:
    for result in run_all(conn):
        if not result.skipped:
            CHECK_OK.labels(result.name).set(1 if result.ok else 0)
        sync_incident(conn, result)
    counts = dict(conn.execute(
        "SELECT priority, count(*) FROM ops_incidents WHERE status = 'OPEN' GROUP BY priority"
    ).fetchall())
    for p in ("P1", "P2", "P3", "P4"):
        OPEN_INCIDENTS.labels(p).set(counts.get(p, 0))
    LAST_RUN.set(time.time())


def serve(port: int = 9108, interval: int = 60) -> None:  # pragma: no cover - long running
    start_http_server(port)
    print(f"Metrics on http://localhost:{port}/metrics, checks every {interval}s")
    while True:
        with connect() as conn:
            run_once(conn)
        time.sleep(interval)
