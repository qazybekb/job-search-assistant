"""The apply tool: refuses while answers are unset, reserves safely, records results."""

import json
from unittest.mock import patch

import pytest
import yaml

from agent import apply as apply_tool
from agent.answers import AnswerBank
from agent.nodes.scrapers.greenhouse import QuestionsUnavailable

# Placeholder values for tests only; not the user's answers.
PERSONAL = {"first_name": "Test", "last_name": "Person", "email": "t@example.com", "phone": "555-0100"}
SCREENING = {"authorized_to_work": "Yes", "require_sponsorship": "No"}

YES_NO = [{"label": "Yes", "value": 1}, {"label": "No", "value": 0}]
FORM = [
    {"id": "question_1", "label": "Are you legally authorized to work in the United States?",
     "type": "multi_value_single_select", "required": True, "options": YES_NO},
    {"id": "question_2", "label": "Why do you want to work here?", "type": "textarea",
     "required": True, "options": []},
    {"id": "question_3", "label": "Do you agree to binding arbitration?",
     "type": "multi_value_single_select", "required": True, "options": YES_NO},
]
SALARY_QUESTION = {"id": "question_4", "label": "What are your salary expectations?",
                   "type": "input_text", "required": True, "options": []}


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.delenv("NEEDS_VISA_SPONSORSHIP", raising=False)
    monkeypatch.setenv("AUTO_APPLY_PROOF_DIR", str(tmp_path / "proof"))
    monkeypatch.setattr(apply_tool, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(apply_tool, "_resume_path", lambda variant: tmp_path / f"{variant}.pdf")


def use_bank(monkeypatch, tmp_path, personal=PERSONAL, screening=SCREENING):
    folder = tmp_path / "answers"
    folder.mkdir(exist_ok=True)
    (folder / "personal_info.yaml").write_text(yaml.safe_dump(personal), encoding="utf-8")
    (folder / "screening_answers.yaml").write_text(yaml.safe_dump(screening), encoding="utf-8")
    bank = AnswerBank.load(folder)  # raises here if the files contradict themselves
    monkeypatch.setattr(apply_tool.AnswerBank, "load", classmethod(lambda cls: bank))


def run(capsys, *argv):
    code = apply_tool.main(list(argv))
    return code, json.loads(capsys.readouterr().out)


# ----- No database needed -----

def test_next_refuses_before_reserving_while_answers_are_unset(monkeypatch, tmp_path, capsys):
    use_bank(monkeypatch, tmp_path, screening={"authorized_to_work": "Yes"})
    with patch("db.database.reserve_application") as reserve:
        code, out = run(capsys, "next")
    assert code == apply_tool.EXIT_REFUSED
    assert out["ok"] is False and out["missing"] == ["require_sponsorship"]
    reserve.assert_not_called()


def test_next_refuses_contradicting_sponsorship_answers(monkeypatch, tmp_path, capsys):
    folder = tmp_path / "answers"
    folder.mkdir()
    (folder / "personal_info.yaml").write_text(yaml.safe_dump({**PERSONAL, "needs_visa_sponsorship": True}), encoding="utf-8")
    (folder / "screening_answers.yaml").write_text(yaml.safe_dump(SCREENING), encoding="utf-8")
    original = AnswerBank.load.__func__
    monkeypatch.setattr(apply_tool.AnswerBank, "load", classmethod(lambda cls: original(cls, folder)))
    with patch("db.database.reserve_application") as reserve:
        code, out = run(capsys, "next")
    assert code == apply_tool.EXIT_REFUSED and "disagree" in out["error"]
    reserve.assert_not_called()


def test_record_submitted_needs_the_answers_sent(capsys):
    app = {"application_id": 7, "status": "applying"}
    with patch("db.database.get_application", return_value=app), \
         patch("db.database.record_application_result") as record:
        code, out = run(capsys, "record", "7", "--result", "submitted")
    assert code == apply_tool.EXIT_REFUSED and "--answers" in out["error"]
    record.assert_not_called()


def test_record_submitted_needs_the_confirmation_text(tmp_path, capsys):
    app = {"application_id": 7, "status": "applying"}
    answers_file = tmp_path / "sent.json"
    answers_file.write_text("{}", encoding="utf-8")
    with patch("db.database.get_application", return_value=app), \
         patch("db.database.record_application_result") as record:
        code, out = run(capsys, "record", "7", "--result", "submitted", "--answers", str(answers_file))
    assert code == apply_tool.EXIT_REFUSED and "--confirmation" in out["error"]
    record.assert_not_called()


def test_record_failure_needs_a_note(capsys):
    app = {"application_id": 7, "status": "applying"}
    with patch("db.database.get_application", return_value=app), \
         patch("db.database.record_application_result") as record:
        code, out = run(capsys, "record", "7", "--result", "failed")
    assert code == apply_tool.EXIT_REFUSED
    record.assert_not_called()


# ----- Against a throwaway database -----

def _job(db, n, *, ats="greenhouse", status="interested", location="New York, NY"):
    job_id = db.save_scored_job(
        {"title": f"ML Engineer {n}", "company": "acme", "url": f"https://boards.example.com/acme/{n}",
         "location": location, "description": "x", "source": "test", "ats_type": ats,
         "ats_org": "acme", "posting_id": str(n), "is_remote": False},
        {"resume_variant": "Data_Analyst", "composite_score": 0.8},
    )
    with db.get_conn() as conn:
        row = conn.execute(
            "INSERT INTO applications (job_id, resume_variant, status) VALUES (%s, 'Data_Analyst', %s) RETURNING id",
            (job_id, status),
        ).fetchone()
    return job_id, row["id"]


def _status(db, app_id):
    with db.get_conn() as conn:
        return conn.execute(
            "SELECT status, status_reason, reserved_by, applied_at, screening_answers, proof_path "
            "FROM applications WHERE id = %s", (app_id,)
        ).fetchone()


@pytest.mark.db
def test_next_reserves_one_job_and_prepares_its_answers(clean_db, monkeypatch, tmp_path, capsys):
    use_bank(monkeypatch, tmp_path)
    _, app_id = _job(clean_db, 1)
    with patch.object(apply_tool, "get_greenhouse_questions", return_value=FORM) as fetch:
        code, out = run(capsys, "next", "--by", "test")
    assert code == apply_tool.EXIT_OK
    fetch.assert_called_once_with("acme", "1")
    assert out["application_id"] == app_id
    assert out["standard_fields"]["first_name"] == "Test"
    assert [q["action"] for q in out["questions"]] == ["fill", "draft", "leave_for_user"]
    assert out["questions"][0]["option"] == "Yes"
    assert any("Stop at Submit" in rule for rule in out["rules"])
    row = _status(clean_db, app_id)
    assert (row["status"], row["reserved_by"]) == ("applying", "test")

    with patch.object(apply_tool, "get_greenhouse_questions", return_value=FORM):
        code, out = run(capsys, "next")
    assert code == apply_tool.EXIT_NOTHING and out["application"] is None


@pytest.mark.db
def test_next_answers_job_country_questions_from_the_job_location(clean_db, monkeypatch, tmp_path, capsys):
    use_bank(monkeypatch, tmp_path)
    form = [{"id": "question_1", "type": "multi_value_single_select", "required": True, "options": YES_NO,
             "label": "Are you legally authorized to work in the country where this position is located?"}]
    _job(clean_db, 1, location="Milan, Italy")
    _job(clean_db, 2, location="Austin, TX")
    with patch.object(apply_tool, "get_greenhouse_questions", return_value=form):
        _, milan = run(capsys, "next")
        _, austin = run(capsys, "next")
    assert milan["questions"][0]["action"] == "ask_user" and "Milan, Italy" in milan["questions"][0]["note"]
    assert austin["questions"][0]["option"] == "Yes"


@pytest.mark.db
def test_next_hands_the_job_back_when_the_form_needs_an_unset_answer(clean_db, monkeypatch, tmp_path, capsys):
    use_bank(monkeypatch, tmp_path)
    _, app_id = _job(clean_db, 1)
    with patch.object(apply_tool, "get_greenhouse_questions", return_value=FORM + [SALARY_QUESTION]):
        code, out = run(capsys, "next")
    assert code == apply_tool.EXIT_REFUSED and out["missing"] == ["salary_expectation"]
    row = _status(clean_db, app_id)
    assert row["status"] == "interested"
    assert row["status_reason"] == "waiting for answers: salary_expectation"
    assert row["reserved_by"] is None


@pytest.mark.db
def test_closed_posting_is_marked_failed(clean_db, monkeypatch, tmp_path, capsys):
    use_bank(monkeypatch, tmp_path)
    _, app_id = _job(clean_db, 1)
    with patch.object(apply_tool, "get_greenhouse_questions", side_effect=QuestionsUnavailable("gone", 404)):
        code, _ = run(capsys, "next")
    assert code == apply_tool.EXIT_REFUSED
    assert _status(clean_db, app_id)["status"] == "apply_failed"


@pytest.mark.db
def test_unreadable_form_hands_the_job_back(clean_db, monkeypatch, tmp_path, capsys):
    use_bank(monkeypatch, tmp_path)
    _, app_id = _job(clean_db, 1)
    with patch.object(apply_tool, "get_greenhouse_questions", side_effect=QuestionsUnavailable("HTTP 503", 503)):
        code, _ = run(capsys, "next")
    assert code == apply_tool.EXIT_REFUSED
    assert _status(clean_db, app_id)["status"] == "interested"


@pytest.mark.db
def test_only_approved_greenhouse_jobs_are_taken(clean_db, monkeypatch, tmp_path, capsys):
    use_bank(monkeypatch, tmp_path)
    new_job, _ = _job(clean_db, 1, status="new")
    held_job, _ = _job(clean_db, 2, status="held")
    lever_job, _ = _job(clean_db, 3, ats="lever")
    with patch.object(apply_tool, "get_greenhouse_questions", return_value=FORM):
        assert run(capsys, "next")[0] == apply_tool.EXIT_NOTHING
        for job_id in (new_job, held_job, lever_job):
            code, out = run(capsys, "next", "--job-id", str(job_id))
            assert code == apply_tool.EXIT_REFUSED, out


@pytest.mark.db
def test_locked_and_stale_reservations(clean_db, monkeypatch, tmp_path, capsys):
    db = clean_db
    _, first = _job(db, 1)
    _, second = _job(db, 2)
    # Another session holds the first row: it is skipped, not waited for.
    with db.connect(autocommit=False) as other:
        other.execute("SELECT id FROM applications WHERE id = %s FOR UPDATE", (first,))
        taken = db.reserve_application("a")
        other.rollback()
    assert taken["application_id"] == second
    assert db.reserve_application("b")["application_id"] == first
    assert db.reserve_application("c") is None


@pytest.mark.db
def test_stale_reservation_is_never_handed_out_again(clean_db, monkeypatch, tmp_path, capsys):
    """A session that died after Submit but before `record` must not cause a second application."""
    use_bank(monkeypatch, tmp_path)
    db = clean_db
    job_id, app_id = _job(db, 1)
    with patch.object(apply_tool, "get_greenhouse_questions", return_value=FORM):
        assert run(capsys, "next")[0] == apply_tool.EXIT_OK
    with db.get_conn() as conn:
        conn.execute("UPDATE applications SET reserved_at = NOW() - INTERVAL '7 hours' WHERE id = %s", (app_id,))

    with patch.object(apply_tool, "get_greenhouse_questions", return_value=FORM) as fetch:
        code, out = run(capsys, "next")
    assert code == apply_tool.EXIT_NOTHING
    fetch.assert_not_called()
    assert [s["application_id"] for s in out["stale"]] == [app_id]
    row = _status(db, app_id)
    assert row["status"] == "needs_you"
    assert "may already have been submitted" in row["status_reason"]
    assert row["reserved_by"] is None
    with db.get_conn() as conn:
        attempts = conn.execute("SELECT apply_attempts FROM applications WHERE id = %s", (app_id,)).fetchone()
    assert attempts["apply_attempts"] == 1

    # Retrying is an explicit choice: naming the job.
    with patch.object(apply_tool, "get_greenhouse_questions", return_value=FORM):
        code, out = run(capsys, "next", "--job-id", str(job_id))
    assert code == apply_tool.EXIT_OK and out["application_id"] == app_id


@pytest.mark.db
def test_fresh_reservations_are_left_alone(clean_db):
    db = clean_db
    _, app_id = _job(db, 1)
    assert db.reserve_application("a")["application_id"] == app_id
    assert db.flag_stale_reservations(6) == []
    assert _status(db, app_id)["status"] == "applying"


@pytest.mark.db
def test_record_submission_stores_answers_proof_and_history(clean_db, monkeypatch, tmp_path, capsys):
    use_bank(monkeypatch, tmp_path)
    _, app_id = _job(clean_db, 1)
    with patch.object(apply_tool, "get_greenhouse_questions", return_value=FORM):
        run(capsys, "next")
    sent = {"Are you legally authorized to work in the United States?": "Yes"}
    answers_file = tmp_path / "sent.json"
    answers_file.write_text(json.dumps(sent), encoding="utf-8")
    code, out = run(capsys, "record", str(app_id), "--result", "submitted",
                    "--answers", str(answers_file), "--confirmation", "Thank you for applying",
                    "--confirmation-url", "https://boards.example.com/acme/1/confirmation")
    assert code == apply_tool.EXIT_OK and out["status"] == "applied"
    row = _status(clean_db, app_id)
    assert row["status"] == "applied" and row["applied_at"] is not None
    assert row["screening_answers"] == sent and row["reserved_by"] is None
    proof = json.loads(open(row["proof_path"], encoding="utf-8").read())
    assert proof["answers"] == sent and proof["confirmation"] == "Thank you for applying"
    assert proof["confirmation_url"] == "https://boards.example.com/acme/1/confirmation"
    if __import__("os").name != "nt":     # Windows has no POSIX file modes
        assert oct(__import__("os").stat(row["proof_path"]).st_mode & 0o777) == "0o600"
    with clean_db.get_conn() as conn:
        history = [r["to_status"] for r in conn.execute(
            "SELECT to_status FROM application_events WHERE application_id = %s ORDER BY id", (app_id,))]
    assert history == ["interested", "applying", "applied"]

    # A finished application cannot be recorded again.
    code, _ = run(capsys, "record", str(app_id), "--result", "failed", "--note", "x")
    assert code == apply_tool.EXIT_REFUSED


@pytest.mark.db
def test_needs_you_then_submitted_after_the_user_steps_in(clean_db, monkeypatch, tmp_path, capsys):
    use_bank(monkeypatch, tmp_path)
    _, app_id = _job(clean_db, 1)
    with patch.object(apply_tool, "get_greenhouse_questions", return_value=FORM):
        run(capsys, "next")
    code, _ = run(capsys, "record", str(app_id), "--result", "needs_you", "--note", "form asks for an account")
    assert code == apply_tool.EXIT_OK
    assert _status(clean_db, app_id)["status_reason"] == "form asks for an account"
    answers_file = tmp_path / "sent.json"
    answers_file.write_text("{}", encoding="utf-8")
    code, _ = run(capsys, "record", str(app_id), "--result", "submitted", "--answers", str(answers_file),
                  "--confirmation", "Application received")
    assert code == apply_tool.EXIT_OK and _status(clean_db, app_id)["status"] == "applied"


@pytest.mark.db
def test_release_returns_the_job(clean_db, monkeypatch, tmp_path, capsys):
    use_bank(monkeypatch, tmp_path)
    _, app_id = _job(clean_db, 1)
    with patch.object(apply_tool, "get_greenhouse_questions", return_value=FORM):
        run(capsys, "next")
    code, _ = run(capsys, "release", str(app_id), "--reason", "user stopped")
    assert code == apply_tool.EXIT_OK
    assert _status(clean_db, app_id)["status"] == "interested"
    assert run(capsys, "release", str(app_id))[0] == apply_tool.EXIT_REFUSED
