# bankops-sentinel

[![tests](https://github.com/niteshprakash-tech/bankops-sentinel/actions/workflows/ci.yml/badge.svg)](https://github.com/niteshprakash-tech/bankops-sentinel/actions/workflows/ci.yml)

Production-support health checks for an **RTGS/NEFT-style payments database**,
with ITIL-style incident handling and root-cause-analysis drafts.

It automates the checks an L2/L3 banking support team runs during a shift:
is a settlement batch stuck, are transfers waiting past their SLA, has the
failure rate spiked, does the double-entry ledger balance, and is the
database itself healthy (long queries, lock waits, connections, standby lag).
A failing check opens an incident with a P1–P4 priority. When the check
passes again, the incident is resolved.

> All data is synthetic. No real bank, customer or account data is used.

## What it checks

| Check | Fails when | Priority |
|-------|-----------|----------|
| `stuck_batches` | A settlement batch has been `PROCESSING` for 30+ min | P1 (P2 if under 10 transfers) |
| `settlement_backlog` | RTGS waits 30+ min or NEFT 60+ min without settling | P1 for RTGS, P3 for NEFT only |
| `failure_rate` | More than 5% of the last hour's transfers failed | P2, or P3 for a mild rise |
| `ledger_balance` | A settled transfer lacks a matching debit and credit | P2 |
| `long_running_queries` | An active query has run 30+ s | P3 |
| `blocking_locks` | A session is waiting on another session's lock | P2 |
| `connection_usage` | Over 80% of `max_connections` in use | P3 (P2 above 95%) |
| `replication_lag` | The DR standby is 60+ s behind (skipped if none) | P3 |

Priority comes from the ITIL matrix of **impact × urgency** (`bankops/incidents.py`).
Thresholds are in `THRESHOLDS` in `bankops/checks.py`.

## Quick start (Docker)

```bash
docker compose up --build
```

This starts PostgreSQL, loads sample data **with faults injected**, runs the
checks every 30 s and exposes metrics:

- Metrics: http://localhost:9108/metrics
- Prometheus: http://localhost:9090 (try `bankops_open_incidents`)

## Quick start (local)

```bash
pip install -e ".[dev]"
export BANKOPS_DSN=postgresql://postgres:postgres@localhost:5432/bankops

bankops seed --faults all    # sample data with every fault injected
bankops check                # run the checks; exit code 2 if any fail
bankops incidents            # open incidents, P1 first
bankops rca 1                # RCA draft for incident 1
bankops seed                 # healthy data again
bankops check                # incidents resolve as checks pass
```

Sample output:

```
FAIL stuck_batches          [P1] 1 settlement batch(es) stuck in PROCESSING for over 30 min, holding 12 transfer(s). -> incident opened
FAIL settlement_backlog     [P1] 25 transfer(s) waiting past SLA (RTGS). -> incident opened
FAIL failure_rate           [P2] Failure rate 36.5% in the last hour (limit 5.0%). Top reason: Timeout from clearing interface. -> incident opened
FAIL ledger_balance         [P2] 1 settled transfer(s) have unbalanced ledger entries. -> incident opened
OK   long_running_queries   No query running longer than 30s.
OK   blocking_locks         No session is blocked by another.
OK   connection_usage       6% of connections in use.
SKIP replication_lag        No standby configured; check skipped.
```

## Faults you can inject

`bankops seed --faults stuck_batch,backlog,failure_spike,ledger_mismatch` (or `all`):

- **stuck_batch**: a NEFT batch started 90 min ago and never finished
- **backlog**: 25 RTGS transfers pending for 45–120 min
- **failure_spike**: 30 failures with "Timeout from clearing interface"
- **ledger_mismatch**: a settled transfer whose credit leg was never posted

## Project layout

```
bankops/
  schema.sql     accounts, settlement batches, transfers, ledger, incidents
  seed.py        synthetic data + fault injection
  checks.py      the eight health checks
  incidents.py   ITIL priority matrix, open/resolve logic, RCA template
  metrics.py     Prometheus exporter
  cli.py         `bankops` command
tests/           pytest suite, runs against a real PostgreSQL in CI
docs/ORACLE_MAPPING.md   how each check maps to Oracle V$ views
```

## Tests

```bash
export BANKOPS_TEST_DSN=postgresql://postgres:postgres@localhost:5432/bankops_test
pytest -v
```

GitHub Actions runs the suite on Python 3.10 and 3.12 against PostgreSQL 16 on every push.

## Why I built it

Since 2016 I have worked on Finacle core banking and RTGS/NEFT production
support and operations at Punjab National Bank, on Oracle, with shell
scripts for monitoring. This project rebuilds that daily routine in Python on
PostgreSQL, with priorities, de-duplicated incidents and metrics a monitoring
stack can scrape. `docs/ORACLE_MAPPING.md` shows how each check carries over
to Oracle.

## License

MIT
