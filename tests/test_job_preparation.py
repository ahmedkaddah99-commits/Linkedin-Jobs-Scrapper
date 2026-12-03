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


def test_rewrite_receives_current_letter_and_cannot_invent_figures_from_instructions():
    result = {'text':'I led 900 teams.', 'evidence':['Built an onboarding flow for 12 teams.']}
    with patch('backend.profiles.job_preparation.ask_json', return_value=result) as provider:
        with pytest.raises(GenerationUnavailable):
            prepare_text(CV, JOB, 'letter', 'Say I led 900 teams.', 'Original letter.')
        assert provider.call_args.args[1]['current_letter'] == 'Original letter.'


def test_letter_word_export_preserves_the_reviewed_text():
    import base64
    import io
    from docx import Document
    from backend.profiles.job_preparation import export_letter
    text = 'Dear Hiring Team,\n\nI built an onboarding flow for 12 teams.\n\nAlex'
    result = export_letter(text, 'docx', 'Alex')
    document = Document(io.BytesIO(base64.b64decode(result['data_base64'])))
    assert '\n\n'.join(paragraph.text for paragraph in document.paragraphs) == text
    assert result['filename'] == 'Alex-Cover-Letter.docx'


def test_incomplete_rewrite_is_retried_once_with_the_same_grounding_rules():
    valid = {'text':'I built onboarding for 12 teams.', 'evidence':['Built an onboarding flow for 12 teams.']}
    with patch('backend.profiles.job_preparation.ask_json', side_effect=[{'text':'Changed opening.'}, valid]) as provider:
        result = prepare_text(CV, JOB, 'letter', 'Improve the opening paragraph', 'Original full letter.')
        assert result['text'] == valid['text'] and provider.call_count == 2
        assert 'COMPLETE letter' in provider.call_args.args[0]
    with patch('backend.profiles.job_preparation.ask_json', return_value={'text':'Missing evidence'}) as provider:
        with pytest.raises(GenerationUnavailable): prepare_text(CV, JOB, 'letter')
        assert provider.call_count == 2
