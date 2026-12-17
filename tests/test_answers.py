"""Answer sources and the refusal to prepare a form while a confirmed answer is unset."""

import os

import pytest
import yaml

from agent import answers
from agent.answers import (
    AnswerBank,
    AnswerError,
    MissingAnswers,
    prepare_form,
    prepare_question,
)

# Placeholder values for tests only; not the user's answers.
BASE_PERSONAL = {"first_name": "Test", "last_name": "Person", "email": "t@example.com", "phone": "555-0100"}
BASE_SCREENING = {"authorized_to_work": "Yes", "require_sponsorship": "No"}


@pytest.fixture(autouse=True)
def _no_env(monkeypatch):
    monkeypatch.delenv("NEEDS_VISA_SPONSORSHIP", raising=False)


def write_bank(tmp_path, personal=None, screening=None, learned=None):
    for name, data in (("personal_info.yaml", personal), ("screening_answers.yaml", screening),
                       ("learned_answers.yaml", learned)):
        if data is not None:
            (tmp_path / name).write_text(yaml.safe_dump(data), encoding="utf-8")
    return AnswerBank.load(tmp_path)


def q(label, *, required=True, type_="input_text", options=None, id_="question_1"):
    return {"id": id_, "label": label, "type": type_, "required": required,
            "options": [{"label": o, "value": i} for i, o in enumerate(options or [])]}


def test_missing_files_mean_everything_is_unset(tmp_path):
    bank = AnswerBank.load(tmp_path)
    assert bank.value("authorized_to_work") is None
    with pytest.raises(MissingAnswers) as err:
        bank.require_baseline()
    assert "require_sponsorship" in err.value.keys and "authorized_to_work" in err.value.keys


def test_blank_and_null_values_are_unset(tmp_path):
    bank = write_bank(tmp_path, BASE_PERSONAL, {"authorized_to_work": "  ", "require_sponsorship": None})
    assert bank.missing(["authorized_to_work", "require_sponsorship"]) == [
        "authorized_to_work", "require_sponsorship"]


def test_example_files_leave_everything_unset(tmp_path):
    from config.profile import EXAMPLE_PROFILE_DIR

    for name in ("personal_info", "screening_answers"):
        text = (EXAMPLE_PROFILE_DIR / f"{name}.yaml").read_text(encoding="utf-8")
        (tmp_path / f"{name}.yaml").write_text(text, encoding="utf-8")
    bank = AnswerBank.load(tmp_path)
    keys = set(yaml.safe_load((EXAMPLE_PROFILE_DIR / "screening_answers.yaml").read_text(encoding="utf-8")))
    keys |= set(yaml.safe_load((EXAMPLE_PROFILE_DIR / "personal_info.yaml").read_text(encoding="utf-8")))
    assert bank.missing(keys) == sorted(keys)


def test_prepare_form_refuses_when_baseline_unset(tmp_path):
    bank = write_bank(tmp_path, BASE_PERSONAL, {"authorized_to_work": "Yes"})
    with pytest.raises(MissingAnswers) as err:
        prepare_form([], bank)
    assert err.value.keys == ["require_sponsorship"]


def test_prepare_form_refuses_when_a_required_question_needs_an_unset_answer(tmp_path):
    bank = write_bank(tmp_path, BASE_PERSONAL, BASE_SCREENING)
    with pytest.raises(MissingAnswers) as err:
        prepare_form([q("What are your salary expectations?")], bank)
    assert err.value.keys == ["salary_expectation"]


def test_optional_question_with_unset_answer_is_skipped(tmp_path):
    bank = write_bank(tmp_path, BASE_PERSONAL, BASE_SCREENING)
    [p] = prepare_form([q("What are your salary expectations?", required=False)], bank)
    assert p["action"] == "skip" and p["value"] is None


def test_confirmed_answer_fills_and_picks_the_option(tmp_path):
    bank = write_bank(tmp_path, BASE_PERSONAL, BASE_SCREENING)
    [auth, sponsor] = prepare_form([
        q("Are you legally authorized to work in the United States?", type_="multi_value_single_select",
          options=["Yes", "No"]),
        q("Will you now or in the future require visa sponsorship?", type_="multi_value_single_select",
          options=["Yes", "No"], id_="question_2"),
    ], bank, job_location="Austin, TX")
    assert (auth["source"], auth["action"], auth["option"]) == ("confirmed", "fill", "Yes")
    assert (sponsor["key"], sponsor["option"]) == ("require_sponsorship", "No")


