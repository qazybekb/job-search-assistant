"""Resume names come from the profile's resumes.yaml."""

import pytest

from config import variants
from config.variants import sql_check_list


def test_example_profile_resumes():
    assert variants.ACTIVE_VARIANTS == ["Data_Analyst", "Business_Analyst"]
    assert variants.DEFAULT_VARIANT == "Data_Analyst"
    assert variants.LEGACY_VARIANTS == []
    assert variants.ALL_VARIANTS == variants.ACTIVE_VARIANTS
    assert set(variants.resume_pdf_paths()) == {"Data_Analyst", "Business_Analyst"}


@pytest.mark.usefixtures("ai_data_profile")
def test_retired_resumes_count_as_known_names():
    assert "AI_Architect" in variants.ACTIVE_VARIANTS
    assert variants.LEGACY_VARIANTS == ["AI_Engineer", "General"]
    assert variants.ALL_VARIANTS[-2:] == ["AI_Engineer", "General"]
    assert len(variants.ALL_VARIANTS) == len(set(variants.ALL_VARIANTS))
    assert variants.DEFAULT_VARIANT == variants.ACTIVE_VARIANTS[0]


def test_sql_check_list_quotes_every_name():
    result = sql_check_list(["Old Name", "Ann's CV"])
    parts = [p.strip() for p in result.split(", ")]
    assert parts == ["'Data_Analyst'", "'Business_Analyst'", "'Old Name'", "'Ann''s CV'"]
