import { Pool, QueryResultRow } from "pg";
import { ApplicationFilters, FacetCounts } from "./types";

const pool = new Pool({
  connectionString: process.env.DATABASE_URL,
  max: 10,
});

async function query<T extends QueryResultRow = Record<string, unknown>>(
  text: string,
  params?: unknown[]
): Promise<T[]> {
  const { rows } = await pool.query<T>(text, params);
  return rows;
}

async function queryOne<T extends QueryResultRow = Record<string, unknown>>(
  text: string,
  params?: unknown[]
): Promise<T | null> {
  const rows = await query<T>(text, params);
  return rows[0] ?? null;
}

// ----- Stats -----

export async function getStats(): Promise<Record<string, number>> {
  const rows = await query<{ status: string; cnt: string }>(
    "SELECT status, COUNT(*) AS cnt FROM applications GROUP BY status"
  );
  return Object.fromEntries(rows.map((r) => [r.status, Number(r.cnt)]));
}

// ----- Applications -----

export interface Application {
  id: number;
  job_id: number;
  resume_variant: string;
  cover_letter: string | null;
  screening_answers: Record<string, unknown>;
  status: string;
  queued_at: string;
  approved_at: string | null;
  applied_at: string | null;
  response_at: string | null;
  platform: string | null;
  classify_confidence: number | null;
  jd_resume_similarity: number | null;
  composite_score: number | null;
  skills_matched: string[] | null;
  skills_missing: string[] | null;
  notes: string | null;
  salary_range: string | null;
  is_remote: boolean;
  title: string;
  company: string;
  url: string;
  location: string | null;
}

// ----- Where-clause builder (cross-faceting) -----

function buildWhereClause(
  filters: ApplicationFilters,
  exclude?: "status" | "variant" | "platform" | "company"
): { clause: string; params: unknown[] } {
  const parts: string[] = ["1=1"];
  const params: unknown[] = [];
  let idx = 1;

  if (exclude !== "status" && filters.statuses?.length) {
    parts.push(`a.status = ANY($${idx++})`);
    params.push(filters.statuses);
  }
  if (exclude !== "variant" && filters.variants?.length) {
    parts.push(`a.resume_variant = ANY($${idx++})`);
    params.push(filters.variants);
  }
  if (exclude !== "platform" && filters.platforms?.length) {
    parts.push(`a.platform = ANY($${idx++})`);
    params.push(filters.platforms);
  }
  if (exclude !== "company" && filters.companies?.length) {
    parts.push(`j.company = ANY($${idx++})`);
    params.push(filters.companies);
  }
  if (filters.dateFrom) {
    parts.push(`a.queued_at >= $${idx++}`);
    params.push(filters.dateFrom);
  }
  if (filters.dateTo) {
    parts.push(`a.queued_at <= $${idx++}`);
    params.push(filters.dateTo);
  }
  if (filters.search) {
    parts.push(`(j.company ILIKE $${idx} OR j.title ILIKE $${idx})`);
    params.push(`%${filters.search}%`);
    idx++;
  }
  return { clause: parts.join(" AND "), params };
}

// ----- Facet counts (cross-faceted, single UNION ALL query) -----

interface FacetDimension {
  name: string;
  column: string;
  exclude: "status" | "variant" | "platform" | "company";
}

const FACET_DIMENSIONS: FacetDimension[] = [
  { name: "statuses", column: "a.status", exclude: "status" },
  { name: "variants", column: "a.resume_variant", exclude: "variant" },
  { name: "platforms", column: "COALESCE(a.platform, 'unknown')", exclude: "platform" },
  { name: "companies", column: "j.company", exclude: "company" },
];

