"""Add company career pages to your profile, without knowing how they work.

    uv run scripts/companies.py add ADDRESS_OR_NAME [more ...]
        ADDRESS: paste the address of a company's career page, or of one of
                 its jobs, from your browser.
        NAME:    a company name, like Stripe or "Capital One".
        The tool finds the hiring system and the company's name in it, reads
        the jobs once to count them (the language model is not used), and adds
        the company to profile/companies.yaml. Oracle and Workday sites are
        big and slow to read, so for them it asks only for the first page.

    uv run scripts/companies.py suggest            the fields with starter lists
    uv run scripts/companies.py suggest FIELD      the companies of one field
    uv run scripts/companies.py suggest FIELD --add   add them all

    uv run scripts/companies.py list               the companies in your profile

companies.yaml keeps your comments and layout; only new lines are added.
"""

import argparse
import os
import sys

import _bootstrap

_bootstrap.ensure_venv()

HAND_WAY = (
    "Do it by hand: open the company's career page in your browser, click one job, and copy\n"
    "the address from the address bar. Then run:\n"
    '    uv run scripts/companies.py add "THE ADDRESS YOU COPIED"\n'
    "This tool can read career pages whose job addresses contain: {domains}.\n"
    "If the address contains none of them, the company uses a system this tool cannot read yet."
)


def _hand_way() -> str:
    from agent.company_finder import SYSTEMS

    return HAND_WAY.format(domains=", ".join(s.domain for s in SYSTEMS.values()))


def _places(found) -> str:
    """" in Austin, TX; Berlin" (long place names are cut)."""
    short = [p if len(p) <= 40 else p[:37] + "..." for p in found.places]
    return f" in {'; '.join(short)}" if short else ""


def _command_for(board) -> str:
    return f'uv run scripts/companies.py add "{board.address}"'


JOB_SITE = (
    "{site} is a job site that shows many companies' jobs, not a company's own career page,\n"
    "so nothing was looked up. Open the job there, follow its \"apply on company website\" link,\n"
    "and copy the address of the page that opens. Then run:\n"
    '    uv run scripts/companies.py add "THE ADDRESS YOU COPIED"'
)


def _show_found(found, indent: str = "  ") -> None:
    """One found board: system, name, jobs, places, example titles, and the command that adds it."""
    print(f"{indent}{found.board.label} \"{found.board.name}\": {found.jobs} open jobs{_places(found)}")
    if found.titles:
        print(f"{indent}   for example: {'; '.join(found.titles)}")
    print(f"{indent}   {_command_for(found.board)}")


def _profile_or_explain():
    """The checked profile, or None after saying what to fix."""
    from config.profile import format_problems, profile_dir, validate_profile

    folder = profile_dir()
    if not folder.is_dir():
        print(f"No profile folder at {folder}. Create it first: uv run scripts/setup.py", file=sys.stderr)
        return None
    profile, problems = validate_profile(folder)
    if profile is None:
        print(format_problems(problems, folder), file=sys.stderr)
        print("Fix these first, then run this command again.", file=sys.stderr)
    return profile


REFUSED = (
    "  {site} would not let this tool in just now: {why}.\n"
    "  Some sites do this at some hours and answer at others. It was not added, so your\n"
    "  searches do not fail on it. Try this command again later. If you want it tried on\n"
    "  every search anyway, add this line by hand to the {key}: list in {folder}/companies.yaml:\n"
    "      - {entry}"
)


def _count_jobs(board, profile) -> bool:
    """Read the board once, as a search would, and say what it holds. False when it cannot be added."""
    from agent.company_finder import read_board

    print("  Reading it once, as a search would (the language model is not used)...", flush=True)
    reading = read_board(board, profile.skip_companies)
    if reading.error and not reading.partial:
        print(f"  It could not be read: {reading.error}\n"
              "  It was not added. Check the address, or try again later: some sites refuse\n"
              "  when they are asked too often.")
        return False
    note = " (only part of it could be read this time)" if reading.partial else ""
    print(f"  {reading.jobs:,} open jobs; {reading.passed:,} pass your free filters{note}.")
    if reading.titles:
        print("  For example: " + "; ".join(reading.titles))
    if reading.jobs == 0:
        print("  It has no open jobs right now. It is still added, and read again on every search.")
    return True


