-- 007: allow jobs read from Pinpoint and Oracle career pages.
ALTER TABLE jobs DROP CONSTRAINT IF EXISTS jobs_ats_type_check;
ALTER TABLE jobs ADD CONSTRAINT jobs_ats_type_check
    CHECK (ats_type IS NULL OR ats_type IN (
        'greenhouse', 'lever', 'ashby', 'workday', 'smartrecruiters',
        'rippling', 'recruitee', 'personio', 'workable', 'teamtailor',
        'pinpoint', 'oracle', 'unknown'
    ));