export async function getFacetCounts(
  filters: ApplicationFilters
): Promise<FacetCounts> {
  const base = `FROM applications a JOIN jobs j ON a.job_id = j.id`;
  const allParams: unknown[] = [];
  const subSelects: string[] = [];
  let offset = 0;

  // Build one sub-select per facet dimension
  for (const dim of FACET_DIMENSIONS) {
    const { clause, params } = buildWhereClause(filters, dim.exclude);
    // Renumber $N parameters with accumulating offset
    const renumbered = clause.replace(/\$(\d+)/g, (_, n) => `$${Number(n) + offset}`);
    subSelects.push(
      `SELECT '${dim.name}' AS facet, ${dim.column} AS val, COUNT(*) AS cnt ${base} WHERE ${renumbered} GROUP BY ${dim.column}`
    );
    allParams.push(...params);
    offset += params.length;
  }

  // Add total sub-select
  const totalWhere = buildWhereClause(filters);
  const totalRenumbered = totalWhere.clause.replace(/\$(\d+)/g, (_, n) => `$${Number(n) + offset}`);
  subSelects.push(
    `SELECT 'total' AS facet, '_total_' AS val, COUNT(*) AS cnt ${base} WHERE ${totalRenumbered}`
  );
  allParams.push(...totalWhere.params);

  const sql = subSelects.join("\nUNION ALL\n");
  const rows = await query<{ facet: string; val: string; cnt: string }>(sql, allParams);

  // Parse rows into FacetCounts object
  const result: FacetCounts = {
    statuses: {},
    variants: {},
    platforms: {},
    companies: {},
    total: 0,
  };

  for (const row of rows) {
    if (row.facet === "total") {
      result.total = Number(row.cnt);
    } else {
      const bucket = result[row.facet as keyof Omit<FacetCounts, "total">];
      if (bucket) {
        bucket[row.val] = Number(row.cnt);
      }
    }
  }

  return result;
}

// ----- Applications -----

const sortMap: Record<string, string> = {
  company_asc: "j.company ASC",
  company_desc: "j.company DESC",
  queued_newest: "a.queued_at DESC",
  queued_oldest: "a.queued_at ASC",
  score_desc: "COALESCE(jm.composite_score, a.composite_score, 0) DESC",
  score_asc: "COALESCE(jm.composite_score, a.composite_score, 0) ASC",
};

export async function getApplications(
  filters?: ApplicationFilters
): Promise<Application[]> {
  const f = filters ?? {};
  const { clause, params } = buildWhereClause(f);

  const orderBy = sortMap[f.sort ?? ""] ?? sortMap.queued_newest;
  const limit = f.limit ?? 50;
  const page = f.page ?? 1;
  const offset = (page - 1) * limit;

  let idx = params.length + 1;
  const sql = `
    SELECT a.*, j.title, j.company, j.url, j.location, j.salary_range, j.is_remote,
           COALESCE(jm.composite_score, a.composite_score) AS composite_score,
           jm.skills_matched, jm.skills_missing
    FROM applications a
    JOIN jobs j ON a.job_id = j.id
    LEFT JOIN job_matches jm ON a.job_id = jm.job_id
    WHERE ${clause}
    ORDER BY ${orderBy}
    LIMIT $${idx} OFFSET $${idx + 1}
  `;
  params.push(limit, offset);

  return query<Application>(sql, params);
}

export async function updateApplicationStatus(
  appId: number,
  status: string
): Promise<void> {
  // The database sets approved_at, applied_at and response_at, and logs the
  // change in application_events (migration 002). A reason written by the
  // pipeline (for example why a job was held) no longer applies.
  await query("UPDATE applications SET status = $1, status_reason = NULL WHERE id = $2", [
    status,
    appId,
  ]);
}

// ----- Charts data -----

export async function getDailyApplications(): Promise<
  { date: string; count: number }[]
> {
  const rows = await query<{ date: string; count: string }>(`
    SELECT DATE(queued_at) as date, COUNT(*) as count
    FROM applications
    WHERE queued_at >= NOW() - INTERVAL '30 days'
    GROUP BY DATE(queued_at)
    ORDER BY date
  `);
  return rows.map((r) => ({ date: r.date, count: Number(r.count) }));
}

// ----- Pipeline Runs -----

export interface PipelineRun {
  id: number;
  started_at: string;
  completed_at: string | null;
  status: string;
  jobs_scraped: number;
  jobs_filtered: number;
  jobs_matched: number;
  jobs_queued: number;
  jobs_skipped: number;
  jobs_failed: number;
  jobs_held: number | null;
  jobs_retry: number | null;
  boards_failed: number | null;
  error_message: string | null;
  duration_seconds: number | null;
}

export async function getPipelineRuns(): Promise<PipelineRun[]> {
  return query<PipelineRun>(
    "SELECT * FROM pipeline_runs ORDER BY started_at DESC LIMIT 20"
  );
}

// ----- Jobs to Apply -----

export interface JobToApply {
  job_id: number;
  title: string;
  company: string;
  url: string;
  location: string | null;
  salary_range: string | null;
  is_remote: boolean;
  resume_variant: string;
  composite_score: number;
  skills_matched: string[] | null;
  skills_missing: string[] | null;
  status: string | null;
  status_reason: string | null;
  flags: string[] | null;
  application_id: number | null;
  platform: string | null;
  scraped_at: string | null;
}

