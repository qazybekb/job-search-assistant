"""Your profile: everything that belongs to one person.

The profile is one folder, ``profile/`` at the top of the project (git-ignored).
Set AUTO_APPLY_PROFILE to use another folder. It holds:

  search.yaml             what to search for, where, filters and limits
  companies.yaml          company career pages to read, companies to skip
  resumes.yaml            your resumes: name, PDF file, description, target roles
  resumes/*.pdf           the resume PDFs
  personal_info.yaml      name, contact details, links (used on forms)
  screening_answers.yaml  work authorization, sponsorship, salary, ... (forms)
  learned_answers.yaml    answers the apply tool saved for you

``profile.example/`` shows every file for a fictional person.

``get_profile()`` loads and checks the folder once and caches it;
``validate_profile()`` returns every mistake in plain words with the file and
the setting, so a person can fix them all at once.
"""

from __future__ import annotations

import difflib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
PROFILE_ENV = "AUTO_APPLY_PROFILE"
DEFAULT_PROFILE_DIR = REPO_ROOT / "profile"
EXAMPLE_PROFILE_DIR = REPO_ROOT / "profile.example"

SEARCH_FILE = "search.yaml"
COMPANIES_FILE = "companies.yaml"
RESUMES_FILE = "resumes.yaml"
PERSONAL_FILE = "personal_info.yaml"
SCREENING_FILE = "screening_answers.yaml"
LEARNED_FILE = "learned_answers.yaml"

SETUP_HINT = (
    "Create it with:\n"
    "    uv run scripts/setup.py\n"
    "That copies profile.example to profile.\n"
    "Then edit the files in profile/, or type /setup in Claude Code."
)

# Sites that publish their jobs for anyone to read (agent/nodes/scrapers/open_sites.py).
COUNTRY_JOB_SITES = ("nhs_jobs", "nyc_jobs")      # for one country or city: more_sites.py
OPEN_JOB_SITES = ("himalayas", "workable", "jobicy", "arbeitnow", *COUNTRY_JOB_SITES)
# The others are searched through JobSpy.
JOB_SITES = ("indeed", *OPEN_JOB_SITES, "google", "glassdoor", "zip_recruiter", "bayt", "naukri", "bdjobs")
REGIONS = ("EUROPE", "EMEA", "APAC", "LATAM", "MIDDLE_EAST")
COMPANY_SIZES = ("large", "mid", "small")
UNLIMITED = "unlimited"

DEFAULT_JOB_SITES = ("indeed", "himalayas", "workable", "jobicy")
# Glassdoor (through JobSpy) answered HTTP 400 "location not parsed" for every
# location tried in December 2026, so it returns nothing. Off by default.
# Google returned no jobs for any search, and BDJobs stops with an error.
BROKEN_JOB_SITES = {
    "glassdoor": "Glassdoor currently answers 'location not parsed' for every location "
                 "and returns no jobs; you can leave it out.",
    "google": "Google currently returns no jobs for any search; you can leave it out.",
    "bdjobs": "BDJobs currently stops with an error and returns no jobs; you can leave it out.",
}
DEFAULT_MAX_JOBS_TO_MODEL = 300
# Jobs at one company that may use the same resume within queue_window_days.
DEFAULT_SAME_RESUME_PER_COMPANY = 1
DEFAULT_MOST_PER_COMPANY = {"large": 10, "mid": 5, "small": 3}
DEFAULT_CANDIDATE_SUMMARY = "a job seeker whose resumes are listed below"
DEFAULT_JOBS_I_WANT = ("Roles like the target roles of the resumes listed above",)
DEFAULT_JOBS_I_DO_NOT_WANT = (
    "Roles in a different field from the resumes listed above",
    "Roles requiring a language the candidate does not speak, or a security clearance",
)

# Resume names are shown on the dashboard, sent to the language model and
# stored in the database: letters, digits, spaces and a few signs.
_RESUME_NAME_RE = re.compile(r"^[\w .&+()'-]{1,64}$")
_COUNTRY_RE = re.compile(r"^[A-Z]{2}$")


class ProfileError(Exception):
    """The profile is missing or has mistakes. str() lists every one."""

    def __init__(self, problems: list["Problem"], folder: Path):
        self.problems = problems
        self.folder = folder
        super().__init__(format_problems(problems, folder))


