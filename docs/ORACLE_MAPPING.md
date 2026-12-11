# Oracle ↔ PostgreSQL mapping

The checks are written for PostgreSQL. This is how each one maps to the Oracle
views I used in Finacle production support, so the same idea can be run on an
Oracle core-banking database.

| Check | PostgreSQL source | Oracle equivalent |
|-------|-------------------|-------------------|
| Long-running queries | `pg_stat_activity` (`state`, `query_start`) | `V$SESSION` (`STATUS='ACTIVE'`, `LAST_CALL_ET`) + `V$SQL` |
| Blocking locks | `pg_blocking_pids()` | `V$SESSION.BLOCKING_SESSION`, `DBA_BLOCKERS` / `DBA_WAITERS` |
| Connection usage | `count(pg_stat_activity)` vs `max_connections` | `V$RESOURCE_LIMIT` (`sessions`, `processes`) |
| Standby lag | `pg_stat_replication.replay_lag` | `V$DATAGUARD_STATS` (`apply lag`), or GoldenGate `LAG EXTRACT` / `LAG REPLICAT` |
| Slow-SQL history | `pg_stat_statements` | AWR / `V$SQLSTATS`, `DBMS_XPLAN.DISPLAY_CURSOR` |
| Business checks (stuck batches, backlog, ledger) | plain SQL on app tables | same SQL; `make_interval(mins => n)` becomes `NUMTODSINTERVAL(n, 'MINUTE')` |

## SQL differences that came up

| PostgreSQL | Oracle |
|------------|--------|
| `BIGSERIAL` | `NUMBER GENERATED ALWAYS AS IDENTITY` |
| `count(*) FILTER (WHERE …)` | `SUM(CASE WHEN … THEN 1 ELSE 0 END)` |
| `now() - interval '1 hour'` | `SYSTIMESTAMP - INTERVAL '1' HOUR` |
| Partial unique index (`WHERE status = 'OPEN'`) | Function-based unique index on `CASE WHEN status='OPEN' THEN check_name END` |
| `JSONB` | `JSON` (21c) or `CLOB` with `IS JSON` |
| `LIMIT 50` | `FETCH FIRST 50 ROWS ONLY` |
