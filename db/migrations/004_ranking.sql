-- 004: labels for measuring the ranking, and the language-model judge.
--
-- job_labels holds the user's yes/no answer to "would you apply?" for a job
-- (scripts/label_jobs.py). scripts/evaluate_ranking.py compares rankings
-- against them. Labels are never deleted by cleanup.
CREATE TABLE IF NOT EXISTS job_labels (
    job_id INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    would_apply BOOLEAN NOT NULL,
    note TEXT,
    labelled_at TIMESTAMPTZ DEFAULT NOW()
);

-- Which ranker produced composite_score ('embedding' or 'judge'), and the
-- judge's validated verdict: fit, decision, best resume, reasons, concerns.
ALTER TABLE job_matches ADD COLUMN IF NOT EXISTS ranker TEXT DEFAULT 'embedding';
ALTER TABLE job_matches ADD COLUMN IF NOT EXISTS judge JSONB;