def _look_quickly(board, profile) -> bool:
    """For Oracle and Workday, whose readers ask once more for every job: one
    request for the first page and the total. False when it cannot be added."""
    from agent.company_finder import ProbeError, Refused, WrongSite, entry_text, look_at

    print("  Asking it once for its first page of jobs...", flush=True)
    try:
        found = look_at(board)
    except Refused as e:
        why = ('it showed a "checking your browser" page, which lets only web browsers in' if e.browser_check
               else str(e))
        print(REFUSED.format(site=f"{board.label} {board.name}", why=why, key=board.system,
                             folder=profile.folder.name, entry=entry_text(board)))
        return False
    except WrongSite as e:
        print(f"  It was not added: {e}.\n"
              "  The address may be cut short or mistyped. Its main career site is added with:\n"
              f"    {_command_for(e.board)}")
        return False
    except ProbeError as e:
        print(f"  It could not be read: {board.label} {board.name}: {e}\n"
              "  It was not added. Check the address, or try again later.")
        return False
    if found is None:
        print("  No career site answers at this address (HTTP 404). It was not added. Check the address.")
        return False
    print(f"  {found.jobs:,} open jobs. This is a big system that is read a part at a time, so see how many\n"
          "  fit you with: uv run scripts/search.py --dry-run")
    if found.titles:
        print("  For example: " + "; ".join(found.titles))
    if found.jobs == 0:
        print("  It has no open jobs right now. It is still added, and read again on every search.")
    return True


def _add_one(board, profile) -> bool:
    """Look at the board, then add it. True when added (or already there)."""
    from agent.company_finder import (SYSTEMS, CompaniesFileError, add_boards, already_listed, current_entries,
                                      entry_text)

    print(f"  {board.label} career page: {board.address}")
    try:
        if already_listed(board, current_entries(profile.folder)):
            print(f"  Already in your list ({board.system}: {board.name}). Nothing changed.")
            return True
    except CompaniesFileError as e:
        print(f"  {e}")
        return False
    look = _look_quickly if SYSTEMS[board.system].one_request_per_job else _count_jobs
    if not look(board, profile):
        return False
    if board.name.lower() in profile.skip_companies:
        print(f"  Note: {board.name} is in your skip_companies, so its jobs will be skipped.")
    try:
        added, _already = add_boards(profile.folder, [board])
    except CompaniesFileError as e:
        print(f"  {e}")
        return False
    if added:
        print(f"  Added to {profile.folder.name}/companies.yaml, in the list {board.system}: {entry_text(board)}")
    return True


def _resolve_address(text: str) -> list:
    """The boards an address leads to; prints what it does."""
    from urllib.parse import urlsplit

    from agent.company_finder import PRIVATE, find_on_page, job_site, name_guesses, private_host, recognise

    site = job_site(text)
    if site:
        print("  " + JOB_SITE.format(site=site).replace("\n", "\n  "))
        return []
    board = recognise(text)
    if board:
        return [board]
    host = urlsplit(text if "://" in text else "https://" + text).hostname or ""
    if private_host(host):
        print("  " + PRIVATE.format(host=host))
        return []
    print("  Not a career page address this tool knows. Reading that one page to look for links...", flush=True)
    result = find_on_page(text)
    if not result.problem:
        return result.boards
    print(f"  {result.problem}")
    guesses = name_guesses(host)
    if guesses:
        # The name in the site's address is often the name on its hiring system
        # too, but only often: what is found is shown, never added by itself.
        print("  Trying the name from the address instead.")
        return _resolve_name(guesses[0], quiet_when_missing=True, guessed=True)
    print("  " + _hand_way().replace("\n", "\n  "))
    return []