// Statuses shown on the "Jobs to Apply" page. Closed outcomes (rejected,
// withdrawn, no_response) live on the applications page.
const TO_APPLY_STATUSES = [
  "new",
  "held",
  "interested",
  "not_interested",
  "applying",
  "needs_you",
  "apply_failed",
  "applied",
  "interview",
  "offer",
];
const TO_APPLY_LIMIT = 2000;

export async function getJobsToApply(): Promise<JobToApply[]> {
  // Every scored job is listed, including held ones with their reason, so
  // nothing the pipeline found is hidden (finding A2).
  return query<JobToApply>(
    `
    SELECT j.id AS job_id, j.title, j.company, j.url, j.location,
           j.salary_range, j.is_remote, COALESCE(j.ats_type, j.source) AS platform, j.scraped_at,
           jm.resume_variant, jm.composite_score, jm.skills_matched,
           jm.skills_missing, jm.flags,
           a.status, a.status_reason, a.id AS application_id
    FROM job_matches jm
    JOIN jobs j ON jm.job_id = j.id
    LEFT JOIN applications a ON j.id = a.job_id
    WHERE jm.composite_score IS NOT NULL
      AND (a.id IS NULL OR a.status = ANY($1::text[]))
    -- The shortlist (status new) first, so the row limit never cuts it off.
    ORDER BY CASE WHEN a.status = 'new' THEN 0 ELSE 1 END,
             jm.composite_score DESC, j.scraped_at DESC
    LIMIT $2
  `,
    [TO_APPLY_STATUSES, TO_APPLY_LIMIT]
  );
}

export async function upsertApplicationStatus(
  jobId: number,
  resumeVariant: string,
  status: string
): Promise<void> {
  await query(
    `INSERT INTO applications (job_id, resume_variant, status)
     VALUES ($1, $2, $3)
     ON CONFLICT (job_id) DO UPDATE SET status = $3, status_reason = NULL`,
    [jobId, resumeVariant, status]
  );
}

export async function recordFeedback(
  appId: number,
  signal: string
): Promise<void> {
  if (signal !== "interested" && signal !== "not_interested") return;
  const row = await queryOne<{
    job_id: number;
    composite_score: number | null;
    resume_variant: string | null;
  }>(
    `SELECT a.job_id, jm.composite_score, jm.resume_variant
     FROM applications a
     LEFT JOIN job_matches jm ON a.job_id = jm.job_id
     WHERE a.id = $1`,
    [appId]
  );
  if (!row || row.composite_score == null) return;
  await query(
    `INSERT INTO score_calibrations (signal, composite_score, resume_variant)
     VALUES ($1, $2, $3)`,
    [signal, row.composite_score, row.resume_variant]
  );
}

export async function recordFeedbackByJobId(
  jobId: number,
  signal: string
): Promise<void> {
  if (signal !== "interested" && signal !== "not_interested") return;
  const row = await queryOne<{
    composite_score: number | null;
    resume_variant: string | null;
  }>(
    `SELECT composite_score, resume_variant FROM job_matches WHERE job_id = $1`,
    [jobId]
  );
  if (!row || row.composite_score == null) return;
  await query(
    `INSERT INTO score_calibrations (signal, composite_score, resume_variant)
     VALUES ($1, $2, $3)`,
    [signal, row.composite_score, row.resume_variant]
  );
}

// ----- Filter options -----

export async function getDistinctVariants(): Promise<string[]> {
  const rows = await query<{ resume_variant: string }>(
    "SELECT DISTINCT resume_variant FROM applications ORDER BY resume_variant"
  );
  return rows.map((r) => r.resume_variant);
}

export async function getDistinctPlatforms(): Promise<string[]> {
  const rows = await query<{ platform: string }>(
    "SELECT DISTINCT platform FROM applications WHERE platform IS NOT NULL ORDER BY platform"
  );
  return rows.map((r) => r.platform);
}

// ----- Analytics -----

export interface ConversionFunnel {
  queued: number;
  applied: number;
  interview: number;
  offer: number;
}

