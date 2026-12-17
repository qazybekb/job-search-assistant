"""The profile folder: checking, plain-word mistakes, and other people's profiles.

All people here are fictional. No test calls a model or reads profile/.
"""

import json
import shutil
from pathlib import Path

import pytest
import yaml

from config.profile import ProfileError, get_profile, load_profile, validate_profile
from tests.profiles import NURSE_RESUME, NURSE_SEARCH, write_profile

EXAMPLE = Path(__file__).resolve().parent.parent / "profile.example"


def _messages(folder):
    _, problems = validate_profile(folder)
    return [str(p) for p in problems if not p.warning]


@pytest.fixture
def nurse(tmp_path, use_profile):
    """A one-resume nurse in Germany, whose resume name has a space, an umlaut,
    brackets and an apostrophe."""
    folder = write_profile(
        tmp_path / "nurse",
        search=NURSE_SEARCH,
        resumes=[{"name": NURSE_RESUME, "file": "resumes/lebenslauf.pdf",
                  "description": "Registered nurse, surgical ward",
                  "target_roles": ["Registered Nurse", "Pflegefachkraft"]}],
        resume_text={NURSE_RESUME: ["Registered nurse. Patient care, wound care and triage.",
                                    "Medication administration on a surgical ward."]},
    )
    use_profile(folder)
    return folder


def _copy_example(tmp_path):
    folder = tmp_path / "p"
    shutil.copytree(EXAMPLE, folder)
    return folder


# -- the example and a missing profile ----------------------------------------

def test_example_profile_is_valid():
    profile, problems = validate_profile(EXAMPLE)
    assert profile is not None, problems
    assert [p for p in problems if not p.warning] == []
    assert profile.active_variants == ["Data_Analyst", "Business_Analyst"]
    assert "glassdoor" not in profile.job_sites       # answers "location not parsed" for every place


def test_missing_profile_says_what_to_run(tmp_path, monkeypatch):
    from config import profile as profile_module

    monkeypatch.setenv("AUTO_APPLY_PROFILE", str(tmp_path / "nowhere"))
    profile_module.reset_profile()
    with pytest.raises(ProfileError) as e:
        get_profile()
    assert "uv run scripts/setup.py" in str(e.value)
    assert "/setup" in str(e.value)


# -- mistakes in plain words, with file and setting ---------------------------

