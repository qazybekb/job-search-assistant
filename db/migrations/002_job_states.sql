-- 002: every scored job keeps a visible state, status dates are always set,
-- and status history is kept.

-- Application statuses. 'held' replaces silently dropping a job: the job was
-- scored but a rule (company limit, run limit, ...) kept it out of the queue,
-- and status_reason says which. Held jobs are reconsidered on every run.
-- 'applying', 'needs_you' and 'apply_failed' are used by `apply next` and
-- `apply record` (phase 2).
-- Drop whatever CHECK constraints cover the status column, whatever their names.
DO $$
DECLARE c record;
BEGIN
    FOR c IN
        SELECT con.conname
        FROM pg_constraint con
        JOIN pg_attribute att ON att.attnum = ANY(con.conkey) AND att.attrelid = con.conrelid
        WHERE con.conrelid = 'applications'::regclass
          AND con.contype = 'c'
          AND att.attname = 'status'
    LOOP
        EXECUTE format('ALTER TABLE applications DROP CONSTRAINT %I', c.conname);
    END LOOP;
END $$;
ALTER TABLE applications ADD CONSTRAINT applications_status_check CHECK (status IN (
    'new',
    'held',
    'interested',
    'not_interested',
    'applying',
    'needs_you',
    'apply_failed',
    'applied',
    'interview',
    'offer',
    'rejected',
    'withdrawn',
    'no_response'
));
ALTER TABLE applications ADD COLUMN IF NOT EXISTS status_reason TEXT;
ALTER TABLE applications ADD COLUMN IF NOT EXISTS status_changed_at TIMESTAMPTZ;

-- Status dates are set here so the worker, the web app and the apply tool
-- cannot disagree. Existing rows keep their dates; no date is invented for
-- rows that were marked applied before this migration.
CREATE OR REPLACE FUNCTION applications_set_status_dates() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.status IS NOT DISTINCT FROM OLD.status THEN
            RETURN NEW;
        END IF;
    END IF;
    NEW.status_changed_at := NOW();
    IF NEW.status = 'interested' AND NEW.approved_at IS NULL THEN
        NEW.approved_at := NOW();
    END IF;
    IF NEW.status = 'applied' AND NEW.applied_at IS NULL THEN
        NEW.applied_at := NOW();
    END IF;
    IF NEW.status IN ('interview', 'offer', 'rejected', 'no_response')
       AND NEW.response_at IS NULL THEN
        NEW.response_at := NOW();
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS applications_status_dates ON applications;
CREATE TRIGGER applications_status_dates
    BEFORE INSERT OR UPDATE OF status ON applications
    FOR EACH ROW EXECUTE FUNCTION applications_set_status_dates();

-- Every status change, so outcomes can be studied later.
CREATE TABLE IF NOT EXISTS application_events (
    id SERIAL PRIMARY KEY,
    application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    from_status TEXT,
    to_status TEXT NOT NULL,
    reason TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_application_events_app ON application_events(application_id);

CREATE OR REPLACE FUNCTION applications_log_status() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO application_events (application_id, from_status, to_status, reason)
        VALUES (NEW.id, NULL, NEW.status, NEW.status_reason);
    ELSIF NEW.status IS DISTINCT FROM OLD.status THEN
        INSERT INTO application_events (application_id, from_status, to_status, reason)
        VALUES (NEW.id, OLD.status, NEW.status, NEW.status_reason);
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS applications_status_log ON applications;
CREATE TRIGGER applications_status_log
    AFTER INSERT OR UPDATE OF status ON applications
    FOR EACH ROW EXECUTE FUNCTION applications_log_status();

-- Warnings found while checking a job, such as "no visa sponsorship".
ALTER TABLE job_matches ADD COLUMN IF NOT EXISTS flags JSONB DEFAULT '[]';

-- Board health, so dead or failing boards are visible.
ALTER TABLE scrape_boards ADD COLUMN IF NOT EXISTS last_status TEXT DEFAULT 'ok';
ALTER TABLE scrape_boards ADD COLUMN IF NOT EXISTS last_error TEXT;
ALTER TABLE scrape_boards ADD COLUMN IF NOT EXISTS consecutive_failures INTEGER DEFAULT 0;

-- Run counters for the new states.
ALTER TABLE pipeline_runs ADD COLUMN IF NOT EXISTS jobs_held INTEGER DEFAULT 0;
ALTER TABLE pipeline_runs ADD COLUMN IF NOT EXISTS jobs_retry INTEGER DEFAULT 0;
ALTER TABLE pipeline_runs ADD COLUMN IF NOT EXISTS boards_failed INTEGER DEFAULT 0;

-- Resume PDFs, copied here by the worker so the web app can serve them
-- without the files being in its image.
CREATE TABLE IF NOT EXISTS resume_files (
    variant TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    content BYTEA NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
