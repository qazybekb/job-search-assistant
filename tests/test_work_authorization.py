"""Work authorization and sponsorship are formal statements.

A question is filled only when it asks exactly what the saved answer states:
authorized_to_work is the US answer, require_sponsorship covers now or in the
future. Anything else is asked. Cases come from real Greenhouse forms.
"""

import pytest

from agent.answers import AnswerBank, prepare_form, prepare_question

YN = [{"label": "Yes", "value": 1}, {"label": "No", "value": 0}]
US_JOB = "New York, NY"


def bank(auth="Yes", sponsor="Yes", **screening):
    return AnswerBank(
        personal={"first_name": "T", "last_name": "U", "email": "t@example.com", "phone": "1",
                  "country": "United States"},
        screening={"authorized_to_work": auth, "require_sponsorship": sponsor, **screening},
    )


def ask(label, b, *, job=US_JOB, options=YN, type_="multi_value_single_select", required=True):
    q = {"id": "question_1", "label": label, "type": type_, "required": required,
         "options": [o if isinstance(o, dict) else {"label": o, "value": o} for o in options]}
    return prepare_question(q, b, job_location=job)


def filled(p):
    return p["option"] if p["action"] == "fill" else None


# ----- 1. Combined questions: derive only where the logic is certain -----

WITHOUT = [
    "Are you legally authorized to work in the United States without sponsorship?",
    "Can you work in the US without requiring sponsorship?",
]
WITHOUT_FUTURE = "Are you authorized to work in the US without visa sponsorship now or in the future?"


@pytest.mark.parametrize("label", WITHOUT + [WITHOUT_FUTURE])
def test_without_sponsorship_when_no_sponsorship_is_needed(label):
    assert filled(ask(label, bank(auth="Yes", sponsor="No"))) == "Yes"


@pytest.mark.parametrize("label", WITHOUT + [WITHOUT_FUTURE])
def test_without_sponsorship_when_not_authorized(label):
    assert filled(ask(label, bank(auth="No", sponsor="Yes"))) == "No"


@pytest.mark.parametrize("label", WITHOUT)
def test_without_sponsorship_is_asked_when_sponsorship_may_be_needed_only_later(label):
    p = ask(label, bank(auth="Yes", sponsor="Yes"))
    assert p["action"] == "ask_user" and p["option"] is None
    assert p["note"]


def test_without_sponsorship_now_or_in_future_is_no_when_sponsorship_is_needed():
    assert filled(ask(WITHOUT_FUTURE, bank(auth="Yes", sponsor="Yes"))) == "No"


# ----- 2. Other countries and the job's country -----

@pytest.mark.parametrize("label", [
    "Are you authorized to work in Canada?",
    "Are you legally authorized to work in the United Kingdom?",
    "Will you require sponsorship to work in Germany now or in the future?",
])
def test_questions_about_other_countries_are_asked(label):
    p = ask(label, bank(auth="Yes", sponsor="No"))
    assert p["action"] == "ask_user"


RELATIVE = [
    "Are you legally authorized to work in the country in which this job is located?",
    "Are you legally authorized to work in the country where the job is located?",
    "Are you authorized to work in the country for which you applied?",
    "Are you legally authorized to work in the country in which you are applying?",
    "Are you authorized to work in the stated location of this role?",
    "Are you legally authorized to work in the country where this position is located?",
]


@pytest.mark.parametrize("label", RELATIVE)
def test_job_country_questions_use_the_us_answer_only_for_us_jobs(label):
    assert filled(ask(label, bank(), job="San Francisco, CA")) == "Yes"
    for job in ("Milan, Italy", "Toronto, Canada", "London or New York", "Remote", "", None):
        assert ask(label, bank(), job=job)["action"] == "ask_user", job


@pytest.mark.parametrize("label", [
    "Will you now or will you in the future require employment visa sponsorship to work in the country "
    "in which the job you're applying for is located?",
    "Will you require sponsorship for employment visa status now or in the future?",
    "Do you now or will you in the future need sponsorship for employment visa status in the country in "
    "which you are applying?",
])
def test_sponsorship_questions_follow_the_job_country(label):
    assert filled(ask(label, bank(sponsor="Yes"), job="Austin, TX")) == "Yes"
    assert filled(ask(label, bank(sponsor="No"), job="Austin, TX")) == "No"
    assert ask(label, bank(sponsor="No"), job="Milan, Italy")["action"] == "ask_user"


def test_prepare_form_passes_the_job_location():
    q = {"id": "q", "label": RELATIVE[0], "type": "multi_value_single_select", "required": True, "options": YN}
    [us] = prepare_form([q], bank(), job_location="Seattle, WA")
    [it] = prepare_form([q], bank(), job_location="Milan, Italy")
    assert us["option"] == "Yes" and it["action"] == "ask_user"


