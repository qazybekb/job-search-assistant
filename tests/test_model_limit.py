"""The limit on jobs sent to the language model per run, and the cost estimate.

No model is called: the classifier is replaced by a function that counts.
"""

from datetime import datetime, timezone

import pytest

from agent.nodes import scrape
from agent.nodes.scrape import OVER_LIMIT_REASON, BoardResult, classify_candidates, fair_share


def _jobs(board, n):
    return [{"url": f"https://{board}.example.com/{i}", "title": f"Data Analyst {i}", "company": board,
             "description": "SQL"} for i in range(n)]


def test_fair_share_takes_one_from_each_board_in_turn():
    taken, left = fair_share([["a1", "a2", "a3", "a4"], ["b1"], ["c1", "c2"]], 5)
    assert taken == ["a1", "b1", "c1", "a2", "c2"]
    assert left == ["a3", "a4"]


def test_fair_share_without_a_limit_takes_everything():
    assert fair_share([["a1", "a2"], ["b1"]], None) == (["a1", "a2", "b1"], [])
    assert fair_share([["a1"]], 0) == ([], ["a1"])


def test_jobs_over_the_limit_are_not_sent_and_wait_for_the_next_run(monkeypatch, caplog):
    sent = []

    def fake_classify(jobs, label):
        sent.extend(jobs)
        return list(jobs), []

    monkeypatch.setattr(scrape, "classify_jobs", fake_classify)
    results = [BoardResult("greenhouse", "big", passed=_jobs("big", 10)),
               BoardResult("ashby", "small", passed=_jobs("small", 2))]
    out = classify_candidates(results, 4)
    assert len(sent) == 4 and out["sent"] == 4
    assert sum(1 for j in sent if j["company"] == "small") == 2      # the small board is not crowded out
    assert out["over_limit"] == 8
    over = [r for r in out["rejected"] if r["reason"] == OVER_LIMIT_REASON]
    assert len(over) == 8 and all(r["retry"] for r in over)
    assert "8 jobs left for the next run" in caplog.text


def test_scrape_node_stores_nothing_over_the_limit(monkeypatch, boards_profile, tmp_path):
    stored = []
    monkeypatch.setattr(scrape, "cleanup_old_data", lambda: None)
    monkeypatch.setattr(scrape, "get_existing_job_urls", lambda: set())
    monkeypatch.setattr(scrape, "get_blacklisted_companies", lambda: set())
    monkeypatch.setattr(scrape, "insert_rejected_jobs", lambda rows: stored.extend(rows))
    monkeypatch.setattr(scrape, "_record_board", lambda *a: None)
    monkeypatch.setattr(scrape, "classify_jobs", lambda jobs, label: (list(jobs), []))
    monkeypatch.setattr(scrape, "scrape_jobspy", lambda *a: (_jobs("site", 7), []))
    from config.profile import get_profile

    folder = boards_profile()
    text = (folder / "search.yaml").read_text(encoding="utf-8").replace("max_jobs_to_model_per_run: 300",
                                                       "max_jobs_to_model_per_run: 3")
    (folder / "search.yaml").write_text(text, encoding="utf-8")
    from config.profile import reset_profile
    reset_profile()
    assert get_profile().max_jobs_to_model == 3
    result = scrape.scrape_node({"search_queries": ["Data Analyst"], "location": "United States"})
    assert len(result["raw_jobs"]) == 3
    assert result["over_limit"] == 4 and result["retry_count"] == 4
    assert stored == []                                   # seen again next run


def test_peak_hours():
    from agent.cost import is_peak

    assert is_peak(datetime(2026, 12, 16, 7, 30, tzinfo=timezone.utc))        # Wednesday 07:30 UTC
    assert not is_peak(datetime(2026, 12, 16, 5, 0, tzinfo=timezone.utc))
    assert not is_peak(datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc))
    assert not is_peak(datetime(2026, 12, 19, 7, 30, tzinfo=timezone.utc))    # Saturday


def test_cost_per_job_matches_the_measured_size():
    from agent.cost import OUTPUT_TOKENS_PER_JOB, dollars, input_tokens
    from agent.tools.job_classifier import build_user_message, system_prompt

    tokens = input_tokens(system_prompt(), build_user_message("Data Analyst", "x" * 3000))
    assert 900 <= tokens <= 1400                     # about 480 for the prompt + 750 for 3000 characters
    per_thousand = dollars(tokens * 1000, OUTPUT_TOKENS_PER_JOB * 1000, peak=False)
    assert per_thousand == pytest.approx((tokens * 0.15 + 55 * 0.60) / 1000)
    assert dollars(1_000_000, 0, peak=True) == pytest.approx(0.30)


