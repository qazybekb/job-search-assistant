"""Patterns must not map a question to an answer it does not ask for."""

import pytest

from agent.tools.question_matcher import match_question


@pytest.mark.parametrize("question, key", [
    # Loose matches found on real forms
    ("Have you ever been employed by a government institution?", None),
    ("Do you have the major skills listed?", None),
    ("Do you currently live in a country subject to US sanctions?", None),
    ("Gender Pronouns (She/Her/Hers, He/Him/His, They/Them/Theirs, etc.)", "pronouns"),
    ("Do you have a valid work permit?", None),
    ("What type of visa do you currently hold?", None),
    ("Are you a US citizen?", None),
    ("Have you ever worked for a university?", None),
    ("Are you currently enrolled in a university?", None),
    ("Tell us about a time you had to embrace change.", None),
    ("Describe how you would trace a production bug.", None),
    ("Do you require any accommodations for a disability during the interview process?", None),
    ("What is your work email address?", None),
    ("How many years of experience do you have with Python?", None),
    ("Do you have at least 5 years of Java experience?", None),
    ("Do you have 3+ years of experience managing people?", None),
    ("Do you currently live in, or plan to relocate to, the specified location to meet this in-office requirement?", None),
    ("Which office location do you prefer?", None),
    # Still matched
    ("How many years of professional experience do you have?", "years_experience"),
    ("Years of experience", "years_experience"),
    ("What college/university do you attend?", "university"),
    ("University", "university"),
    ("School name", "university"),
    ("Which school did you attend?", "university"),
    ("Name of your university", "university"),
    ("What is your major?", "degree"),
    ("Major", "degree"),
    ("Field of study", "degree"),
    ("Degree", "degree"),
    ("Highest degree obtained", "degree"),
    ("Country", "country"),
    ("Country:", "country"),
    ("Country of residence", "country"),
    ("What country are you based in?", "country"),
    ("Which country do you live in?", "country"),
    ("Gender", "gender"),
    ("What is your gender identity?", "gender"),
    ("What are your pronouns?", "pronouns"),
    ("Race", "race_ethnicity"),
    ("Ethnicity", "race_ethnicity"),
    ("Race/Ethnicity", "race_ethnicity"),
    ("Veteran Status", "veteran_status"),
    ("Are you a protected veteran?", "veteran_status"),
    ("Disability Status", "disability_status"),
    ("Do you have a disability or chronic condition (now or in the past)?", "disability_status"),
    ("Website", "website_url"),
    ("Other Website", "website_url"),
    ("What is the address from which you plan on working? If you would need to relocate, please type \"relocating\".", "work_address"),
    ("Are you legally authorized to work in the country in which this job is located?", "authorized_to_work"),
    ("Will you now or in the future require visa sponsorship?", "require_sponsorship"),
    ("Will you require Stripe to sponsor you for a work permit now or in the future for the location(s) you selected in in your previous response?", "require_sponsorship"),
    ("Are you open to working in-person in one of our offices 25% of the time?", "in_person_availability"),
    ("This role requires in-office work three days per week (Mon, Wed, Thurs). Do you acknowledge and agree to this requirement?", "in_person_availability"),
    ("Do you acknowledge that this is a hybrid role based in San Francisco, New York and/or Chicago and you will be required to come into the office four days a week?", "hybrid_onsite"),
    ("Are you open to relocation for this role?", "willing_to_relocate"),
    ("When is the earliest you would want to start working with us?", "start_date"),
    ("What is your current job title?", "current_title"),
    ("Current company", "current_employer"),
    ("Graduation year", "graduation_year"),
    ("Were you referred by an employee?", "referral"),
    ("Have you previously applied to this company?", "previous_interview"),
    ("How did you hear about this job?", "how_did_you_hear"),
    ("LinkedIn Profile", "linkedin_url"),
    ("Why do you want to work at Anthropic?", "why_company"),
])
def test_question_maps_to_the_right_key(question, key):
    assert match_question(question)[0] == key


@pytest.mark.parametrize("question, key", [
    ("What major projects have you led?", None),
    ("To what degree are you comfortable with ambiguity?", None),
    ("What was your role at the university?", None),
    ("Major / field of study", "degree"),
    ("What was your college major?", "degree"),
])
def test_adjective_uses_do_not_match(question, key):
    assert match_question(question)[0] == key


@pytest.mark.parametrize("question, key", [
    ("What is your preferred office location?", None),          # "preferred" is not "referred"
    ("Were you referred by someone at the company?", "referral"),
    ("Referral source", "referral"),
    ("Would you be available for an on-site interview?", None),  # not on-site work
    ("Are you comfortable with a hybrid schedule?", "hybrid_onsite"),
    ("Do you identify as transgender?", None),                   # not the gender answer
    ("Gender identity", "gender"),
])
def test_other_loose_patterns(question, key):
    assert match_question(question)[0] == key
