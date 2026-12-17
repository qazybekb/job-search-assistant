"""Pure functions that measure how well a job ranking matches the user's yes/no labels.

Input everywhere is ``scored``: a list of ``(score, label)`` pairs where a
label of ``True`` means the user would apply to that job.
"""

ScoredItem = tuple[float, bool]


def precision_at_k(scored: list[ScoredItem], k: int) -> float | None:
    """Fraction of True labels among the top k items, highest score first.

    Sorting is stable: equal scores keep their input order. Fewer items than
    k means all items are used. Returns None for an empty list and raises
    ValueError when k < 1.
    """
    if k < 1:
        raise ValueError("k must be at least 1")
    if not scored:
        return None
    top = sorted(scored, key=lambda item: item[0], reverse=True)[:k]
    return sum(label for _, label in top) / len(top)


def pairwise_accuracy(scored: list[ScoredItem]) -> float | None:
    """Mean score over every (positive, negative) pair.

    A pair counts 1.0 when the positive's score is higher, 0.5 when the
    scores are equal, and 0.0 when the positive's score is lower. Returns
    None when there are no positives or no negatives.
    """
    positives = [score for score, label in scored if label]
    negatives = [score for score, label in scored if not label]
    if not positives or not negatives:
        return None
    total = 0.0
    pairs = 0
    for pos in positives:
        for neg in negatives:
            pairs += 1
            if pos > neg:
                total += 1.0
            elif pos == neg:
                total += 0.5
    return total / pairs


def summarize(scored: list[ScoredItem], k: int = 10) -> dict[str, int | float | None]:
    """Counts and quality measures for one ranking, cut off at top k."""
    top = sorted(scored, key=lambda item: item[0], reverse=True)[:k]
    return {
        "n": len(scored),
        "positives": sum(1 for _, label in scored if label),
        "k": k,
        "top_k_hits": sum(1 for _, label in top if label),
        "precision_at_k": precision_at_k(scored, k),
        "pairwise_accuracy": pairwise_accuracy(scored),
    }


def meets_target(scored: list[ScoredItem], k: int = 10, needed: int = 8) -> bool | None:
    """Whether the top k items contain at least ``needed`` True labels.

    Returns None when there are fewer than k items to rank.
    """
    if len(scored) < k:
        return None
    top = sorted(scored, key=lambda item: item[0], reverse=True)[:k]
    return sum(1 for _, label in top if label) >= needed