@pytest.mark.parametrize("label", [
    "Are you authorized to work in the location(s) you selected in your previous response?",
    "Will you require Stripe to sponsor you for a work permit now or in the future for the location(s) "
    "you selected in in your previous response?",
])
def test_questions_that_depend_on_an_earlier_answer_are_asked(label):
    assert ask(label, bank(sponsor="No"))["action"] == "ask_user"


# ----- US questions and time qualifiers -----

@pytest.mark.parametrize("label, auth, sponsor, expected", [
    ("Are you legally authorized to work in the United States?", "Yes", "Yes", "Yes"),
    ("Are you currently legally authorized to work in the United States?", "No", "Yes", "No"),
    ("Are you legally work authorized to work in the US?", "Yes", "No", "Yes"),
    ("Will you now or in the future require employer sponsorship to work in the United States?", "Yes", "Yes", "Yes"),
    ("Will you now (or in the future) require visa sponsorship in order to work in the US?", "Yes", "No", "No"),
    ("Do you now or in the future require immigration support or visa sponsorship to continue working in "
     "the United States?", "Yes", "Yes", "Yes"),
])
def test_us_questions_that_match_the_saved_answer_are_filled(label, auth, sponsor, expected):
    assert filled(ask(label, bank(auth=auth, sponsor=sponsor), job="Milan, Italy")) == expected


@pytest.mark.parametrize("label", [
    "Do you require visa sponsorship?",
    "Will you require Elastic's sponsorship to continue or extend your work authorization status?",
])
def test_sponsorship_without_now_or_future(label):
    # "No sponsorship now or ever" answers any such question; "yes" may mean only later.
    assert filled(ask(label, bank(sponsor="No"))) == "No"
    assert ask(label, bank(sponsor="Yes"))["action"] == "ask_user"


# ----- 3. Wrong key, conditional follow-ups, free text -----

@pytest.mark.parametrize("label", [
    "Do you have a valid work permit?",
    "What type of visa do you currently hold?",
    "Are you a US citizen?",
    "Do you hold a green card?",
])
def test_documents_and_citizenship_are_asked(label):
    assert ask(label, bank(sponsor="No"))["action"] == "ask_user"


def test_conditional_follow_up_is_asked_not_filled():
    p = ask("If you're not authorized to work at the stated location, what sponsorship would you require "
            "for the role?", bank(), options=[], type_="input_text", required=False)
    assert p["action"] == "ask_user" and p["value"] is None


@pytest.mark.parametrize("label", [
    'If you answered "Other" above, please note your graduation date.',
    "If yes, please explain.",
    "If so, which office?",
])
def test_any_conditional_follow_up_is_asked(label):
    b = bank(graduation_year="2020")
    p = ask(label, b, options=[], type_="input_text", required=False)
    assert p["action"] == "ask_user" and p["value"] is None


def test_free_text_yes_no_question_is_filled_only_when_it_asks_exactly_that():
    p = ask("Are you legally authorized to work in the United States?", bank(), options=[], type_="input_text")
    assert (p["action"], p["value"]) == ("fill", "Yes")
    p = ask("What sponsorship would you require?", bank(), options=[], type_="input_text")
    assert p["action"] == "ask_user"


# ----- 4. Options that claim more than the saved answer -----

AIRBNB_AUTH = [
    "Yes, I am currently legally authorized to work in the country where the job is located.",
    "No, I am not currently legally authorized to work in the country where the job is located.",
]
AIRBNB_SPONSOR = [
    "Yes, I will require immigration sponsorship now to legally work in the country where the job is located.",
    "Yes, I will require immigration sponsorship in the future to legally work in the country where the job is located.",
    "No, I do not and will not require immigration sponsorship to legally work in the country where the job is located.",
]


def test_option_that_restates_the_question_is_chosen():
    p = ask("Are you legally authorized to work in the country where the job is located?", bank(),
            options=AIRBNB_AUTH, job="San Francisco, CA")
    assert filled(p) == AIRBNB_AUTH[0]
    p = ask("Will you now or in the future for a full time role require employment sponsorship? "
            "(e.g. H1B, OPT, J1, TN)?", bank(sponsor="Yes"), job="New York City",
            options=["Yes, I will require sponsorship", "No, I will not require sponsorship"])
    assert filled(p) == "Yes, I will require sponsorship"