@dataclass(frozen=True)
class Problem:
    file: str                  # "search.yaml", or "" for the folder itself
    key: str                   # "search_words", "resumes[2].file", or ""
    message: str
    warning: bool = False      # warnings never stop a run

    def __str__(self) -> str:
        where = self.file + (f", {self.key}" if self.key else "")
        return f"{where}: {self.message}" if where else self.message


def format_problems(problems: list[Problem], folder: Path) -> str:
    errors = [p for p in problems if not p.warning]
    warnings = [p for p in problems if p.warning]
    lines = []
    if errors:
        lines.append(f"Your profile ({folder}) has {len(errors)} mistake(s) to fix:")
        lines += [f"  - {p}" for p in errors]
    if warnings:
        lines.append(f"{len(warnings)} thing(s) to check:")
        lines += [f"  - {p}" for p in warnings]
    return "\n".join(lines)


@dataclass(frozen=True)
class TitleRule:
    """Skip a job whose title matches, unless the title also matches ``unless``."""

    pattern: re.Pattern
    unless: re.Pattern | None
    reason: str | None

    def check(self, title: str) -> str | None:
        found = self.pattern.search(title)
        if not found:
            return None
        if self.unless is not None and self.unless.search(title):
            return None
        return self.reason or f"title has '{found.group(0).strip()}'"


@dataclass(frozen=True)
class Resume:
    name: str
    file: Path
    description: str
    target_roles: tuple[str, ...]


@dataclass(frozen=True)
class Profile:
    folder: Path
    # search.yaml
    search_words: tuple[str, ...]
    location: str
    indeed_country: str
    job_sites: tuple[str, ...]
    results_per_search: int
    hours_old: int
    countries: frozenset[str] | None
    only_places: tuple[str, ...]
    preferred_countries: frozenset[str]
    preferred_regions: frozenset[str]
    candidate_summary: str
    jobs_i_want: tuple[str, ...]
    jobs_i_do_not_want: tuple[str, ...]
    field: str
    skip_titles: tuple[TitleRule, ...]
    no_description: TitleRule | None
    languages_i_speak: frozenset[str]
    skip_clearance: bool
    skip_licence: bool
    skills: tuple[str, ...] | None
    max_jobs_to_model: int | None          # None: no limit
    max_queued_per_run: int
    queue_window_days: int
    # companies.yaml
    boards: dict
    skip_companies: frozenset[str]
    most_per_company: dict
    same_resume_per_company: int
    company_sizes: dict
    # resumes.yaml
    resumes: tuple[Resume, ...]
    one_per_company_groups: tuple[frozenset[str], ...]
    retired_resumes: tuple[str, ...]
    warnings: tuple[Problem, ...] = field(default=())

    # -- resume helpers ------------------------------------------------------

    @property
    def active_variants(self) -> list[str]:
        return [r.name for r in self.resumes]

    @property
    def all_variants(self) -> list[str]:
        return list(dict.fromkeys(self.active_variants + list(self.retired_resumes)))

    @property
    def default_variant(self) -> str:
        return self.resumes[0].name

    def resume(self, name: str) -> Resume | None:
        return next((r for r in self.resumes if r.name == name), None)

    def board_list(self, ats: str) -> list:
        return list(self.boards.get(ats) or [])


# ---------------------------------------------------------------------------
# Loading and checking
# ---------------------------------------------------------------------------

def profile_dir() -> Path:
    raw = os.environ.get(PROFILE_ENV, "").strip()
    return Path(raw).expanduser().resolve() if raw else DEFAULT_PROFILE_DIR


def resolve_in_profile(rel: str | Path, folder: Path | None = None) -> Path:
    path = Path(rel).expanduser()
    return path if path.is_absolute() else (folder or profile_dir()) / path