def test_dry_run_counts_without_calling_the_model(monkeypatch):
    from agent import cost
    from agent.tools import job_classifier

    monkeypatch.setattr(job_classifier, "classify_batch", lambda jobs: pytest.fail("model called"))
    results = [BoardResult("greenhouse", "airbnb", passed=_jobs("a", 5), rejected=[{"url": "r"}]),
               BoardResult("jobspy", "indeed", passed=_jobs("b", 400))]
    monkeypatch.setattr(scrape, "collect_candidates", lambda *a, **k: (results, []))
    est = cost.estimate_run(use_database=False)
    assert est.to_model == 405 and est.limit == 300
    assert est.sent == 300 and est.left == 105
    assert est.boards[0].read == 6 and est.boards[0].to_model == 5
    assert est.tokens_out == 300 * 55
    assert 0 < est.cost(peak=False) < est.cost(peak=True)
    assert any("database" in n for n in est.notes)


# --- Titles that match go first --------------------------------------------------

def _titled(board, *titles):
    return [{"url": f"https://{board}.example.com/{i}", "title": t, "company": board, "description": "x"}
            for i, t in enumerate(titles)]


def _boards():
    # The example profile searches for "Data Analyst"; "Cook" and "Nurse Practitioner" do not match.
    return [BoardResult("greenhouse", "clinic", passed=_titled("clinic", "Nurse Practitioner", "Cook", "Cook 2", "Data Analyst")),
            BoardResult("greenhouse", "bank", passed=_titled("bank", "Data Analyst II", "Teller", "Data Analyst III")),
            BoardResult("lever", "shop", passed=_titled("shop", "Cashier", "Stock Clerk"))]


def _titles(jobs):
    return [j["title"] for j in jobs]


def test_matching_titles_take_the_places_first_shared_by_board():
    taken, left = scrape.choose_for_model(_boards(), 5)
    # Round 1, fairly by board: clinic, bank, bank. Round 2: clinic, bank, shop in turn.
    assert _titles(taken) == ["Data Analyst", "Data Analyst II", "Data Analyst III", "Nurse Practitioner", "Teller"]
    assert _titles(left) == ["Cashier", "Cook", "Stock Clerk", "Cook 2"]
    assert len(taken) + len(left) == 9                     # nothing is turned away


def test_with_few_places_matching_titles_are_still_shared_by_board():
    taken, _left = scrape.choose_for_model(_boards(), 2)
    assert _titles(taken) == ["Data Analyst", "Data Analyst II"]


def test_without_a_limit_everything_is_taken():
    taken, left = scrape.choose_for_model(_boards(), None)
    assert len(taken) == 9 and left == []
    assert _titles(taken)[:3] == ["Data Analyst", "Data Analyst II", "Data Analyst III"]


def test_without_wanted_titles_it_is_the_plain_fair_share(monkeypatch):
    monkeypatch.setattr(scrape, "wanted_titles", lambda: [])
    taken, left = scrape.choose_for_model(_boards(), 4)
    assert (taken, left) == fair_share([r.passed for r in _boards()], 4)


def test_resume_target_roles_count_as_wanted_titles():
    from config.profile import get_profile

    titles = scrape.wanted_titles()
    profile = get_profile()
    assert set(profile.search_words) <= set(titles)
    assert {role for r in profile.resumes for role in r.target_roles} <= set(titles)


def test_the_practice_run_and_the_real_run_choose_the_same_jobs(monkeypatch):
    from agent import cost
    from agent.tools import job_classifier

    estimated, sent = [], []
    real_message = job_classifier.build_user_message
    monkeypatch.setattr(job_classifier, "build_user_message",
                        lambda title, description: estimated.append(title) or real_message(title, description))
    monkeypatch.setattr(job_classifier, "classify_batch", lambda jobs: pytest.fail("model called"))
    monkeypatch.setattr(scrape, "collect_candidates", lambda *a, **k: (_boards(), []))
    monkeypatch.setattr(scrape, "classify_jobs", lambda jobs, label: sent.extend(jobs) or ([], []))
    import dataclasses

    import config.profile

    five = dataclasses.replace(config.profile.get_profile(), max_jobs_to_model=5)
    monkeypatch.setattr(config.profile, "get_profile", lambda: five)
    monkeypatch.setattr(scrape, "get_profile", lambda: five)

    est = cost.estimate_run(use_database=False)
    scrape.classify_candidates(_boards(), 5)
    assert est.sent == 5 and estimated == _titles(sent)