export async function getConversionFunnel(): Promise<ConversionFunnel> {
  const row = await queryOne<{
    queued: string;
    applied: string;
    interview: string;
    offer: string;
  }>(`
    SELECT
      COUNT(*) AS queued,
      SUM(CASE WHEN status IN ('applied','interview','offer') THEN 1 ELSE 0 END) AS applied,
      SUM(CASE WHEN status IN ('interview','offer') THEN 1 ELSE 0 END) AS interview,
      SUM(CASE WHEN status = 'offer' THEN 1 ELSE 0 END) AS offer
    FROM applications
  `);
  return {
    queued: Number(row?.queued ?? 0),
    applied: Number(row?.applied ?? 0),
    interview: Number(row?.interview ?? 0),
    offer: Number(row?.offer ?? 0),
  };
}

export interface VariantPerformanceRow {
  variant: string;
  total: number;
  applied: number;
  interview: number;
  offer: number;
  apply_rate: number;
  interview_rate: number;
  avg_score: number | null;
}

export async function getVariantPerformance(): Promise<VariantPerformanceRow[]> {
  const rows = await query<{
    variant: string;
    total: string;
    applied: string;
    interview: string;
    offer: string;
    avg_score: string | null;
  }>(`
    SELECT
      a.resume_variant AS variant,
      COUNT(*) AS total,
      SUM(CASE WHEN a.status IN ('applied','interview','offer') THEN 1 ELSE 0 END) AS applied,
      SUM(CASE WHEN a.status IN ('interview','offer') THEN 1 ELSE 0 END) AS interview,
      SUM(CASE WHEN a.status = 'offer' THEN 1 ELSE 0 END) AS offer,
      AVG(COALESCE(jm.composite_score, a.composite_score)) AS avg_score
    FROM applications a
    LEFT JOIN job_matches jm ON a.job_id = jm.job_id
    GROUP BY a.resume_variant
    ORDER BY COUNT(*) DESC
  `);
  return rows.map((r) => {
    const total = Number(r.total);
    const applied = Number(r.applied);
    return {
      variant: r.variant,
      total,
      applied,
      interview: Number(r.interview),
      offer: Number(r.offer),
      apply_rate: total > 0 ? applied / total : 0,
      interview_rate: applied > 0 ? Number(r.interview) / applied : 0,
      avg_score: r.avg_score != null ? Number(r.avg_score) : null,
    };
  });
}

export interface ScoreBandRow {
  band: string;
  total: number;
  applied: number;
  interview: number;
}

export async function getScoreBandAnalysis(): Promise<ScoreBandRow[]> {
  const rows = await query<{
    band: string;
    total: string;
    applied: string;
    interview: string;
  }>(`
    SELECT
      CASE
        WHEN COALESCE(jm.composite_score, a.composite_score) >= 0.9 THEN '0.9-1.0'
        WHEN COALESCE(jm.composite_score, a.composite_score) >= 0.8 THEN '0.8-0.9'
        WHEN COALESCE(jm.composite_score, a.composite_score) >= 0.7 THEN '0.7-0.8'
        WHEN COALESCE(jm.composite_score, a.composite_score) >= 0.6 THEN '0.6-0.7'
        ELSE '<0.6'
      END AS band,
      COUNT(*) AS total,
      SUM(CASE WHEN a.status IN ('applied','interview','offer') THEN 1 ELSE 0 END) AS applied,
      SUM(CASE WHEN a.status IN ('interview','offer') THEN 1 ELSE 0 END) AS interview
    FROM applications a
    LEFT JOIN job_matches jm ON a.job_id = jm.job_id
    WHERE COALESCE(jm.composite_score, a.composite_score) IS NOT NULL
    GROUP BY band
    ORDER BY band DESC
  `);
  return rows.map((r) => ({
    band: r.band,
    total: Number(r.total),
    applied: Number(r.applied),
    interview: Number(r.interview),
  }));
}

export interface AtsPerformanceRow {
  platform: string;
  total: number;
  applied: number;
  success_rate: number;
  interview: number;
}

export async function getAtsPerformance(): Promise<AtsPerformanceRow[]> {
  const rows = await query<{
    platform: string;
    total: string;
    applied: string;
    interview: string;
  }>(`
    SELECT
      COALESCE(a.platform, 'unknown') AS platform,
      COUNT(*) AS total,
      SUM(CASE WHEN a.status IN ('applied','interview','offer') THEN 1 ELSE 0 END) AS applied,
      SUM(CASE WHEN a.status IN ('interview','offer') THEN 1 ELSE 0 END) AS interview
    FROM applications a
    GROUP BY COALESCE(a.platform, 'unknown')
    ORDER BY COUNT(*) DESC
  `);
  return rows.map((r) => {
    const total = Number(r.total);
    const applied = Number(r.applied);
    return {
      platform: r.platform,
      total,
      applied,
      success_rate: total > 0 ? applied / total : 0,
      interview: Number(r.interview),
    };
  });
}

