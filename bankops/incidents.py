"""ITIL-style incident handling: priority matrix, raise/resolve, RCA template."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone

import psycopg

# ITIL priority matrix. Impact and urgency each run 1 (high) to 3 (low).
#                 urgency: 1     2     3
PRIORITY_MATRIX = {1: {1: "P1", 2: "P2", 3: "P3"},
                   2: {1: "P2", 2: "P3", 3: "P4"},
                   3: {1: "P3", 2: "P4", 3: "P4"}}

# Target time to restore service for each priority, in minutes.
RESTORE_TARGET_MIN = {"P1": 60, "P2": 240, "P3": 480, "P4": 1440}


def priority(impact: int, urgency: int) -> str:
    if impact not in (1, 2, 3) or urgency not in (1, 2, 3):
        raise ValueError("impact and urgency must each be 1, 2 or 3")
    return PRIORITY_MATRIX[impact][urgency]


@dataclass
class CheckResult:
    """Outcome of one health check."""

    name: str
    ok: bool
    summary: str
    impact: int = 3
    urgency: int = 3
    details: dict = field(default_factory=dict)
    skipped: bool = False

    @property
    def priority(self) -> str | None:
        return None if self.ok or self.skipped else priority(self.impact, self.urgency)


def sync_incident(conn: psycopg.Connection, result: CheckResult) -> str:
    """Open, update or resolve the incident for one check.

    Returns what happened: 'opened', 'updated', 'resolved' or 'none'.
    Only one incident per check stays open, so a failing check run every
    minute does not flood the queue.
    """
    if result.skipped:
        return "none"
    cur = conn.cursor()
    cur.execute(
        "SELECT incident_id FROM ops_incidents WHERE check_name = %s AND status = 'OPEN'",
        (result.name,),
    )
    row = cur.fetchone()

    if result.ok:
        if row:
            cur.execute(
                "UPDATE ops_incidents SET status = 'RESOLVED', resolved_at = now() "
                "WHERE incident_id = %s",
                (row[0],),
            )
            return "resolved"
        return "none"

    payload = (result.priority, result.impact, result.urgency, result.summary,
               json.dumps(result.details, default=str))
    if row:
        cur.execute(
            "UPDATE ops_incidents SET priority=%s, impact=%s, urgency=%s, summary=%s, details=%s "
            "WHERE incident_id = %s",
            (*payload, row[0]),
        )
        return "updated"
    cur.execute(
        "INSERT INTO ops_incidents (priority, impact, urgency, summary, details, check_name) "
        "VALUES (%s,%s,%s,%s,%s,%s)",
        (*payload, result.name),
    )
    return "opened"


def rca_template(conn: psycopg.Connection, incident_id: int) -> str:
    """Root-cause-analysis draft in Markdown for one incident."""
    cur = conn.cursor()
    cur.execute(
        "SELECT incident_id, check_name, priority, summary, details, status, opened_at, resolved_at "
        "FROM ops_incidents WHERE incident_id = %s",
        (incident_id,),
    )
    row = cur.fetchone()
    if not row:
        raise LookupError(f"No incident {incident_id}")
    iid, check, prio, summary, details, status, opened, resolved = row
    duration = ""
    if resolved:
        mins = int((resolved - opened).total_seconds() // 60)
        target = RESTORE_TARGET_MIN[prio]
        duration = f"{mins} min (target {target} min, {'met' if mins <= target else 'MISSED'})"
    return f"""# RCA – INC{iid:06d} ({prio})

**Check:** `{check}`
**Status:** {status}
**Opened:** {opened:%Y-%m-%d %H:%M %Z}
**Resolved:** {f"{resolved:%Y-%m-%d %H:%M %Z}" if resolved else "—"}
**Time to restore:** {duration or "—"}

## 1. What happened
{summary}

## 2. Evidence
```json
{json.dumps(details, indent=2, default=str)}
```

## 3. Business impact
_Which channels (NEFT/RTGS), how many transfers and customers, and any regulatory reporting needed._

## 4. Timeline
| Time | Event |
|------|-------|
| {opened:%H:%M} | Alert raised by bankops-sentinel |
|  | Acknowledged by |
|  | Workaround applied |
|  | Service restored |

## 5. Root cause (5 whys)
1. Why?
2. Why?
3. Why?
4. Why?
5. Why?

## 6. Corrective and preventive actions
| Action | Owner | Due |
|--------|-------|-----|
|  |  |  |

_Draft generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC._
"""