class _Reader:
    """Reads one YAML file and records every mistake instead of stopping."""

    def __init__(self, folder: Path, name: str, problems: list[Problem], *, required: bool):
        self.name = name
        self.problems = problems
        self.data: dict = {}
        self.ok = True
        path = folder / name
        if not path.exists():
            if required:
                self.error("", "this file is missing. Copy it from profile.example/ and fill it in.")
                self.ok = False
            return
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            mark = getattr(e, "problem_mark", None)
            where = f" near line {mark.line + 1}" if mark is not None else ""
            problem = getattr(e, "problem", None) or "it is not valid YAML"
            self.error("", f"cannot be read{where}: {problem}. Check the indentation and quotes.")
            self.ok = False
            return
        except UnicodeDecodeError:
            self.error("", "cannot be read: save it as UTF-8 text.")
            self.ok = False
            return
        if data is None:
            data = {}
        if not isinstance(data, dict):
            self.error("", "must be a list of settings written as 'name: value'.")
            self.ok = False
            return
        self.data = data

    def error(self, key: str, message: str) -> None:
        self.problems.append(Problem(self.name, key, message))

    def warn(self, key: str, message: str) -> None:
        self.problems.append(Problem(self.name, key, message, warning=True))

    def check_known(self, known: set[str]) -> None:
        for key in self.data:
            if key not in known:
                close = difflib.get_close_matches(str(key), sorted(known), n=1)
                hint = f" Did you mean '{close[0]}'?" if close else ""
                self.error(str(key), f"is not a setting this tool knows.{hint}")

    def get(self, key: str, default=None):
        value = self.data.get(key)
        return default if value is None else value

    def text(self, key: str, default: str = "", *, required: bool = False, example: str = "") -> str:
        value = self.data.get(key)
        if value is None or (isinstance(value, str) and not value.strip()):
            if required:
                self.error(key, f"is required.{(' For example: ' + example) if example else ''}")
            return default
        if not isinstance(value, (str, int, float)) or isinstance(value, bool):
            self.error(key, "must be a single piece of text.")
            return default
        return str(value).strip()

    def text_list(self, key: str, default=(), *, required: bool = False, example: str = "",
                  value=None) -> tuple[str, ...]:
        value = self.data.get(key) if value is None else value
        if value is None or value == []:
            if required:
                self.error(key, f"needs at least one entry.{(' For example: ' + example) if example else ''}")
            return tuple(default)
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list):
            self.error(key, "must be a list, one entry per line starting with '- '.")
            return tuple(default)
        out = []
        for i, item in enumerate(value):
            if item is None or isinstance(item, (dict, list)) or isinstance(item, bool) \
                    or not str(item).strip():
                self.error(f"{key}[{i + 1}]", "must be a piece of text.")
                continue
            out.append(str(item).strip())
        return tuple(out)

    def whole_number(self, key: str, default: int, *, low: int = 0, high: int = 10**6) -> int:
        value = self.data.get(key)
        if value is None:
            return default
        if isinstance(value, bool) or not isinstance(value, int):
            self.error(key, f"must be a whole number, like {default}.")
            return default
        if not low <= value <= high:
            self.error(key, f"must be between {low} and {high}.")
            return default
        return value

    def yes_no(self, key: str, default: bool) -> bool:
        value = self.data.get(key)
        if value is None:
            return default
        if not isinstance(value, bool):
            self.error(key, "must be true or false.")
            return default
        return value

    def countries(self, key: str, value=None) -> frozenset[str]:
        items = self.text_list(key, value=value)
        codes = set()
        for i, item in enumerate(items):
            code = item.upper()
            if not _COUNTRY_RE.match(code):
                self.error(f"{key}[{i + 1}]", f"'{item}' is not a two-letter country code (US, GB, DE, CA, ...).")
                continue
            codes.add(code)
        return frozenset(codes)

    def pattern(self, key: str, raw) -> re.Pattern | None:
        if not isinstance(raw, str) or not raw.strip():
            self.error(key, "must be a pattern written as text.")
            return None
        try:
            return re.compile(raw, re.IGNORECASE)
        except re.error as e:
            self.error(key, f"is not a valid pattern ({e}).")
            return None

    def words_pattern(self, key: str, raw) -> re.Pattern | None:
        words = self.text_list(key, value=raw if raw is not None else [])
        if not words:
            self.error(key, "needs at least one word.")
            return None
        return words_to_pattern(words)

    def rule(self, key: str, raw) -> TitleRule | None:
        if not isinstance(raw, dict):
            self.error(key, "must have 'words:' (a list of words) and, if you like, 'reason:'.")
            return None
        allowed = {"words", "pattern", "unless_title_has", "unless_pattern", "reason"}
        for k in raw:
            if k not in allowed:
                close = difflib.get_close_matches(str(k), sorted(allowed), n=1)
                hint = f" Did you mean '{close[0]}'?" if close else ""
                self.error(f"{key}.{k}", f"is not a setting this tool knows.{hint}")
        if ("words" in raw) == ("pattern" in raw):
            self.error(key, "needs exactly one of 'words:' or 'pattern:'.")
            return None
        main = (self.words_pattern(f"{key}.words", raw.get("words")) if "words" in raw
                else self.pattern(f"{key}.pattern", raw.get("pattern")))
        unless = None
        if "unless_title_has" in raw and "unless_pattern" in raw:
            self.error(key, "use 'unless_title_has:' or 'unless_pattern:', not both.")
        elif "unless_title_has" in raw:
            unless = self.words_pattern(f"{key}.unless_title_has", raw.get("unless_title_has"))
        elif "unless_pattern" in raw:
            unless = self.pattern(f"{key}.unless_pattern", raw.get("unless_pattern"))
        reason = raw.get("reason")
        if reason is not None and (not isinstance(reason, str) or not reason.strip()):
            self.error(f"{key}.reason", "must be a short piece of text.")
            reason = None
        if main is None:
            return None
        return TitleRule(main, unless, reason.strip() if isinstance(reason, str) else None)


