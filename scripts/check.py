"""Check that everything is ready, and say what to fix.

    uv run scripts/check.py

Checks the profile (every mistake, with its file and setting), the resume
PDFs, .env, the DeepSeek key (only that one is there: it is never printed or
sent anywhere), the database and the dashboard settings. Makes no changes.
"""

import os
import sys

import _bootstrap

_bootstrap.ensure_venv()

OK, WARN, FAIL = "ok  ", "note", "FIX "


FEW_SKILLS = 5   # fewer built-in skills than this in all resumes: the list does not fit


def _built_in_skills_in_resumes(profile):
    """The built-in skills found in the resumes, or None if they cannot be read."""
    try:
        from agent.tools.skills_extractor import get_resume_skills

        return set().union(*(get_resume_skills(r.name) for r in profile.resumes))
    except Exception:  # noqa: BLE001 - an unreadable PDF is reported elsewhere
        return None


def main() -> int:
    _bootstrap.load_env()
    from config.profile import format_problems, profile_dir, validate_profile

    root = _bootstrap.ROOT
    failures = 0

    def report(status: str, text: str) -> None:
        nonlocal failures
        failures += status == FAIL
        print(f"[{status}] {text}")

    # Profile
    folder = profile_dir()
    profile, problems = validate_profile(folder)
    if profile is None:
        report(FAIL, format_problems(problems, folder) if folder.is_dir()
               else f"No profile folder at {folder}. Run: uv run scripts/setup.py (or /setup in Claude Code).")
    else:
        names = ", ".join(r.name for r in profile.resumes)
        boards = sum(len(v or []) for v in profile.boards.values())
        report(OK, f"Profile {folder.name}/: {len(profile.search_words)} search words, "
                   f"{len(profile.resumes)} resume(s) ({names}), {boards} company boards, "
                   f"job sites: {', '.join(profile.job_sites) or 'none'}.")
        limit = profile.max_jobs_to_model
        report(OK, "Most jobs sent to the language model per run: " + ("unlimited" if limit is None else str(limit)))
        example_pdfs = {p.read_bytes() for p in (root / "profile.example" / "resumes").glob("*.pdf")}
        if any(r.file.read_bytes() in example_pdfs for r in profile.resumes):
            report(WARN, "Your resumes are still the example ones (Jordan Example). Make the profile yours "
                         "with /setup in Claude Code, or by editing profile/.")
        for p in profile.warnings:
            report(WARN, str(p))
        if profile.skills is None:
            found = _built_in_skills_in_resumes(profile)
            if found is not None and len(found) < FEW_SKILLS:
                report(WARN, f"Your resumes mention only {len(found)} of the built-in skills (technology, data "
                             "and analytics), so skill matching will not help you. Add a 'skills:' list with "
                             "the skills of your field to profile/search.yaml (see the example there).")

    # Keys and database
    env = root / ".env"
    if not env.exists():
        report(FAIL, "No .env file. Run: uv run scripts/setup.py")
    if os.environ.get("DEEPSEEK_API_KEY"):
        report(OK, "A DeepSeek key is set in .env (not shown).")
    else:
        report(FAIL, "No DeepSeek key: open .env and put your own key after DEEPSEEK_API_KEY= "
                     "(https://platform.deepseek.com). `search.py --dry-run` works without it.")
    if not os.environ.get("DATABASE_URL"):
        report(FAIL, "No DATABASE_URL in .env. Run: uv run scripts/setup.py")
    else:
        try:
            from db.database import _migration_files, connect

            with connect() as conn:
                exists = conn.execute("SELECT to_regclass('schema_migrations') AS t").fetchone()["t"]
                done = {r["version"] for r in conn.execute("SELECT version FROM schema_migrations")} if exists else set()
            pending = [path.name for version, path in _migration_files() if version not in done]
            if pending:
                report(FAIL, f"The database needs updating ({', '.join(pending)}). Run: uv run scripts/setup.py")
            else:
                report(OK, "The database answers and is up to date.")
        except Exception as e:  # noqa: BLE001 - any failure is reported, not raised
            first = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
            report(FAIL, f"Cannot reach the database: {first}\n"
                         "       Is it running? With Docker: docker compose up -d db")

    # Dashboard
    web_env = root / "web" / ".env.local"
    if not web_env.exists():
        report(FAIL, "No web/.env.local (the dashboard's settings). Run: uv run scripts/setup.py")
    elif not (root / "web" / "node_modules").exists():
        report(FAIL, "The dashboard's packages are not installed. Run: uv run scripts/setup.py")
    else:
        report(OK, "Dashboard settings and packages are in place.")

    print()
    if failures:
        print(f"{failures} thing(s) to fix (marked FIX above).")
        return 1
    print("All set. Next: uv run scripts/search.py --dry-run")
    return 0


if __name__ == "__main__":
    sys.exit(main())
