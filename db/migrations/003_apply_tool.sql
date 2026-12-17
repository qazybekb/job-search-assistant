-- 003: columns for the apply tool (`python -m agent.apply`).
--
-- `apply next` reserves an 'interested' application by setting it to
-- 'applying' with reserved_at/reserved_by, so two runs never take the same
-- job. `apply record` stores the result and where the proof was saved: a
-- private JSON file with the exact answers sent and the confirmation page's
-- text and address (Claude in Chrome cannot save screenshots to disk).
ALTER TABLE applications ADD COLUMN IF NOT EXISTS reserved_at TIMESTAMPTZ;
ALTER TABLE applications ADD COLUMN IF NOT EXISTS reserved_by TEXT;
ALTER TABLE applications ADD COLUMN IF NOT EXISTS proof_path TEXT;
ALTER TABLE applications ADD COLUMN IF NOT EXISTS apply_attempts INTEGER DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_applications_interested
    ON applications(approved_at) WHERE status = 'interested';
