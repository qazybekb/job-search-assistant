"""Label scored jobs by hand: "would you apply?" for a spread-out sample.

Usage:
    uv run scripts/label_jobs.py [--count N] [--seed SEED]

Loads the scored jobs that have no label yet (db.get_label_candidates, lowest
score first), picks up to --count of them spread evenly across the whole
score range, shuffles them so the order cannot reveal the ranking, and asks
about each one: [y]es / [n]o / [s]kip / [q]uit. Answers go to
db.save_job_label; scripts/evaluate_ranking.py turns the labels into ranking
quality numbers later.

--count defaults to 50. --seed defaults to none, meaning a random order each
run; give one to repeat a run exactly.
"""

import argparse
import random
import sys
from collections.abc import Callable
from pathlib import Path

from dotenv import load_dotenv

# Make the repo root importable when this file is run directly
# (uv run scripts/label_jobs.py), so `from db import ...` resolves.
_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from db import database as db  # noqa: E402

PROMPT = "Would you apply? [y]es / [n]o / [s]kip / [q]uit: "
DESCRIPTION_LIMIT = 600


def pick_spread(rows: list[dict], count: int, seed: int | None) -> list[dict]:
    """Up to `count` rows spread evenly over `rows`, in a hidden order.

    `rows` is what db.get_label_candidates() returns: sorted by score, lowest
    first. With count >= 2 the first and last row are always included, so the
    whole score range gets measured. random.Random(seed) then shuffles the
    result so the order cannot reveal the ranking.
    """
    if not rows or count <= 0:
        return []
    if count >= len(rows):
        picked = list(rows)
    elif count == 1:
        picked = [rows[len(rows) // 2]]
    else:
        last = len(rows) - 1
        picked = []
        seen: set[int] = set()
        for i in range(count):
            index = round(i * last / (count - 1))
            if index not in seen:
                seen.add(index)
                picked.append(rows[index])
    random.Random(seed).shuffle(picked)
    return picked


def format_job(job: dict, position: int, total: int) -> str:
    """A short terminal block for one job. Never shows the score."""
    description = " ".join((job.get("description") or "").split())
    if len(description) > DESCRIPTION_LIMIT:
        description = description[:DESCRIPTION_LIMIT] + "..."
    return (
        f"[{position}/{total}] {job.get('title', '')}\n"
        f"    {job.get('company', '')} - {job.get('location', '')}\n"
        f"    {job.get('url', '')}\n"
        f"    {description}\n"
    )


def label_loop(
    jobs: list[dict],
    input_fn: Callable[[str], str] = input,
    out=None,
) -> dict:
    """Ask about each job until the user quits or the input ends.

    y/yes and n/no are saved with db.save_job_label; s/skip moves on;
    q/quit, EOFError and KeyboardInterrupt stop the loop. Anything else gets
    a one-line hint and the same job is asked again. Returns
    {"yes": n, "no": n, "skipped": n}.
    """
    out = out or sys.stdout
    counts = {"yes": 0, "no": 0, "skipped": 0}
    total = len(jobs)
    for position, job in enumerate(jobs, start=1):
        out.write(format_job(job, position, total))
        while True:
            try:
                answer = input_fn(PROMPT).strip().lower()
            except (EOFError, KeyboardInterrupt):
                return counts
            if answer in ("y", "yes"):
                db.save_job_label(job["job_id"], True)
                counts["yes"] += 1
                break
            if answer in ("n", "no"):
                db.save_job_label(job["job_id"], False)
                counts["no"] += 1
                break
            if answer in ("s", "skip"):
                counts["skipped"] += 1
                break
            if answer in ("q", "quit"):
                return counts
            out.write("Please answer y, n, s or q.\n")
    return counts


def main(argv: list[str] | None = None, input_fn: Callable[[str], str] = input) -> int:
    if argv is None:
        load_dotenv()  # real command-line use only; tests pass argv explicitly
    parser = argparse.ArgumentParser(
        prog="uv run scripts/label_jobs.py",
        description=__doc__.split("\n\n")[0],
    )
    parser.add_argument("--count", type=int, default=50,
                        help="how many jobs to label this run (default 50)")
    parser.add_argument("--seed", type=int, default=None,
                        help="seed for the shuffle; omit for a random order")
    args = parser.parse_args(argv)

    candidates = db.get_label_candidates()
    if not candidates:
        totals = db.count_job_labels()
        print(f"Nothing left to label. {totals['total']} labelled, {totals['yes']} yes.")
        return 0

    counts = label_loop(pick_spread(candidates, args.count, args.seed), input_fn=input_fn)
    print(f"Saved this round: {counts['yes']} yes, {counts['no']} no, "
          f"{counts['skipped']} skipped.")
    totals = db.count_job_labels()
    print(f"{totals['total']} labelled, {totals['yes']} yes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
