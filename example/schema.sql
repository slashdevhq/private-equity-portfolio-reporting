-- Amounts are whole hundredths (cents), so adding them up never loses a cent.

CREATE TABLE companies (
    company_id  TEXT PRIMARY KEY,
    units       INTEGER NOT NULL CHECK (units IN (1, 1000, 1000000))
);

CREATE TABLE mapping (
    company_id   TEXT NOT NULL REFERENCES companies,
    account      TEXT NOT NULL CHECK (account <> ''),
    account_name TEXT NOT NULL,
    goes_to      TEXT NOT NULL CHECK (goes_to IN (
                     'revenue', 'cost_of_sales', 'operating_costs', 'cash', 'headcount',
                     'reported_ebitda', 'stated_revenue', 'stated_gross_margin', 'left_out')),
    flip         TEXT NOT NULL CHECK (flip IN ('yes', 'no')),
    first_month  TEXT NOT NULL,          -- blank: from the start
    last_month   TEXT NOT NULL,          -- blank: still in use
    reason       TEXT NOT NULL,
    PRIMARY KEY (company_id, account, account_name),
    CHECK (goes_to <> 'left_out' OR reason <> '')
);

CREATE TABLE files (
    file_id    INTEGER PRIMARY KEY,
    company_id TEXT NOT NULL REFERENCES companies,
    path       TEXT NOT NULL,
    received   TEXT NOT NULL
);

-- One row per amount, exactly where it was found. raw is the text as the company wrote it.
CREATE TABLE amounts (
    file_id      INTEGER NOT NULL REFERENCES files,
    month        TEXT NOT NULL,
    period_end   TEXT NOT NULL,
    line         INTEGER NOT NULL,
    column_name  TEXT NOT NULL,
    account      TEXT NOT NULL,
    account_name TEXT NOT NULL,
    raw          TEXT NOT NULL,
    amount       INTEGER NOT NULL,
    PRIMARY KEY (file_id, month, account, account_name)
);

-- Months a file lists but leaves blank.
CREATE TABLE blank_months (
    file_id INTEGER NOT NULL REFERENCES files,
    month   TEXT NOT NULL,
    PRIMARY KEY (file_id, month)
);

-- Each time a company sent a month. The newest file replaces the whole month.
-- A blank month counts too if an earlier file had amounts for it, so old numbers never stay by accident.
CREATE VIEW versions AS
SELECT company_id, month, file_id, received,
       ROW_NUMBER() OVER (PARTITION BY company_id, month ORDER BY received) AS version,
       ROW_NUMBER() OVER (PARTITION BY company_id, month ORDER BY received DESC) = 1 AS is_latest
FROM (SELECT f.company_id, a.month, f.file_id, f.received FROM amounts a JOIN files f USING (file_id)
      UNION
      SELECT f.company_id, b.month, f.file_id, f.received FROM blank_months b JOIN files f USING (file_id)
      WHERE EXISTS (SELECT 1 FROM amounts a JOIN files older USING (file_id)
                    WHERE older.company_id = f.company_id AND a.month = b.month AND older.received < f.received));

-- Every amount with its place in the report. goes_to is empty when nobody has mapped the account.
CREATE VIEW placed AS
SELECT v.company_id, v.month, v.version, v.is_latest, v.received, f.path,
       a.period_end, a.line, a.column_name, a.account, a.account_name, a.raw, m.goes_to, m.reason, m.flip,
       a.amount * CASE WHEN m.flip = 'yes' THEN -1 ELSE 1 END
                * CASE WHEN m.goes_to = 'headcount' THEN 1 ELSE c.units END AS value
FROM versions v
JOIN files f USING (file_id)
JOIN companies c ON c.company_id = v.company_id
JOIN amounts a ON a.file_id = v.file_id AND a.month = v.month
LEFT JOIN mapping m ON m.company_id = v.company_id
                   AND m.account = a.account AND m.account_name = a.account_name
                   AND (m.first_month = '' OR m.first_month <= v.month)
                   AND (m.last_month = '' OR m.last_month >= v.month);

-- Mapped accounts that have no amount in a month the company did send.
CREATE VIEW absent AS
SELECT v.company_id, v.month, f.path, m.account, m.account_name, m.goes_to
FROM versions v
JOIN files f USING (file_id)
JOIN mapping m ON m.company_id = v.company_id
              AND (m.first_month = '' OR m.first_month <= v.month)
              AND (m.last_month = '' OR m.last_month >= v.month)
WHERE v.is_latest AND m.goes_to <> 'left_out'
  AND NOT EXISTS (SELECT 1 FROM amounts a WHERE a.file_id = v.file_id AND a.month = v.month
                  AND a.account = m.account AND a.account_name = m.account_name);

-- Amounts that changed between one version of a month and the next.
CREATE VIEW changes AS
SELECT new.company_id, new.month, new.version, new.received, new.account, new.account_name, new.goes_to,
       old.value AS was, new.value AS now,
       old.path AS was_path, old.line AS was_line, new.path AS now_path, new.line AS now_line
FROM placed new
LEFT JOIN placed old ON old.company_id = new.company_id AND old.month = new.month AND old.version = new.version - 1
                    AND old.account = new.account AND old.account_name = new.account_name
WHERE new.version > 1 AND old.value IS NOT new.value
UNION ALL
SELECT old.company_id, old.month, v.version, v.received, old.account, old.account_name, old.goes_to,
       old.value, NULL, old.path, old.line, f.path, NULL
FROM placed old
JOIN versions v ON v.company_id = old.company_id AND v.month = old.month AND v.version = old.version + 1
JOIN files f ON f.file_id = v.file_id
WHERE NOT EXISTS (SELECT 1 FROM amounts a WHERE a.file_id = v.file_id AND a.month = v.month
                  AND a.account = old.account AND a.account_name = old.account_name);
