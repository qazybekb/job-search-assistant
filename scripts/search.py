"""Run a job search, or estimate what one would cost.

    uv run scripts/search.py              find, filter, rank and shortlist jobs
    uv run scripts/search.py --dry-run    count jobs and estimate the cost; the
                                          language model is not called and
                                          nothing is saved

The search uses your profile (profile/) and your DeepSeek key in .env.
"""

import argparse
import os
import sys

import _bootstrap

_bootstrap.ensure_venv()


def _print_estimate(est) -> None:
    from agent import cost

    print("\nBoards read:")
    for b in est.boards:
        status = f"  FAILED: {b.error}" if b.error else ""
        later = f", {b.left} not read yet (next run)" if b.left else ""
        print(f"  {b.name:<45} {b.read:>5} new jobs, {b.to_model:>5} passed the free filters{later}{status}")
    print(f"\nJobs that passed the free filters: {est.to_model}")
    if est.limit is None:
        print("Limit (max_jobs_to_model_per_run): unlimited")
    else:
        print(f"Limit (max_jobs_to_model_per_run): {est.limit}")
    print(f"Would be sent to the language model this run: {est.sent}")
    if est.left:
        print(f"Left for later runs (over the limit): {est.left}")
    print(f"Estimated tokens: {est.tokens_in:,} in, {est.tokens_out:,} out")
    peak_now = cost.is_peak()
    print(f"Estimated cost: ${est.cost(peak=False):.4f} off-peak, ${est.cost(peak=True):.4f} at peak "
          f"(now is {'peak' if peak_now else 'off-peak'}; peak is 01:00-04:00 and 06:00-10:00 UTC on weekdays).")
    print(f"This is an upper bound: cached input costs less. A real run of {cost.MEASURED_RUN['jobs']:,} jobs "
          f"cost ${cost.MEASURED_RUN['dollars']:.2f}.")
    print(f"Prices: deepseek-flash, {cost.PRICE_DATE}, {cost.PRICE_URL}")
    for note in est.notes:
        print(f"Note: {note}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run a job search with your profile.")
    parser.add_argument("--dry-run", action="store_true",
                        help="count jobs and estimate the cost without calling the model or saving anything")
    parser.add_argument("--no-database", action="store_true",
                        help="with --dry-run: do not read the database (every job counts as new)")
    args = parser.parse_args(argv)

    _bootstrap.load_env()
    from config.logging_config import setup_logging
    from config.profile import ProfileError, get_profile

    try:
        get_profile()
    except ProfileError as e:
        print(e, file=sys.stderr)
        return 2

    if args.dry_run:
        os.environ.setdefault("LOG_LEVEL", "WARNING")
        setup_logging()
        from agent.cost import estimate_run

        print("Reading the job boards in your profile (this can take a few minutes)...")
        _print_estimate(estimate_run(use_database=not args.no_database))
        return 0

    if not os.environ.get("DEEPSEEK_API_KEY"):
        print("No DeepSeek key found. Open the file .env in this folder and put your own key after\n"
              "DEEPSEEK_API_KEY= (get one at https://platform.deepseek.com). Never share .env.",
              file=sys.stderr)
        return 2
    if not os.environ.get("DATABASE_URL"):
        print("No DATABASE_URL in .env. Run: uv run scripts/setup.py", file=sys.stderr)
        return 2

    from agent import worker

    code = worker.main(["run"])
    if code == 0:
        print("\nDone. See the results with:  uv run scripts/dashboard.py")
    return code


if __name__ == "__main__":
    sys.exit(main())