def words_to_pattern(words) -> re.Pattern:
    """Whole words or phrases, any case; spaces match any run of spaces.

    A word ending in * matches any word that starts with it: "pflege*"
    matches "Pflegefachkraft" (useful for languages that join words).
    """
    def one(word: str) -> str:
        star = word.endswith("*")
        word = word.rstrip("*")
        return r"\s+".join(re.escape(w) for w in word.split()) + (r"\w*" if star and word else "")

    parts = [one(str(word).lower().strip()) for word in words]
    parts = [p for p in parts if p]
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(parts) + r")(?![a-z0-9])", re.IGNORECASE)


def resume_key(name: str) -> str:
    """The form two resume names are compared in: any case, spaces = '-' = '_'."""
    return re.sub(r"[\s\-_]+", "_", (name or "").strip()).lower()


_SEARCH_KEYS = {
    "search_words", "location", "indeed_country", "job_sites", "results_per_search", "hours_old",
    "countries", "only_places", "preferred_countries", "preferred_regions", "candidate_summary", "jobs_i_want",
    "jobs_i_do_not_want", "field", "skip_titles", "no_description", "languages_i_speak",
    "skip_jobs_needing_security_clearance", "skip_jobs_needing_a_licence", "skills",
    "max_jobs_to_model_per_run", "max_queued_per_run", "queue_window_days",
}
_SIMPLE_BOARDS = ("greenhouse", "ashby", "lever", "smartrecruiters", "rippling", "recruitee", "workable", "teamtailor",
                  "pinpoint", "oracle")
_COMPANIES_KEYS = set(_SIMPLE_BOARDS) | {"workday", "personio", "skip_companies",
                                         "most_per_company", "same_resume_per_company", "company_sizes"}
_RESUMES_KEYS = {"resumes", "one_per_company_groups", "retired_resumes"}


def _indeed_country_ok(name: str) -> bool | None:
    """True/False if JobSpy knows the country; None if JobSpy cannot be checked."""
    try:
        from jobspy.model import Country
    except Exception:
        return None
    try:
        Country.from_string(name)
        return True
    except ValueError:
        return False


