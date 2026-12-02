from types import SimpleNamespace
from unittest.mock import patch

from backend.api.server import _merge_profile_metadata
from backend.profiles.profile_reference import normalize_application_details

USER = SimpleNamespace(email="alex@example.com", display_name="Alex Morgan", metadata={})


def test_structured_personal_fields_persist_and_clear_without_touching_cv_sections():
    original = {"name": "Alex Morgan", "competencies": ["SQL"], "education": [{"institution": "University", "degree_title": "MSc", "details": ["Research"]}]}
    patch = {"first_name": "Alex", "middle_name": "Lee", "last_name": "Morgan", "phone_type": "Mobile", "phone_country_code": "+49", "address_line": "Example Street 1", "country": "Germany", "state": "Bavaria", "city": "Munich", "county": "", "postal_code": "80331"}
    saved = _merge_profile_metadata(original, patch, USER)
    reread = _merge_profile_metadata(saved, {}, USER)
    assert all(reread[key] == value for key, value in patch.items())
    assert reread["competencies"] == ["SQL"]
    assert reread["education"][0]["details"] == ["Research"]
    assert _merge_profile_metadata(saved, {"middle_name": "", "postal_code": ""}, USER)["middle_name"] == ""
    assert _merge_profile_metadata(saved, {"middle_name": "", "postal_code": ""}, USER)["postal_code"] == ""


def test_all_explicit_questionnaire_answers_survive_readback():
    details = {"work_countries": ["United States", "Canada"], "work_authorizations": {"United States": {"citizen": "No", "authorized": "Yes", "requires_sponsorship": "Yes", "basis": "Work visa"}, "Canada": {"citizen": "Yes", "authorized": "Yes", "requires_sponsorship": "No", "basis": "Citizen"}}, "gender": "Non-Binary", "race": "Asian", "sexual_orientation": ["Bisexual", "Queer"], "pronouns": "They/Them", "disability": "Decline to state", "veteran": "No", "lgbtq": "Yes", "hispanic_latino": "No"}
    saved = _merge_profile_metadata({}, {"application_details": details}, USER)
    reread = _merge_profile_metadata(saved, {}, USER)["application_details"]
    assert all(reread[key] == value for key, value in details.items())
    assert reread["us_work_authorized"] == "Yes"
    assert reread["requires_sponsorship"] == "Yes"
    assert reread["us_citizen"] == "No"


def test_invalid_and_unknown_sensitive_answers_are_rejected():
    assert normalize_application_details({"unexpected": "secret", "gender": ["Male"], "race": "invented", "work_countries": ["Canada", {}, "Canada", "invalid"], "sexual_orientation": ["Queer", 42, "invented", "Queer"], "work_authorizations": {"invalid": {"citizen": "Yes"}, "Canada": {"citizen": "maybe", "extra": "secret"}}}) == {"work_countries": ["Canada"], "sexual_orientation": ["Queer"], "work_authorizations": {"Canada": {}}}


def test_clearing_application_answers_stays_cleared():
    old = {"application_details": {"work_countries": ["Canada"], "sexual_orientation": ["Queer"], "pronouns": "They/Them"}}
    saved = _merge_profile_metadata(old, {"application_details": {}}, USER)
    assert _merge_profile_metadata(saved, {}, USER)["application_details"] == {}


def test_record_order_removal_and_current_dates_survive_normalization():
    patch = {"education": [{"institution": "Second", "degree_title": "MSc", "field": "Design", "current": True, "end_date": ""}, {"institution": "First", "degree_title": "BSc", "gpa": "3.8"}], "recent_experience": [{"company": "Second", "title": "Designer", "job_type": "Part-time", "current": True, "start_date": "2026-01", "end_date": "", "bullets": ["Outcome 2", "Outcome 1"]}]}
    saved = _merge_profile_metadata({}, patch, USER)
    reread = _merge_profile_metadata(saved, {}, USER)
    assert [entry["institution"] for entry in reread["education"]] == ["Second", "First"]
    assert reread["education"][1]["gpa"] == "3.8"
    assert reread["recent_experience"][0]["bullets"] == ["Outcome 2", "Outcome 1"]
    assert reread["recent_experience"][0]["end_date"] == ""


def test_extension_package_uses_saved_profile_address_and_records_including_explicit_clears():
    from backend.api.routes.assisted_apply_packages import _profile_package_sections

    profile = {"name": "Alex Morgan", "country": "Germany", "city": "Munich", "state": "Bavaria", "address_line": "Example Street 1", "postal_code": "80331", "competencies": [], "education": [{"institution": "Edited University", "degree_title": "MSc"}], "recent_experience": [{"company": "Edited Company", "title": "Designer", "current": True, "bullets": ["Edited outcome"]}]}
    user = SimpleNamespace(email="alex@example.com", display_name="Alex Morgan", metadata={"profile": profile})
    with patch('backend.api.routes.assisted_apply_packages._ready_career_memory', return_value=(None, {"competencies": ["Old skill"], "education": [{"institution": "Old University"}]}, '')):
        _, answers, experiences, education, skills, _, _ = _profile_package_sections(SimpleNamespace(), user)
    fields = {answer['field_intent']: answer['proposed_value'] for answer in answers}
    assert fields['candidate.address'] == 'Example Street 1'
    assert fields['candidate.postal_code'] == '80331'
    assert fields['candidate.current_company'] == 'Edited Company'
    assert education[0]['institution'] == 'Edited University'
    assert experiences[0]['bullets'][0]['text'] == 'Edited outcome'
    assert skills == []
