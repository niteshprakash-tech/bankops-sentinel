-- bankops-sentinel: a small RTGS/NEFT-style payments schema used for
-- production-support practice. All data is synthetic.

CREATE TABLE IF NOT EXISTS accounts (
    account_id      BIGSERIAL PRIMARY KEY,
    account_no      VARCHAR(20)  NOT NULL UNIQUE,
    ifsc            VARCHAR(11)  NOT NULL,
    holder_name     VARCHAR(100) NOT NULL,
    balance         NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (balance >= 0),
    status          VARCHAR(10)  NOT NULL DEFAULT 'ACTIVE'
                    CHECK (status IN ('ACTIVE','DORMANT','FROZEN')),
    opened_at       TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- A settlement batch groups transfers that settle together
-- (NEFT settles in half-hourly batches; RTGS settles one by one, so each
-- RTGS batch normally holds a single transfer).
CREATE TABLE IF NOT EXISTS settlement_batches (
    batch_id        BIGSERIAL PRIMARY KEY,
    channel         VARCHAR(4)   NOT NULL CHECK (channel IN ('NEFT','RTGS')),
    status          VARCHAR(12)  NOT NULL DEFAULT 'OPEN'
                    CHECK (status IN ('OPEN','PROCESSING','SETTLED','FAILED')),
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    started_at      TIMESTAMPTZ,
    settled_at      TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS transfers (
    transfer_id     BIGSERIAL PRIMARY KEY,
    utr             VARCHAR(22)  NOT NULL UNIQUE,      -- unique transaction reference
    channel         VARCHAR(4)   NOT NULL CHECK (channel IN ('NEFT','RTGS')),
    debit_account   BIGINT       NOT NULL REFERENCES accounts(account_id),
    credit_account  BIGINT       NOT NULL REFERENCES accounts(account_id),
    amount          NUMERIC(18,2) NOT NULL CHECK (amount > 0),
    status          VARCHAR(10)  NOT NULL DEFAULT 'PENDING'
                    CHECK (status IN ('PENDING','QUEUED','SETTLED','FAILED','RETURNED')),
    failure_reason  VARCHAR(100),
    batch_id        BIGINT       REFERENCES settlement_batches(batch_id),
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    settled_at      TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS ix_transfers_status_created ON transfers (status, created_at);
CREATE INDEX IF NOT EXISTS ix_transfers_batch ON transfers (batch_id);

-- Double-entry ledger: every settled transfer writes one DEBIT and one CREDIT.
CREATE TABLE IF NOT EXISTS ledger_entries (
    entry_id        BIGSERIAL PRIMARY KEY,
    transfer_id     BIGINT       NOT NULL REFERENCES transfers(transfer_id),
    account_id      BIGINT       NOT NULL REFERENCES accounts(account_id),
    direction       CHAR(1)      NOT NULL CHECK (direction IN ('D','C')),
    amount          NUMERIC(18,2) NOT NULL CHECK (amount > 0),
    posted_at       TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_ledger_transfer ON ledger_entries (transfer_id);

-- Incidents raised by the health checks (ITIL-style record).
CREATE TABLE IF NOT EXISTS ops_incidents (
    incident_id     BIGSERIAL PRIMARY KEY,
    check_name      VARCHAR(50)  NOT NULL,
    priority        CHAR(2)      NOT NULL CHECK (priority IN ('P1','P2','P3','P4')),
    impact          SMALLINT     NOT NULL CHECK (impact BETWEEN 1 AND 3),
    urgency         SMALLINT     NOT NULL CHECK (urgency BETWEEN 1 AND 3),
    summary         TEXT         NOT NULL,
    details         JSONB        NOT NULL DEFAULT '{}'::jsonb,
    status          VARCHAR(10)  NOT NULL DEFAULT 'OPEN'
                    CHECK (status IN ('OPEN','RESOLVED')),
    opened_at       TIMESTAMPTZ  NOT NULL DEFAULT now(),
    resolved_at     TIMESTAMPTZ
);

-- Only one open incident per check at a time (avoids alert storms).
CREATE UNIQUE INDEX IF NOT EXISTS ux_open_incident_per_check
    ON ops_incidents (check_name) WHERE status = 'OPEN';