def _read_search(folder: Path, problems: list[Problem]) -> dict:
    r = _Reader(folder, SEARCH_FILE, problems, required=True)
    if not r.ok:
        return {}
    r.check_known(_SEARCH_KEYS)
    out: dict = {}
    out["search_words"] = r.text_list("search_words", required=True, example="[Data Analyst, Business Analyst]")
    # job_sites: [] means "search no job sites, only the company pages".
    if r.data.get("job_sites") == []:
        out["job_sites"] = ()
    else:
        out["job_sites"] = tuple(s.lower() for s in r.text_list("job_sites", DEFAULT_JOB_SITES))
    for i, site in enumerate(out["job_sites"]):
        if site not in JOB_SITES:
            r.error(f"job_sites[{i + 1}]", f"'{site}' is not a site this tool can search. Use: {', '.join(JOB_SITES)}.")
        elif site in BROKEN_JOB_SITES:
            r.warn(f"job_sites[{i + 1}]", BROKEN_JOB_SITES[site])
    out["location"] = r.text("location", required=bool(out["job_sites"]), example="Toronto, Canada")
    out["indeed_country"] = r.text("indeed_country", "USA")
    if "indeed" in out["job_sites"] and _indeed_country_ok(out["indeed_country"]) is False:
        r.error("indeed_country", f"'{out['indeed_country']}' is not a country Indeed knows. "
                "Use the English country name, like USA, UK, Canada, Germany, India.")
    out["results_per_search"] = r.whole_number("results_per_search", 20, low=1, high=500)
    out["hours_old"] = r.whole_number("hours_old", 72, low=1, high=24 * 365)
    countries = r.countries("countries")
    out["countries"] = countries or None
    out["only_places"] = r.text_list("only_places")
    from agent.ranking.places import is_a_place

    for i, item in enumerate(out["only_places"]):
        # "United States" here would turn away every job that does not write the country out.
        if not is_a_place(item):
            r.error(f"only_places[{i + 1}]", f"'{item}' is not a city, state or province. Put countries in "
                    "countries; only_places is for places inside them, like Chicago or IL.")
    preferred = r.countries("preferred_countries") if "preferred_countries" in r.data else countries
    out["preferred_countries"] = preferred
    regions = set()
    for i, item in enumerate(r.text_list("preferred_regions")):
        if item.upper() not in REGIONS:
            r.error(f"preferred_regions[{i + 1}]", f"'{item}' is not a region. Use: {', '.join(REGIONS)}.")
        else:
            regions.add(item.upper())
    out["preferred_regions"] = frozenset(regions)
    out["candidate_summary"] = r.text("candidate_summary", DEFAULT_CANDIDATE_SUMMARY)
    out["jobs_i_want"] = r.text_list("jobs_i_want", DEFAULT_JOBS_I_WANT)
    out["jobs_i_do_not_want"] = r.text_list("jobs_i_do_not_want", DEFAULT_JOBS_I_DO_NOT_WANT)
    out["field"] = r.text("field", "")

    rules = []
    raw_rules = r.get("skip_titles", [])
    if not isinstance(raw_rules, list):
        r.error("skip_titles", "must be a list of rules, each starting with '- words:'.")
    else:
        for i, raw in enumerate(raw_rules):
            rule = r.rule(f"skip_titles[{i + 1}]", raw)
            if rule is not None:
                rules.append(rule)
    out["skip_titles"] = tuple(rules)
    raw_nd = r.data.get("no_description")
    out["no_description"] = r.rule("no_description", raw_nd) if raw_nd is not None else None
    out["languages_i_speak"] = frozenset(x.lower() for x in r.text_list("languages_i_speak", ("English",)))
    out["skip_clearance"] = r.yes_no("skip_jobs_needing_security_clearance", True)
    out["skip_licence"] = r.yes_no("skip_jobs_needing_a_licence", False)
    out["skills"] = r.text_list("skills") if r.data.get("skills") not in (None, []) else None

    raw_limit = r.data.get("max_jobs_to_model_per_run")
    if raw_limit is None:
        out["max_jobs_to_model"] = DEFAULT_MAX_JOBS_TO_MODEL
    elif isinstance(raw_limit, str) and raw_limit.strip().lower() == UNLIMITED:
        out["max_jobs_to_model"] = None
    elif isinstance(raw_limit, int) and not isinstance(raw_limit, bool) and raw_limit >= 1:
        out["max_jobs_to_model"] = raw_limit
    else:
        r.error("max_jobs_to_model_per_run", f"must be a whole number of jobs (1 or more), or '{UNLIMITED}'.")
        out["max_jobs_to_model"] = DEFAULT_MAX_JOBS_TO_MODEL
    out["max_queued_per_run"] = r.whole_number("max_queued_per_run", 100, low=0)
    out["queue_window_days"] = r.whole_number("queue_window_days", 30, low=1, high=3650)
    return out


