"""The labelling tool: spread-out sample, hidden scores, y/n/s/q answers."""

import io

import pytest

from scripts import label_jobs


def rows(n):
    return [
        {"job_id": i, "title": f"Role {i}", "company": f"Co {i}", "location": "New York, NY",
         "url": f"https://example.com/{i}", "description": "Build   models.\n\nShip them. " * 3,
         "score": i / n}
        for i in range(n)
    ]


def test_pick_spread_covers_the_whole_score_range():
    picked = label_jobs.pick_spread(rows(100), 5, seed=1)
    assert len(picked) == 5
    ids = sorted(r["job_id"] for r in picked)
    assert ids[0] == 0 and ids[-1] == 99          # lowest and highest included
    assert len(set(ids)) == 5


def test_pick_spread_returns_everything_when_there_are_few():
    picked = label_jobs.pick_spread(rows(3), 10, seed=1)
    assert sorted(r["job_id"] for r in picked) == [0, 1, 2]


def test_pick_spread_order_is_shuffled_but_repeatable():
    a = [r["job_id"] for r in label_jobs.pick_spread(rows(100), 10, seed=7)]
    b = [r["job_id"] for r in label_jobs.pick_spread(rows(100), 10, seed=7)]
    assert a == b
    assert a != sorted(a)


def test_pick_spread_zero_or_empty():
    assert label_jobs.pick_spread([], 5, seed=1) == []
    assert label_jobs.pick_spread(rows(5), 0, seed=1) == []


def test_format_job_hides_the_score_and_shortens_the_description():
    job = rows(10)[3]
    job["description"] = "word " * 1000
    text = label_jobs.format_job(job, 2, 7)
    assert "[2/7]" in text
    assert "Role 3" in text and "Co 3" in text and "New York, NY" in text and job["url"] in text
    assert "0.3" not in text and "score" not in text.lower()
    assert len(text) < 1200


def test_label_loop_saves_yes_and_no_skips_and_quits(monkeypatch):
    saved = []
    monkeypatch.setattr(label_jobs.db, "save_job_label", lambda job_id, would_apply, note=None: saved.append((job_id, would_apply)))
    answers = iter(["y", "maybe", "n", "s", "q", "y"])
    out = io.StringIO()
    jobs = rows(6)
    counts = label_jobs.label_loop(jobs, input_fn=lambda prompt: next(answers), out=out)
    # "maybe" is not an answer: the same job is asked again and gets "n".
    assert saved == [(0, True), (1, False)]
    assert counts == {"yes": 1, "no": 1, "skipped": 1}


def test_label_loop_stops_at_end_of_input(monkeypatch):
    monkeypatch.setattr(label_jobs.db, "save_job_label", lambda *a, **k: None)

    def eof(prompt):
        raise EOFError

    counts = label_jobs.label_loop(rows(3), input_fn=eof, out=io.StringIO())
    assert counts == {"yes": 0, "no": 0, "skipped": 0}


def test_main_reports_when_nothing_is_left(monkeypatch, capsys):
    monkeypatch.setattr(label_jobs.db, "get_label_candidates", lambda: [])
    monkeypatch.setattr(label_jobs.db, "count_job_labels", lambda: {"total": 50, "yes": 20})
    assert label_jobs.main(["--count", "5"], input_fn=lambda p: "q") == 0
    assert "50" in capsys.readouterr().out
