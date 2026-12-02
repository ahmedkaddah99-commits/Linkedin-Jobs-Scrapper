import base64
from copy import deepcopy
import io
from types import SimpleNamespace
from unittest.mock import patch

from docx import Document
import fitz
import pytest

from backend.profiles import cv_preparation as service
from backend.profiles import job_cv_customization as generation
from backend.api.routes import job_cv_customization as routes


CV = service.checked_cv({"name": "Test Candidate", "email": "candidate@example.com", "phone": "+49 123456", "summary": "Analyst delivering reporting improvements.",
    "skills": ["SQL"], "experience": [{"title": "Analyst", "company": "Example", "period": "2020 - 2024",
    "bullets": ["Responsible for various reports", "Reduced processing time by 20%"]}],
    "projects": [{"title": "Public project", "period": "2024", "bullets": ["Delivered a working reporting tool"]}],
    "languages": ["English"], "education": [{"title": "BSc", "company": "Example University", "period": "2020", "bullets": []}]})


def test_quality_anchors_and_ids_survive_unrelated_edits_and_resolve_on_repair():
    before = deepcopy(CV)
    report = service.quality_report(CV)
    issue = next(i for i in report["issues"] if i["title"] == "Lead with your contribution")
    assert issue["anchor"] == {"section": "experience", "entry": 0, "bullet": 0, "field": None}
    edited = deepcopy(CV); edited["summary"] = "Updated summary"
    assert issue in service.quality_report(edited)["issues"]
    edited["experience"][0]["bullets"][0] = "Delivered SQL reports for the operations team"
    assert issue["id"] not in {i["id"] for i in service.quality_report(edited)["issues"]}
    assert CV == before


def test_missing_identity_dates_and_hidden_sections_are_reported_correctly():
    cv = deepcopy(CV); cv["name"] = ""; cv["email"] = "bad"; cv["experience"][0]["period"] = ""
    report = service.quality_report(cv)
    assert report["grade"] == "D"
    assert report["counts"]["critical"] == 3
    cv["order"].remove("experience")
    assert not any(i["anchor"]["section"] == "experience" for i in service.quality_report(cv)["issues"])


def test_ai_report_drops_fabricated_quotes_and_invalid_anchors():
    raw = {"anchor": {"section": "experience", "entry": 0, "bullet": 0}, "text": CV["experience"][0]["bullets"][0],
           "title": "Explain the report's business use", "reason": "State who used the reporting and why.", "severity": "optional"}
    with patch.object(service, "ask_json", return_value={"issues": [raw, {**raw, "text": "Invented"}, {**raw, "anchor": {"section": "experience", "entry": 99, "bullet": 0}}]}):
        report = service.deep_quality_report(CV)
    assert len([i for i in report["issues"] if i["title"] == raw["title"]]) == 1
    assert report["cv_hash"] == service.fingerprint(CV)
    with patch.object(service, "ask_json", return_value={"issues": [{**raw, "text": "Invented"}]}):
        with pytest.raises(service.GenerationUnavailable, match="link its findings"):
            service.deep_quality_report(CV)


def test_repair_is_proposed_without_mutating_source_and_blocks_new_figures():
    before = deepcopy(CV)
    issue = next(i for i in service.quality_report(CV)["issues"] if i["title"] == "Lead with your contribution")
    with patch.object(service, "ask_json", return_value={"replacement": "Delivered SQL reports", "explanation": "Lead with the action"}):
        suggestion = service.proposed_repair(CV, issue["id"])
    assert suggestion["before"] == issue["text"]
    assert CV == before
    with patch.object(service, "ask_json", return_value={"replacement": "Improved results by 95%"}):
        with pytest.raises(service.GenerationUnavailable, match="unsupported figures"):
            service.proposed_repair(CV, issue["id"])
    with pytest.raises(ValueError, match="changed"):
        service.proposed_repair(CV, "obsolete")


def test_docx_preserves_visible_content_section_order_and_links():
    cv = deepcopy(CV); cv["order"] = ["skills", "experience", "summary", "education"]
    cv["linkedin_url"] = "https://www.linkedin.com/in/example"
    exported = service.export_document(cv, {}, "docx")
    doc = Document(io.BytesIO(base64.b64decode(exported["data_base64"])))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert text.index("SKILLS") < text.index("EXPERIENCE") < text.index("SUMMARY") < text.index("EDUCATION")
    assert "Public project" not in text and "LANGUAGES" not in text
    assert "Reduced processing time by 20%" in text
    assert "+49 123456" in text
    assert any("linkedin.com/in/example" in rel.target_ref for rel in doc.part.rels.values())


def test_pdf_is_real_searchable_paginated_and_has_no_hidden_sections(tmp_path):
    cv = deepcopy(CV); cv["order"] = ["summary", "experience"]
    cv["linkedin_url"] = "https://www.linkedin.com/in/example"
    cv["experience"] = [deepcopy(cv["experience"][0]) for _ in range(24)]
    exported = service.export_document(cv, {}, "pdf")
    data = base64.b64decode(exported["data_base64"])
    assert data.startswith(b"%PDF-")
    pdf = fitz.open(stream=data, filetype="pdf")
    assert len(pdf) >= 2
    text = "\n".join(page.get_text() for page in pdf)
    assert text.count("Reduced processing time by 20%") == 24
    assert "Test Candidate" in text and "Public project" not in text
    assert any("linkedin.com/in/example" in link.get("uri", "") for page in pdf for link in page.get_links())
    pdf.close()


