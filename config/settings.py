"""Technical settings that are the same for everyone.

Everything that belongs to one person (what to search for, where, which
companies, filters, limits and resumes) is in the profile folder; see
config/profile.py and profile.example/.
"""

import os

RECOVER_PER_RUN = 200                # stranded jobs re-checked per run
WORKDAY_PAGE_DELAY = 1.0             # seconds between two requests to the same Workday company
SCRAPE_FRESHNESS_HOURS = int(os.getenv("SCRAPE_FRESHNESS_HOURS", "6"))

# LLM model selection (second-layer match validation)
DEEPSEEK_MODEL = "deepseek-flash"
# DeepSeek models think before answering unless told not to. That costs more and
# can use up max_tokens, which cuts the JSON reply short.
DEEPSEEK_THINKING = {"type": "disabled"}

# Ranking. "embedding" (the default) scores with the local embedding models;
# "judge" asks the language-model judge (agent/ranking/judge.py). Switch only
# after scripts/evaluate_ranking.py shows the judge doing better on your labels.
RANKER = os.getenv("RANKER", "embedding").strip().lower()
JUDGE_MODEL = os.getenv("JUDGE_MODEL", DEEPSEEK_MODEL)
# Send resume text (email and phone removed) to the judge's model provider.
# Off: the judge sees only the resume names, descriptions and target roles.
JUDGE_SEND_RESUME_TEXT = os.getenv("JUDGE_SEND_RESUME_TEXT", "").strip().lower() in {"1", "true", "yes"}

# ATS -> default company size, when the profile does not name the company.
ATS_DEFAULT_TIER = {
    "workday": "large", "smartrecruiters": "large",
    "greenhouse": "mid", "lever": "mid",
    "ashby": "small", "rippling": "small", "recruitee": "small", "personio": "small",
    "workable": "small", "teamtailor": "small",
    "pinpoint": "mid", "oracle": "large",
}

# Companies with this many saved jobs count as large or mid.
COMPANY_SIZE_THRESHOLDS = {"large": 50, "mid": 10}


# Older names, now read from the profile when asked for.
_FROM_PROFILE = {
    "SEARCH_QUERIES": lambda p: list(p.search_words),
    "LOCATION": lambda p: p.location,
    "HOURS_OLD": lambda p: p.hours_old,
    "MAX_QUEUED_PER_RUN": lambda p: p.max_queued_per_run,
    "QUEUE_WINDOW_DAYS": lambda p: p.queue_window_days,
    "GREENHOUSE_BOARD_TOKENS": lambda p: p.board_list("greenhouse"),
    "ASHBY_BOARDS": lambda p: p.board_list("ashby"),
    "LEVER_COMPANY_SLUGS": lambda p: p.board_list("lever"),
    "SMARTRECRUITERS_COMPANIES": lambda p: p.board_list("smartrecruiters"),
    "WORKDAY_COMPANIES": lambda p: p.board_list("workday"),
    "RIPPLING_BOARDS": lambda p: p.board_list("rippling"),
    "RECRUITEE_COMPANIES": lambda p: p.board_list("recruitee"),
    "PERSONIO_COMPANIES": lambda p: p.board_list("personio"),
    "COMPANY_TIER_CAPS": lambda p: dict(p.most_per_company),
    "COMPANY_TIER_OVERRIDES": lambda p: dict(p.company_sizes),
    "VARIANT_OVERLAP_GROUPS": lambda p: [set(g) for g in p.one_per_company_groups],
}


def __getattr__(name: str):
    if name in _FROM_PROFILE:
        from config.profile import get_profile

        return _FROM_PROFILE[name](get_profile())
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
