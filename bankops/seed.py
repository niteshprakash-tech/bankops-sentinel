"""Generate synthetic RTGS/NEFT data, optionally with injected faults.

Faults let you rehearse a support shift: run `bankops seed --faults all`,
then `bankops check` and see which incidents are raised.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import psycopg

FAULTS = ("stuck_batch", "backlog", "failure_spike", "ledger_mismatch")

_FIRST = ["Asha", "Ravi", "Meena", "Arjun", "Kavita", "Imran", "Sunita", "Vikram", "Neha", "Rahul"]
_LAST = ["Sharma", "Iyer", "Khan", "Patel", "Reddy", "Gupta", "Nair", "Singh", "Das", "Mehta"]
_IFSC = ["PUNB0123400", "SBIN0001234", "HDFC0004567", "ICIC0007890", "UTIB0002345"]


def _utr(rng: random.Random, channel: str, n: int) -> str:
    return f"{channel}{datetime.now(timezone.utc):%y%m%d}{n:08d}{rng.randint(10, 99)}"


def seed(
    conn: psycopg.Connection,
    accounts: int = 50,
    batches: int = 20,
    faults: tuple[str, ...] = (),
    rng_seed: int = 42,
) -> dict:
    """Insert healthy history, then any requested faults. Returns counts."""
    unknown = set(faults) - set(FAULTS)
    if unknown:
        raise ValueError(f"Unknown fault(s): {', '.join(sorted(unknown))}")

    rng = random.Random(rng_seed)
    now = datetime.now(timezone.utc)
    counter = 0

    with conn.transaction():
        cur = conn.cursor()
        acct_ids = []
        for i in range(accounts):
            cur.execute(
                "INSERT INTO accounts (account_no, ifsc, holder_name, balance) "
                "VALUES (%s, %s, %s, %s) RETURNING account_id",
                (
                    f"{1000000000 + i:012d}",
                    rng.choice(_IFSC),
                    f"{rng.choice(_FIRST)} {rng.choice(_LAST)}",
                    Decimal(rng.randint(50_000, 5_000_000)),
                ),
            )
            acct_ids.append(cur.fetchone()[0])

        def new_transfer(channel, status, created, batch_id=None, reason=None):
            nonlocal counter
            counter += 1
            debit, credit = rng.sample(acct_ids, 2)
            low, high = (200_000, 5_000_000) if channel == "RTGS" else (100, 199_999)
            amount = Decimal(rng.randint(low, high))
            settled = created + timedelta(minutes=rng.randint(1, 20)) if status == "SETTLED" else None
            cur.execute(
                "INSERT INTO transfers (utr, channel, debit_account, credit_account, amount, "
                "status, failure_reason, batch_id, created_at, settled_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING transfer_id",
                (_utr(rng, channel, counter), channel, debit, credit, amount,
                 status, reason, batch_id, created, settled),
            )
            tid = cur.fetchone()[0]
            if status == "SETTLED":
                cur.execute(
                    "INSERT INTO ledger_entries (transfer_id, account_id, direction, amount, posted_at) "
                    "VALUES (%s,%s,'D',%s,%s), (%s,%s,'C',%s,%s)",
                    (tid, debit, amount, settled, tid, credit, amount, settled),
                )
            return tid

        # Healthy, fully settled history spread over the last 6 hours.
        for b in range(batches):
            channel = "NEFT" if b % 3 else "RTGS"
            created = now - timedelta(minutes=30 * (batches - b) % 360 + 40)
            cur.execute(
                "INSERT INTO settlement_batches (channel, status, created_at, started_at, settled_at) "
                "VALUES (%s,'SETTLED',%s,%s,%s) RETURNING batch_id",
                (channel, created, created + timedelta(minutes=1), created + timedelta(minutes=5)),
            )
            batch_id = cur.fetchone()[0]
            for _ in range(1 if channel == "RTGS" else rng.randint(5, 15)):
                new_transfer(channel, "SETTLED", created, batch_id)

        # A normal trickle of failures (~2%) in the last hour.
        for _ in range(40):
            new_transfer("NEFT", "SETTLED", now - timedelta(minutes=rng.randint(1, 55)))
        new_transfer("NEFT", "FAILED", now - timedelta(minutes=10), reason="Beneficiary account closed")

        # ---- injected faults -------------------------------------------------
        if "stuck_batch" in faults:
            cur.execute(
                "INSERT INTO settlement_batches (channel, status, created_at, started_at) "
                "VALUES ('NEFT','PROCESSING',%s,%s) RETURNING batch_id",
                (now - timedelta(minutes=95), now - timedelta(minutes=90)),
            )
            stuck = cur.fetchone()[0]
            for _ in range(12):
                new_transfer("NEFT", "QUEUED", now - timedelta(minutes=95), stuck)

        if "backlog" in faults:
            for _ in range(25):
                new_transfer("RTGS", "PENDING", now - timedelta(minutes=rng.randint(45, 120)))

        if "failure_spike" in faults:
            for _ in range(30):
                new_transfer("NEFT", "FAILED", now - timedelta(minutes=rng.randint(1, 50)),
                             reason="Timeout from clearing interface")

        if "ledger_mismatch" in faults:
            # A settled transfer whose CREDIT leg was never posted.
            tid = new_transfer("NEFT", "SETTLED", now - timedelta(minutes=30))
            cur.execute("DELETE FROM ledger_entries WHERE transfer_id = %s AND direction = 'C'", (tid,))

    return {"accounts": accounts, "transfers": counter, "faults": list(faults)}