def test_unknown_setting_suggests_the_right_name(tmp_path):
    folder = _copy_example(tmp_path)
    data = yaml.safe_load((folder / "search.yaml").read_text(encoding="utf-8"))
    data["serch_words"] = data.pop("search_words")
    (folder / "search.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    messages = _messages(folder)
    assert any(m.startswith("search.yaml, serch_words") and "Did you mean 'search_words'?" in m
               for m in messages), messages
    assert any("search.yaml, search_words" in m for m in messages), messages


def test_linkedin_is_not_a_job_site(tmp_path):
    folder = _copy_example(tmp_path)
    data = yaml.safe_load((folder / "search.yaml").read_text(encoding="utf-8"))
    data["job_sites"] = ["indeed", "linkedin"]
    (folder / "search.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    messages = _messages(folder)
    assert any("job_sites[2]" in m and "'linkedin' is not a site this tool can search" in m for m in messages), messages


def test_only_places_takes_cities_and_states_not_countries(tmp_path):
    folder = _copy_example(tmp_path)
    data = yaml.safe_load((folder / "search.yaml").read_text(encoding="utf-8"))
    data["only_places"] = ["Chicago", "IL", "IN", "United States", "Remote"]
    (folder / "search.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    messages = [m for m in _messages(folder) if "only_places" in m]
    assert len(messages) == 2, messages
    assert "only_places[4]" in messages[0] and "Put countries in countries" in messages[0]
    assert "only_places[5]" in messages[1]


def test_every_mistake_is_reported_at_once(tmp_path):
    folder = _copy_example(tmp_path)
    data = yaml.safe_load((folder / "search.yaml").read_text(encoding="utf-8"))
    data["skip_titles"] = [{"pattern": "(unclosed", "reason": "bad"}]
    data["max_jobs_to_model_per_run"] = -3
    data["job_sites"] = ["indeed", "myspace"]
    (folder / "search.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    (folder / "resumes" / "Business_Analyst.pdf").unlink()
    messages = "\n".join(_messages(folder))
    assert "skip_titles[1]" in messages
    assert "max_jobs_to_model_per_run" in messages
    assert "job_sites[2]" in messages and "myspace" in messages
    assert "Business_Analyst" in messages and "resumes.yaml" in messages
    with pytest.raises(ProfileError) as e:
        load_profile(folder)
    assert str(e.value).count("\n  - ") >= 4


def test_yaml_error_names_the_line(tmp_path):
    folder = _copy_example(tmp_path)
    (folder / "companies.yaml").write_text("greenhouse: [airbnb\nashby: notion\n", encoding="utf-8")
    messages = _messages(folder)
    assert any(m.startswith("companies.yaml") and "line" in m for m in messages), messages


def test_duplicate_and_unsafe_resume_names(tmp_path):
    resumes = [
        {"name": "My CV", "file": "resumes/a.pdf", "description": "one"},
        {"name": "my-cv", "file": "resumes/b.pdf", "description": "two"},
        {"name": "../../etc", "file": "resumes/c.pdf", "description": "three"},
    ]
    folder = write_profile(tmp_path / "p", search=NURSE_SEARCH, resumes=resumes)
    messages = "\n".join(_messages(folder))
    assert "my-cv" in messages and "same" in messages.lower()
    assert "../../etc" in messages


def test_a_file_that_is_not_a_pdf(tmp_path):
    folder = write_profile(tmp_path / "p", search=NURSE_SEARCH,
                           resumes=[{"name": "CV", "file": "resumes/cv.pdf", "description": "x"}])
    (folder / "resumes" / "cv.pdf").write_text("not a pdf", encoding="utf-8")
    assert any("PDF" in m for m in _messages(folder))


def test_optional_settings_get_defaults(tmp_path):
    folder = write_profile(tmp_path / "p", search={"search_words": ["Nurse"], "location": "Berlin, Germany"},
                           resumes=[{"name": "CV", "file": "resumes/cv.pdf", "description": "Nurse"}])
    profile = load_profile(folder)
    assert profile.max_jobs_to_model == 300
    assert profile.job_sites == ("indeed", "himalayas", "workable", "jobicy")
    assert profile.skip_titles == ()
    assert profile.boards == {} or not any(profile.boards.values())


def test_unlimited(tmp_path):
    search = {**NURSE_SEARCH, "max_jobs_to_model_per_run": "unlimited"}
    folder = write_profile(tmp_path / "p", search=search,
                           resumes=[{"name": "CV", "file": "resumes/cv.pdf", "description": "Nurse"}])
    assert load_profile(folder).max_jobs_to_model is None


def test_answer_values_are_never_shown(tmp_path):
    folder = _copy_example(tmp_path)
    (folder / "screening_answers.yaml").write_text("secret_question_xyz: my private answer 12345\n", encoding="utf-8")
    _, problems = validate_profile(folder)
    text = "\n".join(str(p) for p in problems)
    assert "secret_question_xyz" in text
    assert "my private answer" not in text


# -- a one-resume, non-AI, non-US person ---------------------------------------

def test_nurse_filters(nurse):
    from agent.tools.job_filter import _heuristic_reject_reason, description_disqualifier, title_reject_reason

    assert title_reject_reason("Senior Software Engineer") == "not a nursing job"
    assert title_reject_reason("Director of Nursing") is None
    assert title_reject_reason("Director of Finance") == "too senior"
    assert title_reject_reason("Registered Nurse (m/w/d)") is None
    # No description: kept only when the title is about nursing.
    assert _heuristic_reject_reason("Pflegefachkraft Intensivstation", "") is None
    assert _heuristic_reject_reason("Warehouse Associate", "") is not None
    # German is one of the nurse's languages; a licence is fine for a nurse.
    assert description_disqualifier("Fluent German is required.") is None
    assert description_disqualifier("Active nursing license required.") is None
    assert description_disqualifier("Fluency in Japanese is required.") is not None


def test_nurse_classifier_prompt_and_reply(nurse):
    from agent.tools.job_classifier import build_system_prompt, parse_reply

    prompt = build_system_prompt()
    assert NURSE_RESUME in prompt
    assert "registered nurse with three years" in prompt
    assert "AI" not in prompt.split("RELEVANT")[0]           # nothing from the owner's field
    reply = parse_reply(json.dumps({"relevant": True, "variant": NURSE_RESUME.lower(),
                                    "secondary": "", "confidence": "high", "reason": "ward nurse"}))
    assert reply["status"] == "ok" and reply["variant"] == NURSE_RESUME


def test_nurse_skills_and_location(nurse):
    from agent.tools.composite_scorer import compute_location_score
    from agent.tools.skills_extractor import extract_skills, get_resume_skills

    assert extract_skills("We need triage and wound care experience.") == {"triage", "wound care"}
    assert {"patient care", "wound care", "triage"} <= get_resume_skills(NURSE_RESUME)
    assert compute_location_score("Berlin, Germany", "", False) == 1.0
    assert compute_location_score("Munich, DE", "€55,000", False) == 1.0
    assert compute_location_score("London, UK", "£40,000", False) < 1.0


def test_nurse_queue_has_no_overlap_groups(nurse):
    from agent.tools.job_scorer import plan_queue

    jobs = [{"job_id": i, "company": "Charité", "resume_variant": NURSE_RESUME, "composite_score": 0.9,
             "ats_type": None, "scraped_at": None} for i in range(3)]
    decisions = plan_queue(jobs, {}, {}, max_new=10, window_days=30)
    assert [d["status"] for d in decisions].count("new") == 1   # one per company per resume


def test_resume_names_in_the_database_check(nurse):
    from config.variants import resume_pdf_paths, sql_check_list

    assert "'Pflege Lebenslauf (Ännchen''s CV)'" in sql_check_list()
    assert resume_pdf_paths()[NURSE_RESUME].name == "lebenslauf.pdf"


@pytest.mark.db
def test_nurse_jobs_are_saved_and_queued(nurse, clean_db, monkeypatch):
    from db.database import migrate

    migrate()        # the resume-name CHECK now allows the nurse's resume
    try:
        _save_and_queue_one_nurse_job(clean_db)
    finally:         # later tests use the example profile's names again
        with clean_db.get_conn() as conn:
            conn.execute("TRUNCATE applications, job_matches, jobs RESTART IDENTITY CASCADE")
        monkeypatch.setenv("AUTO_APPLY_PROFILE", str(EXAMPLE))
        from config.profile import reset_profile
        reset_profile()
        migrate()


def _save_and_queue_one_nurse_job(clean_db):
    from unittest.mock import patch

    from agent.nodes.queue import queue_node
    from agent.nodes.save import save_node

    job = {"title": "Pflegefachkraft (m/w/d)", "company": "Charité", "url": "https://jobs.example.de/1",
           "location": "Berlin, Germany", "description": "Patient care and triage.", "ats_type": None,
           "resume_variant": NURSE_RESUME, "classify_reason": "ward nurse"}
    scores = {"composite_score": 0.8, "cross_encoder_score": 0.5, "skills_coverage": 0.5,
              "title_relevance": 0.9, "location_score": 1.0, "skills_matched": ["triage"], "skills_missing": []}
    with patch("agent.nodes.save.jd_resume_match", return_value=0.6), \
            patch("agent.nodes.save.score_candidate", return_value=scores), \
            patch("agent.nodes.save.reset_calibration_cache"):
        assert save_node({"raw_jobs": [job]})["saved"] == 1
    assert queue_node()["queued"] == 1
    with clean_db.get_conn() as conn:
        row = conn.execute("SELECT resume_variant, status FROM applications").fetchone()
    assert row["resume_variant"] == NURSE_RESUME and row["status"] == "new"


def test_check_warns_when_the_built_in_skills_do_not_fit(tmp_path, use_profile, monkeypatch):
    import importlib.util

    search = {k: v for k, v in NURSE_SEARCH.items() if k != "skills"}
    folder = write_profile(tmp_path / "nurse", search=search,
                           resumes=[{"name": NURSE_RESUME, "file": "resumes/cv.pdf", "description": "Nurse"}],
                           resume_text={NURSE_RESUME: ["Registered nurse. Patient care, wound care, triage."]})
    profile = use_profile(folder)
    assert profile.skills is None
    spec = importlib.util.spec_from_file_location(
        "_check_script", Path(__file__).resolve().parent.parent / "scripts" / "check.py")
    check = importlib.util.module_from_spec(spec)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parent.parent / "scripts"))
    monkeypatch.chdir(tmp_path)
    spec.loader.exec_module(check)
    assert len(check._built_in_skills_in_resumes(profile)) < check.FEW_SKILLS
    use_profile(EXAMPLE)
    from config.profile import get_profile
    assert len(check._built_in_skills_in_resumes(get_profile())) >= check.FEW_SKILLS
