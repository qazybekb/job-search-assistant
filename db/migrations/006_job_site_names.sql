-- 006: name the job site (indeed, ...) as the platform of jobs that were found
-- on one, instead of leaving it empty ("unknown" in the dashboard).
UPDATE applications a
SET platform = j.source
FROM jobs j
WHERE j.id = a.job_id AND a.platform IS NULL AND j.ats_type IS NULL AND j.source IS NOT NULL;