export interface MissingSkillRow {
  skill: string;
  count: number;
}

export async function getTopMissingSkills(
  limit = 15
): Promise<MissingSkillRow[]> {
  const rows = await query<{ skill: string; cnt: string }>(
    `SELECT skill, COUNT(*) AS cnt
     FROM (
       SELECT jsonb_array_elements_text(jm.skills_missing) AS skill
       FROM job_matches jm
       WHERE jm.skills_missing IS NOT NULL
         AND jsonb_array_length(jm.skills_missing) > 0
     ) sub
     GROUP BY skill
     ORDER BY cnt DESC
     LIMIT $1`,
    [limit]
  );
  return rows.map((r) => ({ skill: r.skill, count: Number(r.cnt) }));
}

// ----- Time-Series Analytics -----

export interface ConversionTimeSeriesRow {
  date: string;
  applied: number;
  interview: number;
  offer: number;
}

export async function getConversionTimeSeries(
  days = 30
): Promise<ConversionTimeSeriesRow[]> {
  const rows = await query<{
    date: string;
    applied: string;
    interview: string;
    offer: string;
  }>(
    `SELECT
       d.date::text AS date,
       COALESCE(SUM(CASE WHEN a.status IN ('applied','interview','offer') THEN 1 ELSE 0 END), 0) AS applied,
       COALESCE(SUM(CASE WHEN a.status IN ('interview','offer') THEN 1 ELSE 0 END), 0) AS interview,
       COALESCE(SUM(CASE WHEN a.status = 'offer' THEN 1 ELSE 0 END), 0) AS offer
     FROM generate_series(
       (NOW() - ($1::int * INTERVAL '1 day'))::date,
       NOW()::date,
       '1 day'
     ) AS d(date)
     LEFT JOIN applications a ON DATE(a.queued_at) = d.date
     GROUP BY d.date
     ORDER BY d.date`,
    [days]
  );
  return rows.map((r) => ({
    date: r.date,
    applied: Number(r.applied),
    interview: Number(r.interview),
    offer: Number(r.offer),
  }));
}

export interface WeeklyMetricsRow {
  week: string;
  total: number;
  applied: number;
  apply_rate: number;
  avg_score: number | null;
}

export async function getWeeklyMetrics(
  weeks = 12
): Promise<WeeklyMetricsRow[]> {
  const rows = await query<{
    week: string;
    total: string;
    applied: string;
    avg_score: string | null;
  }>(
    `SELECT
       TO_CHAR(DATE_TRUNC('week', a.queued_at), 'YYYY-MM-DD') AS week,
       COUNT(*) AS total,
       SUM(CASE WHEN a.status IN ('applied','interview','offer') THEN 1 ELSE 0 END) AS applied,
       AVG(COALESCE(jm.composite_score, a.composite_score)) AS avg_score
     FROM applications a
     LEFT JOIN job_matches jm ON a.job_id = jm.job_id
     WHERE a.queued_at >= NOW() - ($1::int * INTERVAL '1 week')
     GROUP BY DATE_TRUNC('week', a.queued_at)
     ORDER BY week`,
    [weeks]
  );
  return rows.map((r) => {
    const total = Number(r.total);
    const applied = Number(r.applied);
    return {
      week: r.week,
      total,
      applied,
      apply_rate: total > 0 ? applied / total : 0,
      avg_score: r.avg_score != null ? Number(r.avg_score) : null,
    };
  });
}

// ----- Feedback Calibrations -----

export interface FeedbackCalibration {
  signal: string;
  count: number;
  avg_score: number;
}

export async function getFeedbackCalibrations(): Promise<FeedbackCalibration[]> {
  const rows = await query<{
    signal: string;
    count: string;
    avg_score: string;
  }>(
    `SELECT signal, COUNT(*) AS count, AVG(composite_score) AS avg_score
     FROM score_calibrations
     GROUP BY signal`
  );
  return rows.map((r) => ({
    signal: r.signal,
    count: Number(r.count),
    avg_score: Number(r.avg_score),
  }));
}

// ----- Resume files -----

export async function getResumeFile(
  variant: string
): Promise<{ filename: string; content: Buffer } | null> {
  const row = await queryOne<{ filename: string; content: Buffer }>(
    "SELECT filename, content FROM resume_files WHERE variant = $1",
    [variant]
  );
  if (!row) return null;
  return { filename: row.filename, content: row.content };
}