def test_saved_answer_matching_no_option_is_asked_not_guessed(tmp_path):
    bank = write_bank(tmp_path, BASE_PERSONAL, {**BASE_SCREENING, "willing_to_relocate": "Maybe later"})
    [p] = prepare_form([q("Are you open to relocation?", type_="multi_value_single_select",
                         options=["Yes", "No"])], bank)
    assert p["action"] == "ask_user" and p["option"] is None


def test_legal_questions_are_left_for_the_user(tmp_path):
    bank = write_bank(tmp_path, BASE_PERSONAL, BASE_SCREENING)
    prepared = prepare_form([
        q("Do you agree to binding arbitration?", type_="multi_value_single_select", options=["Yes", "No"]),
        q("I hereby certify that the information provided is true", id_="question_2"),
    ], bank)
    assert [p["action"] for p in prepared] == ["leave_for_user", "leave_for_user"]
    assert all(p["value"] is None for p in prepared)


def test_demographics_use_saved_choice_or_decline(tmp_path):
    bank = write_bank(tmp_path, BASE_PERSONAL, BASE_SCREENING)
    [gender] = prepare_form([q("Gender", type_="multi_value_single_select",
                               options=["Male", "Female", "Decline to self-identify"])], bank)
    assert gender["source"] == "optional_personal"
    assert gender["option"] == "Decline to self-identify"


def test_drafted_questions_are_drafted_not_filled(tmp_path):
    bank = write_bank(tmp_path, BASE_PERSONAL, BASE_SCREENING)
    [p] = prepare_form([q("Why do you want to work at Example?", type_="textarea")], bank)
    assert (p["source"], p["action"], p["value"]) == ("drafted", "draft", None)


def test_company_specific_questions_are_asked(tmp_path):
    bank = write_bank(tmp_path, BASE_PERSONAL, BASE_SCREENING)
    [p] = prepare_form([q("Have you previously interviewed with us?")], bank)
    assert (p["source"], p["action"]) == ("per_job", "ask_user")


def test_unknown_question_reuses_a_learned_answer(tmp_path):
    bank = write_bank(tmp_path, BASE_PERSONAL, BASE_SCREENING,
                      learned={"Do you have a valid driver's licence?": "Yes"})
    [known, new] = prepare_form([
        q("Do you have a valid driver's licence?"),
        q("What is your favourite data structure?", id_="question_2"),
    ], bank)
    assert (known["source"], known["action"], known["value"]) == ("learned", "fill", "Yes")
    assert (new["source"], new["action"]) == ("unknown", "ask_user")


def test_other_file_uploads_are_asked(tmp_path):
    bank = write_bank(tmp_path, BASE_PERSONAL, BASE_SCREENING)
    [p] = prepare_form([q("Transcript", type_="input_file")], bank)
    assert p["action"] == "ask_user"


def test_contradicting_sponsorship_answers_are_refused(tmp_path, monkeypatch):
    with pytest.raises(AnswerError):
        write_bank(tmp_path, {**BASE_PERSONAL, "needs_visa_sponsorship": True}, BASE_SCREENING)
    monkeypatch.setenv("NEEDS_VISA_SPONSORSHIP", "yes")
    with pytest.raises(AnswerError):
        write_bank(tmp_path, BASE_PERSONAL, BASE_SCREENING)


def test_older_sponsorship_key_still_counts(tmp_path):
    bank = write_bank(tmp_path, {**BASE_PERSONAL, "needs_visa_sponsorship": False},
                      {"authorized_to_work": "Yes"})
    assert bank.value("require_sponsorship") == "No"
    bank.require_baseline()


def test_save_learned_answer_is_private(tmp_path):
    path = answers.save_learned_answer("  Do you have a valid driver's licence? ", "Yes", tmp_path)
    assert yaml.safe_load(path.read_text(encoding="utf-8")) == {"Do you have a valid driver's licence?": "Yes"}
    if os.name != "nt":                   # Windows has no POSIX file modes
        assert path.stat().st_mode & 0o077 == 0
    assert AnswerBank.load(tmp_path).learned_answer("do you have a valid drivers licence") == "Yes"


def test_prepare_question_keeps_field_id_and_options(tmp_path):
    bank = write_bank(tmp_path, BASE_PERSONAL, BASE_SCREENING)
    p = prepare_question(q("LinkedIn Profile", required=False, id_="question_9"), bank)
    assert p["field"] == "question_9" and p["key"] == "linkedin_url" and p["action"] == "skip"
