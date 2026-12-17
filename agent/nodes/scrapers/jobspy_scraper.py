import logging
import math

from jobspy import scrape_jobs

from config.profile import OPEN_JOB_SITES, get_profile

from ._classify import classify_and_filter

logger = logging.getLogger(__name__)


def _clean(val) -> str:
    """Convert pandas value to clean string, handling NaN/None."""
    if val is None:
        return ""
    if isinstance(val, float) and math.isnan(val):
        return ""
    return str(val)


def scrape_jobspy(
    queries: list[str], location: str, hours_old: int,
    seen_urls: set[str], blacklist: set[str],
) -> tuple[list[dict], list[dict]]:
    """Search the job sites in the profile (job_sites in search.yaml) for each query.

    Each site is searched on its own, so a site that stops with an error does
    not lose the jobs of the others. The sites in OPEN_JOB_SITES are read by
    open_sites.py instead.
    """
    profile = get_profile()
    sites = [s for s in profile.job_sites if s not in OPEN_JOB_SITES]
    us_search = profile.indeed_country.strip().lower() in {"usa", "us", "united states"}
    raw_jobs = []
    for query, site in ((q, s) for q in queries for s in sites):
        try:
            jobs_df = scrape_jobs(
                site_name=[site],
                search_term=query,
                location=location,
                results_wanted=profile.results_per_search,
                hours_old=hours_old,
                country_indeed=profile.indeed_country,
            )
            for r in jobs_df.to_dict("records"):
                lo = r.get("min_amount")
                hi = r.get("max_amount")
                lo_i = None if lo is None or (isinstance(lo, float) and math.isnan(lo)) else int(lo)
                hi_i = None if hi is None or (isinstance(hi, float) and math.isnan(hi)) else int(hi)
                # Searches in the USA show dollars as "$". Elsewhere the
                # currency code is kept, so a salary in euros is not read as
                # a US salary when scoring the location.
                currency = _clean(r.get("currency")).upper()
                if us_search or not currency or currency == "USD":
                    lo_s, hi_s = (f"${v:,}" if v else "" for v in (lo_i, hi_i))
                else:
                    lo_s, hi_s = (f"{v:,} {currency}" if v else "" for v in (lo_i, hi_i))
                if lo_i and hi_i:
                    salary = f"{lo_s} - {hi_s}"
                elif lo_i:
                    salary = f"{lo_s}+"
                else:
                    salary = ""
                raw_jobs.append({
                    "title": _clean(r.get("title")),
                    "company": _clean(r.get("company")),
                    "url": _clean(r.get("job_url")) or _clean(r.get("job_url_direct")),
                    "location": _clean(r.get("location")),
                    "description": _clean(r.get("description")),
                    "salary_range": salary,
                    "source": _clean(r.get("site")),
                    "ats_type": None,
                    "ats_org": None,
                    "posting_id": None,
                    "is_remote": bool(r.get("is_remote", False)),
                })
        except Exception as e:
            logger.warning("JobSpy %s '%s': error - %s", site, query, e)

    return classify_and_filter(raw_jobs, seen_urls, blacklist, "JobSpy")
