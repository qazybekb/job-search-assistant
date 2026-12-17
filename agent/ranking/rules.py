"""Hard rules: reasons a job is out whatever a ranker thinks of it.

Run before any model sees the job. A rule only rejects on something the user
has confirmed; while an answer is unset the job is flagged instead.

  title       seniority and role words that never fit (intern, recruiter, ...)
  description required languages, security clearance, licences
  sponsorship the posting says it does not sponsor visas and the user needs one
  location    every country the posting names is outside the user's countries,
              or an on-site job is outside only_places (places.py)
"""

from __future__ import annotations

from dataclasses import dataclass, field

from agent.ranking.places import place_reject_reason
from agent.tools.job_classifier import local_reject
from agent.tools.job_filter import sponsorship_not_offered
from agent.tools.location import parse_location


@dataclass
class RuleResult:
    reason: str | None = None              # set when the job is rejected
    flags: list[str] = field(default_factory=list)

    @property
    def rejected(self) -> bool:
        return self.reason is not None


def location_reject_reason(location: str, work_countries: frozenset[str] | None) -> str | None:
    """Reject only when the posting names countries and none are acceptable.

    Remote postings without a country, and postings with no recognisable
    place, are kept: the rule never guesses.
    """
    if not work_countries:
        return None
    parsed = parse_location(location or "")
    if not parsed.countries:
        return None
    if parsed.countries & work_countries:
        return None
    return f"location outside your countries ({', '.join(sorted(parsed.countries))})"


def check_hard_rules(
    job: dict,
    *,
    needs_sponsorship: bool | None,
    work_countries: frozenset[str] | None,
    only_places: tuple[str, ...] = (),
) -> RuleResult:
    title = job.get("title") or ""
    description = job.get("description") or ""
    result = RuleResult(flags=list(job.get("flags") or []))

    reason = local_reject(title, description)

    no_sponsorship = sponsorship_not_offered(description)
    if no_sponsorship:
        if no_sponsorship not in result.flags:
            result.flags.append(no_sponsorship)
        if reason is None and needs_sponsorship is True:
            reason = no_sponsorship

    if reason is None:
        reason = location_reject_reason(job.get("location") or "", work_countries) or place_reject_reason(
            job.get("location") or "", bool(job.get("is_remote")), only_places
        )

    result.reason = reason
    result.flags.sort()
    return result