def test_saved_versions_are_separate_idempotent_and_reloadable():
    source = {"asset_id": "baseline", "asset_kind": "workspace_cv", "metadata": {"untouched": True}}
    before = deepcopy(source)
    user = SimpleNamespace(user_id="owner", metadata={})
    objects, assets = {}, [source]
    storage = SimpleNamespace(put=lambda key, content, **kw: objects.update({key: content}), delete=lambda key: objects.pop(key, None))
    app = SimpleNamespace(object_storage=storage)
    def persist(app, user, updated): assets[:] = updated
    with patch("backend.api.server._load_candidate_assets", side_effect=lambda u: assets), patch("backend.api.server._persist_candidate_assets", side_effect=persist):
        saved = service.save_version(app, user, source, CV, {"id": "job", "title": "Analyst"}, 2, {})
        again = service.save_version(app, user, source, CV, {"id": "job", "title": "Analyst"}, 2, {})
    assert saved["asset_id"] == again["asset_id"] != source["asset_id"]
    assert len(objects) == 1 and len(assets) == 2 and source == before
    preparation = saved["metadata"]["cv_preparation"]
    assert preparation["source_revision"] == 2 and preparation["cv"] == CV and preparation["job_id"] == "job"
    assert saved["file"]["object_key"] in objects
    assert saved["metadata"]["cv_editor"]["section_order"] == CV["order"]


@pytest.mark.parametrize("action", ["quality", "quality-ai", "repair", "versions", "save", "export"])
def test_new_routes_reject_cross_account_assets_before_any_work(action):
    ctx = SimpleNamespace(segments=("cv-customization", action), require_scope=lambda scope: (SimpleNamespace(user_id="owner"), None),
        read_json_body=lambda: {"asset_id": "someone-elses", "revision": 0, "cv": CV}, send_error=lambda *args: errors.append(args))
    errors = []
    with patch("backend.api.server._get_candidate_asset_by_id", side_effect=ValueError("Asset not found")), patch.object(service, "ask_json") as ai:
        routes._prepare(ctx)
    assert errors[0][0] == 422
    ai.assert_not_called()


@pytest.mark.parametrize("action", ["quality", "repair", "versions", "save", "export"])
def test_new_routes_reject_stale_baseline(action):
    errors = []
    ctx = SimpleNamespace(segments=("cv-customization", action), application=None,
        require_scope=lambda scope: (SimpleNamespace(user_id="owner"), None),
        read_json_body=lambda: {"asset_id": "mine", "revision": 1, "cv": CV}, send_error=lambda *args: errors.append(args))
    with patch("backend.api.server._get_candidate_asset_by_id", return_value={"asset_kind": "workspace_cv"}), patch("backend.api.routes.documents._editor_source_text", return_value=""), patch.object(routes, "build_cv_editor_payload", return_value={"revision": 2}):
        routes._prepare(ctx)
    assert errors[0][0] == 409


@pytest.mark.parametrize("action", ["repair", "quality-ai"])
def test_paid_quality_actions_stop_before_provider(action):
    errors = []
    user = SimpleNamespace(user_id="owner")
    ctx = SimpleNamespace(segments=("cv-customization", action), application=SimpleNamespace(get_user_plan_id=lambda uid: "free"),
        require_scope=lambda scope: (user, None), read_json_body=lambda: {"asset_id": "mine", "revision": 0, "cv": CV}, send_error=lambda *args: errors.append(args))
    with patch("backend.api.server._get_candidate_asset_by_id", return_value={"asset_kind": "workspace_cv"}), patch("backend.api.routes.documents._editor_source_text", return_value=""), patch.object(routes, "build_cv_editor_payload", return_value={"revision": 0}), patch.object(service, "ask_json") as ai:
        routes._prepare(ctx)
    assert errors[0][0] == 403
    ai.assert_not_called()


def test_retained_analysis_validates_text_and_rejects_stale_receipts():
    raw = {"anchor": {"section": "summary", "field": "summary"}, "text": CV["summary"], "title": "Focus the summary", "reason": "State the reporting audience."}
    snapshot = {"cv_hash": service.fingerprint(CV), "method": "ai-and-rules", "issues": [raw]}
    retained = service.retained_quality(CV, snapshot)
    assert any(i["title"] == raw["title"] for i in retained["issues"])
    assert retained["method"] == "saved-review"
    assert not any(i["title"] == raw["title"] for i in service.retained_quality(CV, {**snapshot, "cv_hash": "obsolete"})["issues"])


