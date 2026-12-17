# Running on Railway (optional)

Most people run everything on their own computer (see the README). The
original owner also runs the search twice a day on [Railway](https://railway.com),
with the dashboard deployed there. These are notes for that set-up.

## Services

- **Worker** (`worker/Dockerfile`, `worker/railway.toml`): runs
  `python -m agent.worker` on a cron (`0 8,20 * * *`, UTC). It applies
  pending database migrations at start, and copies the resume PDFs into the
  `resume_files` table so the deployed dashboard can serve them.
- **Dashboard** (`web/Dockerfile`, `web/railway.toml`): the Next.js app.
- **Postgres**: Railway's Postgres plugin. Both services read `DATABASE_URL`.

## Your profile in the worker image

`profile/` is git-ignored, so a build from a git repository does not have
it, and the worker stops with "No profile folder". The image copies
`profile/` (without the answer files, see `worker/.dockerignore`), so build
it from your own folder, for example with `railway up` after checking that
the upload includes `profile/`, or point `AUTO_APPLY_PROFILE` at a folder
you mount. Never put `profile/` in a public repository.

## Settings

Worker:

| Variable | What |
|---|---|
| `DATABASE_URL` | The Railway Postgres address |
| `DEEPSEEK_API_KEY` | Your key |
| `NEEDS_VISA_SPONSORSHIP` | Same as `require_sponsorship` in your answers (the answer files are not in the image) |
| `WORK_COUNTRIES` | Optional; overrides `countries` in `profile/search.yaml` |
| `LOG_FORMAT=json` | Logs Railway can read |

Dashboard:

| Variable | What |
|---|---|
| `DATABASE_URL` | The same database |
| `AUTH_SECRET` | At least 32 random characters. Without it every page answers 503 and `/api/health` fails, so a deploy missing it never goes live |
| `AUTH_PASSWORD` | The sign-in password |

Never set `LOCAL_NO_LOGIN` on Railway. (It only skips sign-in for a browser
asking for `localhost`, so a mistake there does not open the dashboard, but
it has no use on a server.)