def _resolve_name(name: str, quiet_when_missing: bool = False, guessed: bool = False) -> list:
    """The board to add for a name: one only when a single match is not in doubt.

    guessed: the name was taken from an address, not typed, so a match is
    shown with its command instead of added.
    """
    from agent.company_finder import SYSTEMS, doubt, search_name

    systems = [s.label for s in SYSTEMS.values() if s.by_name and s.probe]
    print(f"  Looking for career pages named like \"{name}\" on {', '.join(systems)}...", flush=True)
    result = search_name(name)
    if result.could_not_ask:
        print(f"  Could not ask: {', '.join(result.could_not_ask)}.")
    if len(result.found) == 1:
        found = result.found[0]
        why = ("the name was guessed from the address, so it may be another company" if guessed
               else doubt(found, name))
        if why:
            print(f"  Found one career page, but it was not added: {why}.\n"
                  "  Look at the jobs; if it is the right company, add it with the command below:")
            _show_found(found)
            return []
        print(f"  Found one: {found.board.label} \"{found.board.name}\", {found.jobs} open jobs{_places(found)}.")
        print("  If this is a different company with the same name, delete it from companies.yaml.")
        return [found.board]
    if result.found:
        print(f"  Found {len(result.found)} career pages named like \"{name}\". They may be different "
              "companies,\n  so none was added. Look at the jobs, then add the right one:")
        for i, found in enumerate(result.found, 1):
            print(f"  {i}.", end="")
            _show_found(found, indent=" ")
        return []
    if result.empty:
        names = ", ".join(f"{b.label} \"{b.name}\"" for b in result.empty)
        print(f"  Found only career pages with no open jobs now: {names}. Nothing was added.")
        for board in result.empty:
            print(f"     {_command_for(board)}")
        return []
    print(f"  No career page named like \"{name}\" was found.")
    if not quiet_when_missing:
        print("  The company may use another name there, or a system that cannot be searched by name\n"
              "  (like Workday). Try the address of its career page instead, for example:\n"
              "    uv run scripts/companies.py add https://www.example.com/careers")
    print("  " + _hand_way().replace("\n", "\n  "))
    return []


def cmd_add(args) -> int:
    from agent.company_finder import looks_like_address

    profile = _profile_or_explain()
    if profile is None:
        return 2
    failed = 0
    for text in args.items:
        print(f"\n{text}")
        boards = _resolve_address(text) if looks_like_address(text) else _resolve_name(text)
        if not boards:
            failed += 1
            continue
        if len(boards) > 1:
            print(f"  This page links to {len(boards)} career pages. Add the right one:")
            for board in boards:
                print(f"    {board.label} \"{board.name}\": {_command_for(board)}")
            failed += 1
            continue
        if not _add_one(boards[0], profile):
            failed += 1
    print()
    if failed < len(args.items):
        print("Next: uv run scripts/search.py --dry-run shows how many jobs a search would send to the\n"
              "model and what it would cost. Your free filters and max_jobs_to_model_per_run still apply.")
    return 1 if failed else 0


def cmd_list(_args) -> int:
    from agent.company_finder import SYSTEMS, Board, CompaniesFileError, current_entries
    from config.profile import profile_dir

    folder = profile_dir()
    try:
        entries = current_entries(folder)
    except CompaniesFileError as e:
        print(e, file=sys.stderr)
        return 2
    total = 0
    lines = []
    for key, system in SYSTEMS.items():
        listed = entries.get(key) or []
        listed = [x for x in (listed if isinstance(listed, list) else [listed]) if x not in (None, "")]
        if not listed:
            continue
        total += len(listed)
        names = []
        for x in listed:
            names.append(Board(key, x).name if isinstance(x, (str, dict)) else str(x))
        lines.append(f"  {system.label} ({len(listed)}): {', '.join(names)}")
    print(f"Companies in {folder.name}/companies.yaml: {total}")
    print("\n".join(lines) if lines else "  none yet. Add some: uv run scripts/companies.py suggest")
    skip = entries.get("skip_companies") or []
    if skip:
        print(f"Skipped companies: {', '.join(str(s) for s in (skip if isinstance(skip, list) else [skip]))}")
    return 0


def _show_fields(company_list) -> None:
    dates = sorted({c.checked for c in company_list.companies if c.checked})
    when = f" (checked on {dates[-1]})" if dates else ""
    print(f"Starter lists of companies, by field{when}:")
    for key, desc in company_list.fields.items():
        print(f"  {key:<12} {desc} ({len(company_list.in_field(key))} companies)")
    print("\nShow one:  uv run scripts/companies.py suggest healthcare")