def test_generation_uses_current_model_and_json_protocol(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "isolated-test-key")
    monkeypatch.delenv("DEEPSEEK_CV_CUSTOMIZATION_MODEL", raising=False)
    response = SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"choices": [{"message": {"content": '{"ok":true}'}}]})
    with patch.object(generation.requests, "post", return_value=response) as post:
        assert generation.ask_json("Return JSON", {}) == {"ok": True}
    payload = post.call_args.kwargs["json"]
    assert payload["model"] == "deepseek-v4-pro" and payload["thinking"]["type"] == "disabled"
    assert payload["response_format"] == {"type": "json_object"}


def test_lightweight_library_does_not_ship_full_cv_or_analysis_payloads():
    from backend.api.server import _candidate_asset_to_document_item
    from backend.domain.phase0_contracts import normalize_candidate_asset_descriptor
    asset = normalize_candidate_asset_descriptor({"asset_id": "mine", "asset_kind": "workspace_cv", "metadata": {
        "status": "ready", "source_text": "private CV text", "parsed_profile": CV,
        "cv_editor": {"profile": CV}, "cv_preparation": {"cv": CV, "quality": service.quality_report(CV)}}})
    result = _candidate_asset_to_document_item(asset, {}, {}, include_preview_profile=False)
    assert not {"source_text", "parsed_profile", "cv_editor", "cv_preparation"}.intersection(result["metadata"])
    assert result["status"] == "ready"
    assert asset["metadata"]["cv_preparation"]["cv"] == CV

def test_bullet_without_metrics_is_not_automatically_an_issue():
    cv = deepcopy(CV)
    cv['experience'][0]['bullets'] = ['Designed an automated reporting tool for operations.']
    report = service.quality_report(cv)
    assert not any(i['anchor']['section']=='experience' for i in report['issues'])


def test_editor_heading_and_entry_fields_survive_account_reload_and_both_exports():
    from backend.profiles.cv_editor import build_cv_editor_payload
    cv = deepcopy(CV)
    cv['section_titles'] = {'summary': 'Professional Profile', 'experience': 'Selected Experience'}
    cv['experience'][0].update(location='Munich', url='https://example.com/selected-work', summary='Selected reporting projects.')
    cv['text_formats'] = {'summary': {'text':cv['summary'], 'bold':[[0,7]]}}
    cv = service.checked_cv(cv)
    source = {'asset_id':'baseline', 'asset_kind':'workspace_cv', 'metadata':{}}
    user = SimpleNamespace(user_id='owner', metadata={})
    objects, assets = {}, [source]
    app = SimpleNamespace(object_storage=SimpleNamespace(put=lambda key, content, **kw:objects.update({key:content}), delete=lambda key:None))
    with patch('backend.api.server._load_candidate_assets', side_effect=lambda u:assets), patch('backend.api.server._persist_candidate_assets', side_effect=lambda a,u,updated:assets.extend(updated[1:])):
        saved = service.save_version(app,user,source,cv,{'id':'job','title':'Analyst'},0,{})
    reloaded = build_cv_editor_payload(saved)['profile']
    assert reloaded['section_titles'] == cv['section_titles']
    assert reloaded['text_formats'] == cv['text_formats']
    assert reloaded['recent_experience'][0]['location'] == 'Munich'
    assert reloaded['recent_experience'][0]['summary'] == 'Selected reporting projects.'
    assert reloaded['recent_experience'][0]['url'] == cv['experience'][0]['url']
    for data in (objects[saved['file']['object_key']], base64.b64decode(service.export_document(cv,{},'docx')['data_base64'])):
        doc = Document(io.BytesIO(data))
        text = '\n'.join(p.text for p in doc.paragraphs)
        assert 'PROFESSIONAL PROFILE' in text and 'SELECTED EXPERIENCE' in text and 'Munich' in text
        assert 'Selected reporting projects.' in text
        summary = next(p for p in doc.paragraphs if p.text == cv['summary'])
        assert summary.runs[0].text == 'Analyst' and summary.runs[0].bold
        assert any('example.com/selected-work' in rel.target_ref for rel in doc.part.rels.values())
    data = base64.b64decode(service.export_document(cv,{},'pdf')['data_base64'])
    with fitz.open(stream=data,filetype='pdf') as pdf:
        text = '\n'.join(page.get_text() for page in pdf)
        assert 'PROFESSIONAL PROFILE' in text and 'SELECTED EXPERIENCE' in text and 'Munich' in text
        assert 'Selected reporting projects.' in text
        assert any('example.com/selected-work' in link.get('uri','') for page in pdf for link in page.get_links())
        spans = [span for page in pdf for block in page.get_text('dict')['blocks'] if 'lines' in block for line in block['lines'] for span in line['spans']]
        assert any(span['text'].strip() == 'Analyst' and span['flags'] & 16 for span in spans)


def test_stale_and_invalid_bold_offsets_cannot_format_unrelated_text():
    cv = deepcopy(CV)
    cv['text_formats'] = {'summary': {'text':'Old text','bold':[[0,3]]},
                          'experience.0.bullets.0': {'text':cv['experience'][0]['bullets'][0],'bold':[[True,4],[-1,3],[0,9000]]},
                          '__class__': {'text':'bad','bold':[[0,3]]}}
    assert 'text_formats' not in service.checked_cv(cv)
