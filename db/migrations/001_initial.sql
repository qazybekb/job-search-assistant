-- 001: schema as of commit 80d3df1. Every statement is idempotent so this
-- applies cleanly to databases created before numbered migrations existed.

-- Jobs discovered from scraping
CREATE TABLE IF NOT EXISTS jobs (
    id SERIAL PRIMARY KEY,
    title TEXT NOT NULL,
    company TEXT NOT NULL,
    location TEXT,
    url TEXT UNIQUE NOT NULL,
    description TEXT,
    salary_range TEXT,
    source TEXT,                           -- indeed, glassdoor, google, greenhouse_direct, lever_direct
    ats_type TEXT
        CHECK(ats_type IS NULL OR ats_type IN (
            'greenhouse', 'lever', 'ashby', 'workday', 'smartrecruiters',
            'rippling', 'recruitee', 'personio', 'unknown'
        )),                                -- ATS platform identifier
    ats_org TEXT,                          -- greenhouse board token OR lever company slug
    posting_id TEXT,                       -- ATS-specific job/posting ID
    career_page_url TEXT,                  -- resolved URL after following redirects
    is_remote BOOLEAN DEFAULT FALSE,
    scraped_at TIMESTAMPTZ DEFAULT NOW()
);

-- Dedup by ATS identifiers (only when posting_id is known)
CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_ats_dedup
    ON jobs(ats_type, ats_org, posting_id)
    WHERE posting_id IS NOT NULL;

-- Variant selection results (one row per job — which variant was picked)
-- NOTE: resume_variant CHECK constraint is managed by migration in database.py
CREATE TABLE IF NOT EXISTS job_matches (
    id SERIAL PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    resume_variant TEXT NOT NULL,
    match_score REAL NOT NULL DEFAULT 0,   -- bi-encoder JD-resume similarity
    secondary_variant TEXT,                -- second-best variant from DeepSeek
    reasoning TEXT,
    scored_at TIMESTAMPTZ DEFAULT NOW()
);

-- Applications (manual tracking only)
-- Idempotency: one application per job (UNIQUE on job_id)
-- NOTE: resume_variant CHECK constraint is managed by migration in database.py
CREATE TABLE IF NOT EXISTS applications (
    id SERIAL PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    resume_variant TEXT NOT NULL,
    cover_letter TEXT,
    screening_answers JSONB DEFAULT '{}',
    status TEXT DEFAULT 'new'
        CHECK(status IN (
            'new',
            'interested',
            'not_interested',
            'applied',
            'interview',
            'offer',
            'rejected',
            'withdrawn',
            'no_response'
        )),
    -- Timestamps
    queued_at TIMESTAMPTZ DEFAULT NOW(),   -- when pipeline first processed it
    approved_at TIMESTAMPTZ,              -- when you approved in dashboard
    applied_at TIMESTAMPTZ,               -- when successfully submitted
    response_at TIMESTAMPTZ,              -- when company responded
    platform TEXT,                         -- greenhouse, lever, etc.
    notes TEXT,
    -- Idempotency: one application per job
    UNIQUE(job_id)
);

-- Jobs rejected by classifier (prevents re-evaluation on next scrape)
CREATE TABLE IF NOT EXISTS rejected_jobs (
    id SERIAL PRIMARY KEY,
    url TEXT UNIQUE NOT NULL,
    title TEXT,
    company TEXT,
    reason TEXT,
    rejected_at TIMESTAMPTZ DEFAULT NOW()
);

-- Companies to skip
CREATE TABLE IF NOT EXISTS blacklist (
    id SERIAL PRIMARY KEY,
    company TEXT NOT NULL,
    reason TEXT
);

-- Pipeline run history (observability)
CREATE TABLE IF NOT EXISTS pipeline_runs (
    id SERIAL PRIMARY KEY,
    started_at TIMESTAMPTZ DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    status TEXT DEFAULT 'running'
        CHECK(status IN ('running', 'completed', 'failed')),
    jobs_scraped INTEGER DEFAULT 0,
    jobs_filtered INTEGER DEFAULT 0,
    jobs_matched INTEGER DEFAULT 0,
    jobs_queued INTEGER DEFAULT 0,
    jobs_skipped INTEGER DEFAULT 0,
    jobs_failed INTEGER DEFAULT 0,
    error_message TEXT,
    duration_seconds REAL
);

-- Scrape board freshness tracking (incremental scraping)
CREATE TABLE IF NOT EXISTS scrape_boards (
    id SERIAL PRIMARY KEY,
    ats_type TEXT NOT NULL,
    board_identifier TEXT NOT NULL,
    last_scraped_at TIMESTAMPTZ DEFAULT NOW(),
    jobs_found INTEGER DEFAULT 0,
    jobs_relevant INTEGER DEFAULT 0,
    duration_ms INTEGER DEFAULT 0,
    UNIQUE(ats_type, board_identifier)
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_jobs_company ON jobs(company);
CREATE INDEX IF NOT EXISTS idx_jobs_ats ON jobs(ats_type);
CREATE INDEX IF NOT EXISTS idx_jobs_scraped ON jobs(scraped_at);
CREATE INDEX IF NOT EXISTS idx_applications_status ON applications(status);
CREATE INDEX IF NOT EXISTS idx_applications_date ON applications(applied_at);
CREATE INDEX IF NOT EXISTS idx_applications_queued ON applications(queued_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_matches_job ON job_matches(job_id);

-- Backwards-compatible migrations for existing databases
ALTER TABLE applications ADD COLUMN IF NOT EXISTS classify_confidence REAL;
ALTER TABLE applications ADD COLUMN IF NOT EXISTS jd_resume_similarity REAL;
ALTER TABLE applications ADD COLUMN IF NOT EXISTS composite_score REAL;

-- Composite scoring columns on job_matches
ALTER TABLE job_matches ADD COLUMN IF NOT EXISTS composite_score REAL;
ALTER TABLE job_matches ADD COLUMN IF NOT EXISTS cross_encoder_score REAL;
ALTER TABLE job_matches ADD COLUMN IF NOT EXISTS skills_coverage REAL;
ALTER TABLE job_matches ADD COLUMN IF NOT EXISTS title_relevance REAL;
ALTER TABLE job_matches ADD COLUMN IF NOT EXISTS location_score REAL;
ALTER TABLE job_matches ADD COLUMN IF NOT EXISTS skills_matched JSONB DEFAULT '[]';
ALTER TABLE job_matches ADD COLUMN IF NOT EXISTS skills_missing JSONB DEFAULT '[]';

-- Feedback calibration signals
CREATE TABLE IF NOT EXISTS score_calibrations (
    id SERIAL PRIMARY KEY,
    signal TEXT NOT NULL CHECK(signal IN ('interested', 'not_interested')),
    composite_score REAL NOT NULL,
    resume_variant TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_calibrations_signal ON score_calibrations(signal);