def _read_companies(folder: Path, problems: list[Problem]) -> dict:
    r = _Reader(folder, COMPANIES_FILE, problems, required=False)
    r.check_known(_COMPANIES_KEYS)
    boards: dict = {}
    for ats in _SIMPLE_BOARDS:
        boards[ats] = list(r.text_list(ats))
    for ats, keys in (("workday", ("company", "wd", "site")), ("personio", ("slug", "domain"))):
        items = r.get(ats, [])
        entries = []
        if not isinstance(items, list):
            r.error(ats, "must be a list.")
            items = []
        for i, item in enumerate(items):
            if not isinstance(item, dict) or any(not str(item.get(k) or "").strip() for k in keys):
                r.error(f"{ats}[{i + 1}]", f"needs {', '.join(keys)} (see profile.example/companies.yaml).")
                continue
            entries.append({k: str(item[k]).strip() for k in keys})
        boards[ats] = entries
    skip = frozenset(c.lower() for c in r.text_list("skip_companies"))
    most = dict(DEFAULT_MOST_PER_COMPANY)
    raw_most = r.get("most_per_company", {})
    if not isinstance(raw_most, dict):
        r.error("most_per_company", "must list large:, mid: and small: with a number each.")
    else:
        for k, v in raw_most.items():
            if k not in COMPANY_SIZES:
                r.error(f"most_per_company.{k}", "must be large, mid or small.")
            elif isinstance(v, bool) or not isinstance(v, int) or v < 0:
                r.error(f"most_per_company.{k}", "must be a whole number, 0 or more.")
            else:
                most[k] = v
    same = r.get("same_resume_per_company", DEFAULT_SAME_RESUME_PER_COMPANY)
    if same is None:
        same = DEFAULT_SAME_RESUME_PER_COMPANY
    if isinstance(same, bool) or not isinstance(same, int) or same < 1:
        r.error("same_resume_per_company", "must be a whole number, 1 or more.")
        same = DEFAULT_SAME_RESUME_PER_COMPANY
    sizes = {}
    raw_sizes = r.get("company_sizes", {})
    if not isinstance(raw_sizes, dict):
        r.error("company_sizes", "must list companies as 'name: large', 'name: mid' or 'name: small'.")
    else:
        for k, v in raw_sizes.items():
            if str(v).lower() not in COMPANY_SIZES:
                r.error(f"company_sizes.{k}", "must be large, mid or small.")
            else:
                sizes[str(k).lower().strip()] = str(v).lower()
    return {"boards": boards, "skip_companies": skip, "most_per_company": most,
            "same_resume_per_company": same, "company_sizes": sizes}


def _read_resumes(folder: Path, problems: list[Problem]) -> dict:
    r = _Reader(folder, RESUMES_FILE, problems, required=True)
    if not r.ok:
        return {}
    r.check_known(_RESUMES_KEYS)
    resumes: list[Resume] = []
    raw = r.get("resumes", [])
    if not isinstance(raw, list) or not raw:
        r.error("resumes", "needs at least one resume, each starting with '- name:'.")
        raw = []
    seen: dict[str, str] = {}
    for i, item in enumerate(raw):
        key = f"resumes[{i + 1}]"
        if not isinstance(item, dict):
            r.error(key, "must have name:, file:, description: and target_roles:.")
            continue
        for k in item:
            if k not in {"name", "file", "description", "target_roles"}:
                r.error(f"{key}.{k}", "is not a setting this tool knows (use name, file, description, target_roles).")
        name = str(item.get("name") or "").strip()
        if not name:
            r.error(f"{key}.name", "is required: a short name for this resume, like Data_Analyst.")
            continue
        if not _RESUME_NAME_RE.match(name):
            r.error(f"{key}.name", f"'{name}' may only use letters, digits, spaces and _ - . & + ( ) ' "
                    "(at most 64 characters).")
            continue
        if resume_key(name) in seen:
            r.error(f"{key}.name", f"'{name}' is the same name as '{seen[resume_key(name)]}'. Give each resume its own name.")
            continue
        seen[resume_key(name)] = name
        rel = str(item.get("file") or "").strip()
        path = None
        if not rel:
            r.error(f"{key}.file", f"is required: the PDF of '{name}', like resumes/{name}.pdf.")
        else:
            path = resolve_in_profile(rel, folder)
            if not path.is_file():
                r.error(f"{key}.file", f"the file {rel} does not exist in {folder.name}/.")
            elif path.suffix.lower() != ".pdf":
                r.error(f"{key}.file", f"{rel} must be a PDF file.")
            else:
                try:
                    with path.open("rb") as f:
                        if f.read(5) != b"%PDF-":
                            r.error(f"{key}.file", f"{rel} is not a PDF file. Save the resume as a PDF.")
                except OSError as e:
                    r.error(f"{key}.file", f"{rel} cannot be read: {e}.")
        description = str(item.get("description") or "").strip()
        roles = r.text_list(f"{key}.target_roles", value=item.get("target_roles") or [])
        if not description and not roles:
            r.warn(key, f"'{name}' has no description and no target_roles: the model cannot tell when to use it.")
        if path is not None:
            resumes.append(Resume(name, path, description, roles))
    groups = []
    raw_groups = r.get("one_per_company_groups", [])
    if not isinstance(raw_groups, list):
        r.error("one_per_company_groups", "must be a list of groups, like [[Resume_A, Resume_B]].")
        raw_groups = []
    for i, group in enumerate(raw_groups):
        names = r.text_list(f"one_per_company_groups[{i + 1}]", value=group if isinstance(group, list) else [group])
        for n in names:
            if resume_key(n) not in seen:
                r.error(f"one_per_company_groups[{i + 1}]", f"'{n}' is not the name of one of your resumes.")
        groups.append(frozenset(names))
    retired = r.text_list("retired_resumes")
    for i, n in enumerate(retired):
        if resume_key(n) in seen:
            r.error(f"retired_resumes[{i + 1}]", f"'{n}' is still in your resumes list.")
        elif not _RESUME_NAME_RE.match(n):
            r.error(f"retired_resumes[{i + 1}]", f"'{n}' may only use letters, digits, spaces and _ - . & + ( ) '.")
    return {"resumes": tuple(resumes), "one_per_company_groups": tuple(groups), "retired_resumes": retired}


