"""Measure how well each job ranker matches the user's yes/no labels.

Usage:
    uv run scripts/evaluate_ranking.py [--k K] [--needed N] [--min-labels M]
                                       [--judge | --rejudge] [--json]

Reads the labelled jobs (db.get_labelled_jobs) and reports, for each ranker
(embedding, judge, title): how many labelled jobs it scored, top-k hits,
precision at k, pairwise accuracy, and whether the top k hold at least
--needed yes labels. The hard rules (agent/ranking/rules.py) run over the
same jobs too: how many yes-labelled jobs they would drop (and which ones),
and how many no-labelled ones.

The quality numbers are marked pending until at least --min-labels labels
exist; before that they are only a preview.

--judge asks the judge about labelled jobs it has not seen yet and stores the
verdicts; --rejudge asks it about all labelled jobs again. --json prints the
raw result instead of the text report.
"""

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

# Make the repo root importable when this file is run directly
# (uv run scripts/evaluate_ranking.py), so `from db import ...` resolves.
_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from db import database as db  # noqa: E402
from agent.ranking.judge import judge_batch  # noqa: E402
from agent.ranking.metrics import summarize, meets_target  # noqa: E402
from agent.ranking.rules import check_hard_rules  # noqa: E402
from config.candidate import needs_visa_sponsorship, work_countries  # noqa: E402

RANKERS = {"embedding": "embedding_score", "judge": "judge_score", "title": "title_score"}


def evaluate(
    rows: list[dict],
    k: int = 10,
    needed: int = 8,
    min_labels: int = 50,
    needs_sponsorship: bool | None = None,
    work_countries: frozenset[str] | None = None,
) -> dict:
    """How well each ranker matches the labels in `rows`, plus the hard rules.

    `rows` is what db.get_labelled_jobs() returns. Each ranker is measured
    only on the jobs it scored (a None score means it never saw the job).
    The hard rules run on every row with the user's confirmed answers.
    """
    total = len(rows)
    yes = sum(1 for row in rows if row["would_apply"])
    pending = total < min_labels
    pending_reason = (
        f"Need {min_labels} labels to judge quality; have {total}." if pending else None
    )

    rankers: dict[str, dict] = {}
    for name, column in RANKERS.items():
        scored = [(row[column], row["would_apply"]) for row in rows if row[column] is not None]
        rankers[name] = {
            **summarize(scored, k),
            "meets_target": meets_target(scored, k, needed),
        }

    rejects_yes: list[dict] = []
    rejects_no = 0
    for row in rows:
        rule = check_hard_rules(
            row, needs_sponsorship=needs_sponsorship, work_countries=work_countries
        )
        if rule.rejected:
            if row["would_apply"]:
                rejects_yes.append(
                    {"job_id": row["job_id"], "title": row["title"], "reason": rule.reason}
                )
            else:
                rejects_no += 1

    return {
        "labels": {"total": total, "yes": yes},
        "k": k,
        "needed": needed,
        "min_labels": min_labels,
        "pending": pending,
        "pending_reason": pending_reason,
        "rankers": rankers,
        "rules": {"rejects_yes": rejects_yes, "rejects_no": rejects_no},
    }


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:.1f}%"


def _target_word(meets: bool | None) -> str:
    if meets is None:
        return "not enough scored"
    return "yes" if meets else "no"


def format_report(result: dict) -> str:
    """The evaluate() result as a plain-text report."""
    labels = result["labels"]
    lines = [
        "Ranking quality against your labels",
        f"Labels: {labels['total']} total, {labels['yes']} yes, "
        f"{labels['total'] - labels['yes']} no.",
    ]
    if result["pending"]:
        lines.append(f"Result is pending: {result['pending_reason']}")
    judge_run = result.get("judge_run")
    if judge_run is not None:
        lines.append(f"Judge run: {judge_run['judged']} judged, {judge_run['errors']} errors.")
    lines.append("")
    for name, metrics in result["rankers"].items():
        lines.append(
            f"{name}: n={metrics['n']}, positives={metrics['positives']}, "
            f"top-{metrics['k']} hits {metrics['top_k_hits']}/{metrics['k']}, "
            f"precision {_pct(metrics['precision_at_k'])}, "
            f"pairwise accuracy {_pct(metrics['pairwise_accuracy'])}, "
            f"target met: {_target_word(metrics['meets_target'])}"
        )
    lines.append("")
    rules = result["rules"]
    rejects_yes = rules["rejects_yes"]
    if rejects_yes:
        lines.append(
            f"The hard rules would drop {len(rejects_yes)} job(s) you would apply to:"
        )
        for item in rejects_yes:
            lines.append(f"  - {item['title']}: {item['reason']}")
    else:
        lines.append("The hard rules would drop none of the jobs you would apply to.")
    lines.append(
        f"The hard rules would drop {rules['rejects_no']} job(s) you would not apply to."
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        load_dotenv()  # real command-line use only; tests pass argv explicitly
    parser = argparse.ArgumentParser(
        prog="uv run scripts/evaluate_ranking.py",
        description=__doc__.split("\n\n")[0],
    )
    parser.add_argument("--k", type=int, default=10,
                        help="how many top jobs to measure (default 10)")
    parser.add_argument("--needed", type=int, default=8,
                        help="yes labels the top k must hold to meet the target (default 8)")
    parser.add_argument("--min-labels", type=int, default=50,
                        help="labels needed before the numbers mean anything (default 50)")
    parser.add_argument("--judge", action="store_true",
                        help="run the judge on labelled jobs with no judge_score yet")
    parser.add_argument("--rejudge", action="store_true",
                        help="run the judge on all labelled jobs")
    parser.add_argument("--json", action="store_true",
                        help="print the result as JSON instead of the text report")
    args = parser.parse_args(argv)

    rows = db.get_labelled_jobs()
    if not rows:
        print("No labelled jobs yet. Run `uv run scripts/label_jobs.py` first.")
        return 0

    judge_run: dict[str, int] | None = None
    if args.judge or args.rejudge:
        picked = rows if args.rejudge else [r for r in rows if r.get("judge_score") is None]
        verdicts = judge_batch(picked)
        ok_count = 0
        error_count = 0
        for row, verdict in zip(picked, verdicts):
            if verdict.get("status") == "ok":
                db.store_judge_verdict(row["job_id"], verdict)
                row["judge_score"] = verdict["score"]
                ok_count += 1
            else:
                error_count += 1
        judge_run = {"judged": ok_count, "errors": error_count}

    result = evaluate(rows, args.k, args.needed, args.min_labels,
                      needs_visa_sponsorship(), work_countries())
    if judge_run is not None:
        result["judge_run"] = judge_run

    if args.json:
        print(json.dumps(result, indent=2, default=str))
    else:
        print(format_report(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
