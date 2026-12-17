# Job Search Assistant

Finds jobs that fit you, ranks them, and helps you apply. It runs on your
own computer, with your own settings and your own API key.

**New to the terminal?** Follow the step-by-step guide:
[guide/Job-Search-Assistant-Guide.pdf](guide/Job-Search-Assistant-Guide.pdf).

```
search for jobs                       look at the results                 apply (optional)
uv run scripts/search.py       ->     uv run scripts/dashboard.py   ->    /apply in Claude Code
job sites + company pages,            your shortlist, best first;         fills one form, stops at
free filters, then a language         you mark what you want              Submit; you check and
model picks the fitting jobs                                              press Submit yourself
```

- **Search**: reads job sites (Indeed, Himalayas, Workable, NHS Jobs, ...) and
  company career pages (Greenhouse, Lever, Workday, ...; see
  [Where the jobs come from](#where-the-jobs-come-from)), skips jobs that fail
  your free filters, asks a language model (DeepSeek) which of the rest fit you
  and which of your resumes to use, scores them, and shortlists a few per
  company.
- **Dashboard**: every job found, best match first, with its status and
  reasons. You mark the ones you want as **Interested**.
- **`/apply`** (optional): Claude Code with Claude in Chrome fills one
  Greenhouse application at a time and **stops at Submit**. You approve
  every application; nothing is ever submitted without you.

## Before you start: please read

- **Use your own DeepSeek key.** Each person makes their own key at
  [platform.deepseek.com](https://platform.deepseek.com) and pays for their
  own use. You type it into the file `.env` yourself.
- **Never share `.env` or `profile/`.** `.env` holds your key; `profile/`
  holds your resumes and answers. Both are git-ignored. Do not send them to
  anyone, paste them into chats, or commit them.
- **You approve every application.** The tool stops at the Submit button.
  You read what was filled in and press Submit yourself.
- **You are responsible for following each job site's terms of use.** Some
  sites do not allow automated access. Use this tool at a modest pace, for
  your own job search.
- **Some company sites do not let programs in.** For example, many Workday
  career sites show a "checking your browser" page instead of their jobs.
  Such a site gets one request, is recorded as failed, and is tried again on
  the next run. The tool does not try to get around this, and you should not
  either.

## What you need

- A computer with Windows, Linux, or a Mac with Apple silicon (M1 or
  later). **Macs with an Intel processor cannot run it**: PyTorch, which
  ranks the jobs, is no longer published for them.
- [uv](https://docs.astral.sh/uv/getting-started/installation/). It installs
  the right Python (3.12) and every package for you; you do not need to
  install Python yourself.
- [Node.js](https://nodejs.org) 20 or newer (the LTS version), for the dashboard
- A Postgres database: either [Docker Desktop](https://www.docker.com/products/docker-desktop/)
  (setup starts one for you) or [Postgres](https://www.postgresql.org/download/)
  installed on your computer
- A DeepSeek API key, with a few dollars of credit (a search costs cents;
  see [Cost](#cost))
- About 5 GB of free disk space (packages and the ranking models)
- Optional: [Claude Code](https://claude.com/claude-code), for `/setup` and
  `/apply`

## Getting started

Every command below is typed in a terminal (on Windows: PowerShell or
Terminal), in the project folder, and is the same on every system.

1. **Get the code.** Either clone it with git
   (`git clone https://github.com/qazybekb/job-search-assistant.git`), or download it as a ZIP
   (on GitHub: Code, then Download ZIP; no account needed) and unpack it.
   Then open a terminal in that folder (`cd` into it).

   For a newer version later: `git pull`, or download the ZIP again and copy
   `.env` and `profile/` from the old folder into the new one. Then run the
   setup below again.

2. **Set it up.**

   ```bash
   uv run scripts/setup.py
   ```

   Setup checks the tools above, installs the packages, starts the database
   (Docker if it is running; otherwise a Postgres on this computer: add
   `--db local`, or `--database-url postgresql://...` for any other), creates
   `.env`, `web/.env.local` and `profile/`, and creates the tables. The first
   run takes a few minutes. It is safe to run again: it never overwrites a
   file you have filled in.

3. **Add your key.** Open `.env` in a text editor and put your key after
   `DEEPSEEK_API_KEY=`. Save it. Do not share this file.

4. **Make the profile yours.** `profile/` starts as a copy of
   `profile.example/`, a made-up junior analyst called Jordan Example. In
   Claude Code, type `/setup` and answer its questions; it writes the files
   for you. Or edit the files in `profile/` by hand: every setting is
   explained in the file.

5. **Check, estimate, search, look.**

   ```bash
   uv run scripts/check.py              # says what is missing or wrong, and how to fix it
   uv run scripts/search.py --dry-run   # counts jobs and estimates the cost; no model calls
   uv run scripts/search.py             # the real search (a few minutes to a quarter of an hour)
   uv run scripts/dashboard.py          # results at http://localhost:3000 (Ctrl+C stops it)
   ```

The dashboard opens on your shortlist (status **New**), best score first.
Held jobs (for example over a company limit, with the setting that held
them) and the ones you have marked are one click away under Status. It runs
only on your computer (localhost) and needs no password there. Run another
search whenever you like; jobs already seen are not sent to the model again.

## Your profile

Everything about you is in `profile/`:

| File | What |
|---|---|
| `search.yaml` | Job titles to search for, where, which job sites, which countries you can work in (and, if you like, only which cities or states for jobs on site: `only_places`), what the model is told about you, title filters, languages you work in, skills, and the spending limit |
| `companies.yaml` | Company career pages to read (add them with `uv run scripts/companies.py`, see below), companies to skip, how many jobs per company to shortlist (`most_per_company`, and `same_resume_per_company` for jobs using the same resume) |
| `resumes.yaml` and `resumes/*.pdf` | Your resumes: one is enough, any names you like |
| `personal_info.yaml`, `screening_answers.yaml` | Your answers for application forms (only for `/apply`). Nothing is guessed: an empty answer stays unset |

It works for any field and any country: a nurse in Germany, a teacher in
Canada or an accountant in India sets their own titles, countries
(`countries: [DE]`), Indeed country (`indeed_country: Germany`), languages
(`languages_i_speak: [English, German]`), skills and whether a professional
licence is fine. To see only jobs you can travel to, add the cities or states
for jobs on site: `only_places: [Chicago, IN]` keeps jobs in Chicago and in
Indiana, plus every remote job and every job whose place is unclear.
`uv run scripts/check.py` lists every mistake at once, with the file and the
setting, and suggests the right name for a misspelt one.

To use a profile in another folder, set `AUTO_APPLY_PROFILE=/path/to/folder`.

## Where the jobs come from

No source needs a key or an account. **Job sites** search many companies at
once with your `search_words`; you choose them in `job_sites` (search.yaml).

| Job site | Good for | Not so good |
|---|---|---|
| `indeed` | Every kind of job, on site and remote, in many countries | Only the newest `results_per_search` jobs for each search word |
| `himalayas`, `jobicy` | Remote jobs open to your country | Mostly office and computer work: technology, data, marketing |
| `workable` | Small and mid-size companies, on site and remote, many countries | Its search is loose, so only titles close to your search words are kept |
| `arbeitnow` | Europe, many jobs in Germany | Few jobs outside Europe |
| `nhs_jobs` (off at first) | The NHS in England and Wales: health jobs on site, also finance, data and office jobs | Shows only the start of each description. Titles use NHS words ("Staff Nurse", "Information Analyst"), so add those to `search_words`. Needs `indeed_country: UK` |
| `nyc_jobs` (off at first) | Jobs with the City of New York government, on site | Far fewer new jobs a week than Indeed; some titles are filled from a civil service exam. Needs a location in New York City (or just the country) |

**Company career pages** give every open job of the companies you choose,
in any field, on site or remote. They work with Greenhouse, Lever, Ashby,
SmartRecruiters, Rippling, Recruitee, Workable, Teamtailor, Pinpoint, Personio,
Oracle and Workday. The company finder adds them for you:

```bash
uv run scripts/companies.py suggest                     # starter lists, by field
uv run scripts/companies.py suggest healthcare          # one field's companies
uv run scripts/companies.py suggest healthcare --add    # add them all
uv run scripts/companies.py add "Duolingo"              # one company, by name
uv run scripts/companies.py add "https://herrs.pinpointhq.com"   # or by the address of its career page
uv run scripts/companies.py list                        # what is in your list
```

`add` reads the page once to count its jobs (the language model is not used); for Workday and Oracle sites, which are big and slow to read, it asks only for the first page and the total.
A company that uses Workday cannot be found by its name: paste the address of
its career page instead. Workday and Oracle pages need one request for each
new job, so a large one takes a few minutes; Workday pages read at most 40 new
jobs a run (one request a second), and the rest come in later runs. Many
Workday pages do not let programs in at all (see above).

## Cost

Only the step that asks the language model which jobs fit costs money. Free
filters run first, and a job is sent to the model only once, ever.

- `max_jobs_to_model_per_run` in `profile/search.yaml` (default 300) is the
  most jobs sent to the model in one run, shared fairly across job sites and
  company pages. Jobs over the limit are not marked as seen: the next run
  picks them up, and the run says how many were left.
- `uv run scripts/search.py --dry-run` reads the boards, counts the jobs
  that would go to the model and estimates the cost, without calling the
  model or saving anything.
- Prices (deepseek-flash, per million tokens, December 2026): input $0.15
  off-peak and $0.30 at peak, output $0.60 off-peak and $1.20 at peak. Peak is
  01:00-04:00 and 06:00-10:00 UTC on weekdays. Each job is about 480 tokens
  of instructions plus up to 3,000 characters of its description in, and
  about 55 tokens out.
- A real first run with a broad profile (many company pages, no limit):
  about 4,700 jobs classified for **$0.64** in 13 minutes; 1,903 were
  relevant and 1,843 saved. With the default limit of 300, a run costs at
  most about 7 US cents off-peak and 13 at peak (usually less: DeepSeek
  charges less for repeated input).

## Commands

| Command | What |
|---|---|
| `uv run scripts/setup.py` | Install and set up; safe to run again (`--db local`, `--database-url URL`, `--skip-web`) |
| `uv run scripts/check.py` | Check the profile, `.env`, the database and the dashboard |
| `uv run scripts/search.py` | Run a search (`--dry-run`: count and estimate only) |
| `uv run scripts/companies.py` | Add company career pages (`suggest`, `add`, `list`) |
| `uv run scripts/dashboard.py` | Open the dashboard at http://localhost:3000 (`--port N`) |
| `uv run scripts/make_shareable_copy.py DEST` | Copy the project without history or anything personal, to share it |
| `uv run python -m agent.worker rescore` | Score every saved job again (after changing resumes) |
| `uv run scripts/label_jobs.py` | Label jobs by hand to measure ranking quality |

## Applying with /apply (optional)

Fill in `profile/personal_info.yaml` and `profile/screening_answers.yaml`
yourself first. Then, in Claude Code in this folder, with Chrome and Claude
in Chrome open, type `/apply`. It takes the next job you marked Interested,
fills its Greenhouse form, and stops at Submit. Only Greenhouse is
supported.

- Legal questions are left for you. Free-text answers are drafted from your
  resume and shown to you. Anything new is asked.
- Work authorization and sponsorship are filled only when the question asks
  exactly what you saved (`authorized_to_work` is your answer for the US;
  `require_sponsorship` covers now or in the future). Questions about other
  countries, visas, permits or citizenship are always asked.
- Claude never creates accounts, never gets past CAPTCHAs, and never submits
  without your yes for that form. Proof of each application is kept in
  `proof/` (git-ignored).

## Sharing with others

`uv run scripts/make_shareable_copy.py ../auto-apply-copy` copies the files
git tracks at the last commit into a new folder, without history. It leaves
out the owner's planning notes (`ROADMAP.md`, `docs/improvement-plan.md`) and
refuses to make the copy if it finds anything from `profile/`, a `.env` file,
a PDF other than the example resumes, your name, email or phone, something
that looks like a key, or a path into your home folder. It does not upload
anything.

## For developers

| Path | What |
|---|---|
| `agent/worker.py`, `agent/graph.py` | One run: scrape, save, recover, queue |
| `agent/nodes/scrape.py`, `agent/nodes/scrapers/` | Boards, free filters, the model limit |
| `agent/tools/` | Classifier, filters, location parsing, scoring, queue planning |
| `agent/cost.py` | The dry-run estimate and prices |
| `agent/answers.py`, `agent/apply.py` | Answer bank and the apply tool |
| `config/profile.py` | Reads and checks `profile/` |
| `config/settings.py` | Technical settings shared by everyone |
| `db/migrations/` | Numbered SQL migrations, applied at the start of every run |
| `web/` | The Next.js dashboard |
| `.claude/skills/` | `/setup` and `/apply` |

Tests use the fictional example profile and never call a model:

```bash
uv run python -m pytest -q
TEST_DATABASE_URL=postgresql://localhost:5432/auto_apply_test uv run python -m pytest -q
```

Database tests run only with `TEST_DATABASE_URL`, a throwaway local database
whose name contains `test` (its schema is dropped and recreated).
`DATABASE_URL` is never read in tests. CI runs both, plus the dashboard's
type check and build.

### Ranking

Jobs are ranked with local embedding models by default (downloaded on the
first search, about 1.7 GB). A language-model judge (`agent/ranking/judge.py`,
`RANKER=judge` in `.env`) gives each job a fit from 0 to 100 instead; it costs
one more model call per job. To compare them on your own judgement, label
about 50 jobs with `scripts/label_jobs.py`, then run
`scripts/evaluate_ranking.py --judge`. By default the judge sees your resumes'
names, descriptions and target roles; `JUDGE_SEND_RESUME_TEXT=1` also sends
the resume text, without email or phone.

Running the search on a server instead of your computer is optional; see
[`docs/railway.md`](docs/railway.md).

## License

[MIT](LICENSE): you may use, change and share this code.