def _check_answer_file(folder: Path, name: str, problems: list[Problem]) -> None:
    """Answer files only need to be readable; their values are never shown."""
    r = _Reader(folder, name, problems, required=False)
    if not r.ok:
        return
    template = EXAMPLE_PROFILE_DIR / name
    if name != LEARNED_FILE and template.exists():
        try:
            known = set(yaml.safe_load(template.read_text(encoding="utf-8")) or {})
        except yaml.YAMLError:
            known = set()
        if name == PERSONAL_FILE:
            known.add("needs_visa_sponsorship")   # older key, still read
        for key in r.data:
            if known and key not in known:
                close = difflib.get_close_matches(str(key), sorted(known), n=1)
                hint = f" Did you mean '{close[0]}'?" if close else ""
                r.warn(str(key), f"is not an answer the apply tool knows.{hint}")


def validate_profile(folder: Path | None = None) -> tuple[Profile | None, list[Problem]]:
    """Check every file. Returns (profile or None if there are mistakes, problems)."""
    folder = Path(folder) if folder is not None else profile_dir()
    problems: list[Problem] = []
    if not folder.is_dir():
        problems.append(Problem("", "", f"No profile folder at {folder}.\n{SETUP_HINT}"))
        return None, problems
    search = _read_search(folder, problems)
    companies = _read_companies(folder, problems)
    resumes = _read_resumes(folder, problems)
    for name in (PERSONAL_FILE, SCREENING_FILE, LEARNED_FILE):
        _check_answer_file(folder, name, problems)
    if any(not p.warning for p in problems):
        return None, problems
    profile = Profile(folder=folder, **search, **companies, **resumes,
                      warnings=tuple(p for p in problems if p.warning))
    return profile, problems


def load_profile(folder: Path | None = None) -> Profile:
    """Load and check the profile. Raises ProfileError listing every mistake."""
    folder = Path(folder) if folder is not None else profile_dir()
    profile, problems = validate_profile(folder)
    if profile is None:
        raise ProfileError(problems, folder)
    return profile


# ---------------------------------------------------------------------------
# The cached profile
# ---------------------------------------------------------------------------

_cached: Profile | None = None
_cached_dir: Path | None = None
_reset_hooks: list[Callable[[], None]] = []


def get_profile() -> Profile:
    """The current profile, loaded once per folder. Raises ProfileError."""
    global _cached, _cached_dir
    folder = profile_dir()
    if _cached is None or _cached_dir != folder:
        if _cached is not None:
            _run_reset_hooks()
        _cached = load_profile(folder)
        _cached_dir = folder
    return _cached


def on_reset(hook: Callable[[], None]) -> Callable[[], None]:
    """Register a cache-clearing function to run when the profile changes."""
    _reset_hooks.append(hook)
    return hook


def _run_reset_hooks() -> None:
    for hook in _reset_hooks:
        hook()


def reset_profile() -> None:
    """Forget the loaded profile and everything computed from it."""
    global _cached, _cached_dir
    _cached = None
    _cached_dir = None
    _run_reset_hooks()
