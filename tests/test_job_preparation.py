from unittest.mock import patch

import pytest

from backend.profiles.job_cv_customization import GenerationUnavailable
from backend.profiles.job_preparation import prepare_text


CV = {"name": "Alex", "experience": [{"company": "Example", "bullets": ["Built an onboarding flow for 12 teams."]}]}
JOB = {"title": "Product Manager", "company": "Employer", "description": "Improve onboarding."}


def test_preparation_keeps_validated_resume_evidence_and_review_requirement():
    with patch("backend.profiles.job_preparation.ask_json", return_value={"text": "I built an onboarding flow for 12 teams.", "evidence": ["Built an onboarding flow for 12 teams."]}):
        result = prepare_text(CV, JOB, "letter")
    assert result["requires_review"] is True
    assert result["evidence"] == ["Built an onboarding flow for 12 teams."]


@pytest.mark.parametrize("result", [
    {"text": "I managed 400 teams.", "evidence": ["Built an onboarding flow for 12 teams."]},
    {"text": "I built onboarding.", "evidence": ["Managed a worldwide team."]},
    {"text": "A draft", "evidence": []},
])
def test_unsupported_claims_do_not_become_a_successful_draft(result):
    with patch("backend.profiles.job_preparation.ask_json", return_value=result):
        with pytest.raises(GenerationUnavailable):
            prepare_text(CV, JOB, "letter")


def test_empty_or_oversized_questions_do_not_call_provider():
    with patch("backend.profiles.job_preparation.ask_json") as provider:
        for question in ("", "x" * 4001):
            with pytest.raises(ValueError):
                prepare_text(CV, JOB, "answer", question)
        provider.assert_not_called()
