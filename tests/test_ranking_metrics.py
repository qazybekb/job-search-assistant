"""Ranking quality measures used by scripts/evaluate_ranking.py."""

import pytest

from agent.ranking.metrics import meets_target, pairwise_accuracy, precision_at_k, summarize


def test_precision_at_k_uses_the_highest_scores():
    scored = [(0.9, True), (0.1, True), (0.8, False), (0.7, True)]
    assert precision_at_k(scored, 2) == 0.5          # 0.9 yes, 0.8 no
    assert precision_at_k(scored, 3) == pytest.approx(2 / 3)


def test_precision_at_k_with_fewer_items_than_k_uses_all():
    assert precision_at_k([(0.5, True), (0.4, False)], 10) == 0.5


def test_precision_at_k_ties_keep_input_order():
    assert precision_at_k([(0.5, False), (0.5, True)], 1) == 0.0


def test_precision_at_k_empty_is_none():
    assert precision_at_k([], 10) is None


def test_precision_at_k_rejects_bad_k():
    with pytest.raises(ValueError):
        precision_at_k([(0.5, True)], 0)


def test_pairwise_accuracy_counts_ordered_pairs():
    # positives 0.9, 0.3; negatives 0.5, 0.1 -> pairs: (0.9>0.5) (0.9>0.1) (0.3<0.5) (0.3>0.1) = 3/4
    scored = [(0.9, True), (0.5, False), (0.3, True), (0.1, False)]
    assert pairwise_accuracy(scored) == 0.75


def test_pairwise_accuracy_ties_count_half():
    assert pairwise_accuracy([(0.5, True), (0.5, False)]) == 0.5


def test_pairwise_accuracy_needs_both_labels():
    assert pairwise_accuracy([(0.5, True), (0.4, True)]) is None
    assert pairwise_accuracy([]) is None


def test_summarize_reports_counts_and_measures():
    scored = [(s / 20, s % 2 == 0) for s in range(20)]   # 20 items, 10 positives
    out = summarize(scored, k=10)
    assert out["n"] == 20
    assert out["positives"] == 10
    assert out["top_k_hits"] == 5
    assert out["precision_at_k"] == 0.5
    assert out["k"] == 10
    assert 0.0 <= out["pairwise_accuracy"] <= 1.0


def test_summarize_empty():
    out = summarize([], k=10)
    assert out == {"n": 0, "positives": 0, "k": 10, "top_k_hits": 0,
                   "precision_at_k": None, "pairwise_accuracy": None}


def test_meets_target_needs_enough_labels():
    assert meets_target([(0.9, True)] * 9, k=10, needed=8) is None


def test_meets_target_counts_hits_in_top_k():
    good = [(1.0 - i / 100, True) for i in range(8)] + [(0.5, False), (0.4, False), (0.1, True)]
    assert meets_target(good, k=10, needed=8) is True
    bad = [(1.0 - i / 100, True) for i in range(7)] + [(0.9, False)] * 3 + [(0.1, True)]
    assert meets_target(bad, k=10, needed=8) is False