def _check(company_list, field) -> int:
    """Reread the list slowly and report entries that no longer work: one light
    request a company where the system allows it, else the project's reader."""
    import time

    from agent.company_finder import PAUSE, check_board
    from config.profile import EXAMPLE_PROFILE_DIR, PROFILE_ENV, reset_profile

    # Count with the example profile: the check is about the list, not about you.
    os.environ[PROFILE_ENV] = str(EXAMPLE_PROFILE_DIR)
    reset_profile()
    companies = company_list.in_field(field) if field else list(company_list.companies)
    dead = []
    for i, c in enumerate(companies):
        if i:
            time.sleep(PAUSE)
        reading = check_board(c.board)
        if reading.error and not reading.partial:
            status = f"DEAD: {reading.error}"
            dead.append(c.name)
        elif reading.jobs == 0:
            status = "no open jobs now"
            dead.append(c.name)
        else:
            status = f"{reading.jobs} jobs (was {c.jobs} on {c.checked})" + (" partly read" if reading.partial else "")
        print(f"  {c.name:<32} {c.board.system:<11} {status}", flush=True)
    print(f"\n{len(companies) - len(dead)} of {len(companies)} work." + (f" Check: {', '.join(dead)}" if dead else ""))
    return 1 if dead else 0


def cmd_suggest(args) -> int:
    from agent.company_finder import CompaniesFileError, add_boards, current_entries, already_listed, load_company_list

    company_list = load_company_list()
    field = None
    if args.field:
        field = company_list.field_key(args.field)
        if field is None:
            print(f"'{args.field}' is not one of the fields. Use one of: {', '.join(company_list.fields)}",
                  file=sys.stderr)
            return 2
    if args.check:
        return _check(company_list, field)
    if field is None:
        _show_fields(company_list)
        return 0

    profile = _profile_or_explain() if args.add else None
    if args.add and profile is None:
        return 2
    from config.profile import profile_dir

    folder = profile.folder if profile else profile_dir()
    try:
        entries = current_entries(folder) if folder.is_dir() else {}
    except CompaniesFileError as e:
        print(e, file=sys.stderr)
        return 2
    companies = company_list.in_field(field)
    print(f"{company_list.fields[field]}: {len(companies)} companies\n")
    print(f"  {'Company':<30} {'System':<12} {'Places':<10} {'Open jobs':>9}  {'Checked':<10}")
    for c in companies:
        mine = "  in your list" if already_listed(c.board, entries) else ""
        print(f"  {c.name:<30} {c.board.label:<12} {', '.join(c.places):<10} {c.jobs:>9}  {c.checked:<10}{mine}")
    if not args.add:
        print(f"\nAdd them all:  uv run scripts/companies.py suggest {field} --add\n"
              "Add one:       uv run scripts/companies.py add \"COMPANY NAME OR ADDRESS\"")
        return 0

    try:
        added, already = add_boards(profile.folder, [c.board for c in companies])
    except CompaniesFileError as e:
        print(f"\n{e}", file=sys.stderr)
        return 1
    jobs = sum(c.jobs for c in companies if any(c.board.same_as(b) for b in added))
    checked = max((c.checked for c in companies), default="")
    print(f"\nAdded {len(added)} companies to {profile.folder.name}/companies.yaml"
          + (f" ({len(already)} were already there)" if already else "") + ".")
    if added:
        limit = profile.max_jobs_to_model
        limit_text = "unlimited" if limit is None else str(limit)
        print(f"They had about {jobs:,} open jobs in all when checked on {checked}. Most will not reach the\n"
              "language model: your free filters (countries, skip_titles and the others in search.yaml)\n"
              f"drop many for free, and at most max_jobs_to_model_per_run (now {limit_text}) are sent to the\n"
              "model in one run; the rest wait for the next run.\n"
              "See the real numbers and the cost first: uv run scripts/search.py --dry-run")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Add company career pages to your profile.")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="add companies by career page address or by name")
    add.add_argument("items", nargs="+", metavar="ADDRESS_OR_NAME")
    sug = sub.add_parser("suggest", help="starter lists of companies by field")
    sug.add_argument("field", nargs="?")
    sug.add_argument("--add", action="store_true", help="add every company of the field")
    sug.add_argument("--check", action="store_true", help=argparse.SUPPRESS)
    sub.add_parser("list", help="the companies in your profile")
    args = parser.parse_args(argv)

    os.environ.setdefault("LOG_LEVEL", "WARNING")
    from config.logging_config import setup_logging

    setup_logging()
    return {"add": cmd_add, "suggest": cmd_suggest, "list": cmd_list}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