@pytest.mark.parametrize("sponsor", ["Yes", "No"])
def test_options_that_add_facts_are_asked(sponsor):
    label = ("Will you now or in the future require company sponsorship to retain or extend your work "
             "authorization in the country where the job is located?")
    p = ask(label, bank(sponsor=sponsor), options=AIRBNB_SPONSOR, job="San Francisco, CA")
    assert p["action"] == "ask_user" and p["option"] is None


def test_in_office_option_that_adds_where_you_live_is_asked():
    p = ask("This role requires in-office work three days per week (Mon, Wed, Thurs). Do you acknowledge "
            "and agree to this requirement?", bank(in_person_availability="Yes"),
            options=["Yes, I’m currently located here", "Yes, I’d relocate prior to the start of the role",
                     "No, I’m not located nearby"])
    assert p["action"] == "ask_user" and p["option"] is None


def test_relocation_options_that_add_facts_are_asked():
    p = ask("Are you open to relocation for this role?", bank(willing_to_relocate="Yes"),
            options=["Yes, I live here", "Yes, I plan to relocate", "No"])
    assert p["action"] == "ask_user"


# ----- Specific commitments are not covered by a general yes -----

@pytest.mark.parametrize("label, key", [
    ("Are you open to working in-person in one of our offices 25% of the time?", "in_person_availability"),
    ("Do you acknowledge that this is a hybrid role based in San Francisco, New York and/or Chicago and you "
     "will be required to come into the office four days a week?", "hybrid_onsite"),
])
def test_specific_office_commitments_are_asked(label, key):
    assert ask(label, bank(**{key: "Yes"}))["action"] == "ask_user"


@pytest.mark.parametrize("label, key", [
    ("Are you open to relocation for this role?", "willing_to_relocate"),
    ("Are you willing to work on-site?", "hybrid_onsite"),
])
def test_general_location_questions_are_filled(label, key):
    assert filled(ask(label, bank(**{key: "Yes"}))) == "Yes"


# ----- Yes/no answers only for yes/no questions, and the reverse -----

def test_non_yes_no_answer_to_a_yes_no_question_is_asked():
    p = ask("Do you have a bachelor's degree?", bank(degree="MSc Data Science"), options=[], type_="input_text")
    assert p["action"] == "ask_user"


def test_desired_compensation_uses_the_salary_answer():
    p = ask("Desired compensation", bank(salary_expectation="Open to discussion"), options=[], type_="input_text")
    assert (p["action"], p["value"]) == ("fill", "Open to discussion")


def test_free_text_demographic_without_a_saved_choice_is_not_written_as_decline():
    p = ask("Gender", bank(), options=[], type_="input_text", required=False)
    assert p["action"] == "skip" and p["value"] is None
    p = ask("Gender", bank(), options=[], type_="input_text", required=True)
    assert p["action"] == "ask_user"


def test_country_answer_matches_usa_option():
    p = ask("What country are you based in?", bank(),
            options=["Brazil", "Canada", "USA", "Netherlands", "United Kingdom", "Other"])
    assert filled(p) == "USA"


# ----- Negated or narrower wording is asked, whatever is saved -----

@pytest.mark.parametrize("auth, sponsor", [("Yes", "Yes"), ("Yes", "No"), ("No", "Yes")])
@pytest.mark.parametrize("label", [
    "I do not require sponsorship now or in the future",
    "I don\u2019t need visa sponsorship now or in the future",
    "Is it true that you will not need sponsorship in the future?",
    "I will never require sponsorship in the future",
    "Are you not authorized to work in the United States?",
    "Do you lack authorization to work in the US?",
])
def test_negated_questions_are_asked(label, auth, sponsor):
    p = ask(label, bank(auth=auth, sponsor=sponsor))
    assert p["action"] == "ask_user" and p["option"] is None
    assert "not" in p["note"]


@pytest.mark.parametrize("auth, sponsor", [("Yes", "Yes"), ("Yes", "No")])
@pytest.mark.parametrize("label", [
    "Are you authorized to work for any employer in the United States?",
    "Are you legally authorized to work in the United States for any U.S. employer?",
    "Are you permanently authorized to work in the United States?",
    "Are you eligible to work in the US on an unrestricted basis?",
    "Are you authorized to work in the US indefinitely?",
    "Are you authorized to work in the US without restriction?",
])
def test_authorization_with_a_stronger_claim_is_asked(label, auth, sponsor):
    p = ask(label, bank(auth=auth, sponsor=sponsor))
    assert p["action"] == "ask_user" and p["option"] is None
    assert p["note"]


def test_plain_questions_are_still_filled():
    assert filled(ask("Are you legally authorized to work in the United States?", bank())) == "Yes"
    assert filled(ask("Will you now or in the future require visa sponsorship?", bank())) == "Yes"
