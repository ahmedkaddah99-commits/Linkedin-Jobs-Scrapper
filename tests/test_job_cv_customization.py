from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from backend.profiles import job_cv_customization as service
from backend.api.routes import job_cv_customization as routes


CV = service.normalize_cv({"name": "Candidate", "summary": "Analyst using SQL", "competencies": ["SQL"],
    "recent_experience": [{"title": "Analyst", "company": "Actual employer", "period": "2020 - 2024",
                           "bullets": ["Built reports using SQL"]}]})
JOB = {"title": "Senior consultant", "company": "Employer", "description": "Use SQL for planning. Five years of experience."}
REQUIREMENTS = {"keywords": [{"label": "Data analysis", "evidence": "Built reports using SQL"}, {"label": "Investment banking", "evidence": ""}]}


def test_analysis_keeps_only_real_quotes_and_marks_benchmarks():
    answer = {"years": 5, "yearsBasis": "inferred", "industries": ["Consulting"], "roleTerms": ["Consultant"], "priorities": ["SQL"],
              "keywords": [{"label": "SQL", "source": "Use SQL for planning.", "evidence": "Built reports using SQL"},
                           {"label": "Planning", "source": "Use SQL for planning.", "evidence": "Fabricated planning achievements"},
                           {"label": "Banking", "source": "Not in job", "evidence": ""}]}
    with patch.object(service, "ask_json", return_value=answer): result = service.analyze(CV, JOB)
    assert result["yearsBasis"] == "inferred"
    assert len(result["keywords"]) == 2
    assert result["keywords"][0]["evidence"] == "Built reports using SQL"
    assert result["keywords"][1]["evidence"] == ""


def test_rewrite_preserves_identity_titles_dates_unselected_sections_and_source():
    before = deepcopy(CV)
    answer = {"summary": "SQL analyst delivering planning insights.", "name": "Invented name",
              "experience": [{"index": 0, "title": "Director", "company": "Invented", "bullets": ["Used SQL to deliver reporting insights"]}]}
    with patch.object(service, "ask_json", return_value=answer):
        draft, changes = service.generate(CV, JOB, REQUIREMENTS, {"sections": ["experience"], "scope": "full"})
    assert CV == before
    assert draft["summary"] == before["summary"]
    assert draft["name"] == before["name"]
    assert draft["experience"][0]["title"] == "Analyst"
    assert draft["experience"][0]["company"] == "Actual employer"
    assert draft["experience"][0]["period"] == "2020 - 2024"
    assert changes[0]["before"] == CV["experience"]


def test_user_selected_keywords_are_confirmed_skill_additions():
    with patch.object(service, "ask_json", return_value={"skills": ["Investment banking"]}):
        draft, _ = service.generate(CV, JOB, REQUIREMENTS, {"sections": ["skills"], "keywords": ["Data analysis", "Investment banking"]})
    assert draft["skills"] == ["SQL", "Data analysis", "Investment banking"]


def test_unsupported_numbers_fail_without_changing_cv():
    with patch.object(service, "ask_json", return_value={"summary": "Improved results by 73%"}):
        with pytest.raises(service.GenerationUnavailable, match="unsupported figures"):
            service.generate(CV, JOB, REQUIREMENTS, {"sections": ["summary"]})


def test_quick_scope_preserves_other_roles_and_all_bullet_counts():
    cv = {**deepcopy(CV), "experience": [deepcopy(CV["experience"][0]) for _ in range(3)]}
    answer = {"experience": [{"index": i, "bullets": ["Used SQL for report creation"]} for i in range(3)]}
    with patch.object(service, "ask_json", return_value=answer):
        draft, _ = service.generate(cv, JOB, REQUIREMENTS, {"sections": ["experience"], "scope": "quick"})
    assert draft["experience"][2] == cv["experience"][2]
    assert draft["experience"][0] != cv["experience"][0]
    with patch.object(service, "ask_json", return_value={"experience": [{"index": 0, "bullets": []}]}):
        with pytest.raises(service.GenerationUnavailable):
            service.generate(cv, JOB, REQUIREMENTS, {"sections": ["experience"]})


def context(action="analyze", payload=None, plan="runr_pro"):
    ctx = SimpleNamespace(application=SimpleNamespace(get_user_plan_id=lambda uid: plan, get_personalized_job_detail=lambda uid, jid: JOB),
        require_scope=lambda scope: (SimpleNamespace(user_id="cv-test", metadata={}), None),
        read_json_body=lambda: payload or {"asset_id": "mine", "job_id": "job", "revision": 0}, segments=("cv-customization", action))
    ctx.errors = []
    ctx.responses = []
    ctx.send_error = lambda *args: ctx.errors.append(args)
    ctx.send_json = lambda result: ctx.responses.append(result)
    return ctx


@pytest.mark.parametrize('action',['analyze','generate','letter','answer','assistant'])
def test_cross_account_asset_rejected_before_ai(action):
    ctx = context(action)
    with patch("backend.api.server._get_candidate_asset_by_id", side_effect=ValueError("Asset not found")), patch.object(routes, "analyze") as ai:
        routes._handle(ctx)
    assert ctx.errors[0][0] == 422
    ai.assert_not_called()


@pytest.mark.parametrize('action',['generate','letter','answer','assistant'])
def test_paid_generation_gate_precedes_provider(action):
    ctx = context(action, plan="free")
    with patch.object(routes, "generate") as ai: routes._handle(ctx)
    assert ctx.errors[0][0] == 403
    ai.assert_not_called()


@pytest.mark.parametrize('action',['analyze','generate','letter','answer','assistant'])
def test_stale_baseline_rejected_before_ai(action):
    ctx = context(action,payload={"asset_id": "mine", "job_id": "job", "revision": 99})
    with patch("backend.api.server._get_candidate_asset_by_id", return_value={"asset_kind": "workspace_cv"}), patch("backend.api.routes.documents._editor_source_text", return_value="cv"), patch.object(routes, "build_cv_editor_payload", return_value={"revision": 2, "profile": {}}), patch.object(routes, "analyze") as ai:
        routes._handle(ctx)
    assert ctx.errors[0][0] == 409
    ai.assert_not_called()


def test_preview_is_scoped_to_one_user_and_one_job(monkeypatch):
    monkeypatch.setenv("CV_CUSTOMIZATION_PREVIEW_USER_ID", "cv-test")
    monkeypatch.setenv("CV_CUSTOMIZATION_PREVIEW_JOB_ID", "preview-job")
    wrong = context("generate", plan="free")
    routes._handle(wrong)
    assert wrong.errors[0][0] == 403
    allowed = context("generate", plan="free", payload={"asset_id": "mine", "job_id": "preview-job", "revision": 0})
    with patch("backend.api.server._get_candidate_asset_by_id", side_effect=ValueError("Owned asset required")) as asset:
        routes._handle(allowed)
    asset.assert_called_once()
    assert allowed.errors[0][0] == 422

def test_selected_keyword_opt_out_and_custom_addition():
    with patch.object(service, 'ask_json', return_value={'skills': ['SQL','Power BI']}) as model:
        draft, _ = service.generate(CV, JOB, REQUIREMENTS, {'sections':['skills'], 'keywords':['Investment banking','Power BI'], 'confirmations':{'Investment banking':{'confirmed':False}}, 'instruction':'Keep it concise'})
    assert draft['skills'] == ['SQL','Power BI']
    assert model.call_args.args[1]['user_edit_request'] == 'Keep it concise'
    assert 'Investment banking' not in str(model.call_args.args[1]['selected_supported_keywords'])


def test_long_edit_request_rejected_before_provider():
    with patch.object(service, 'ask_json') as model:
        with pytest.raises(ValueError, match='800'):
            service.generate(CV, JOB, REQUIREMENTS, {'sections':['summary'], 'instruction':'x'*801})
    model.assert_not_called()

def test_ai_editor_can_remove_skills_but_cannot_add_model_invented_skills():
    with patch.object(service, 'ask_json', return_value={'skills':['Invented Skill']}):
        draft, _ = service.generate(CV, JOB, REQUIREMENTS, {'sections':['skills'], 'instruction':'Remove unrelated skills'})
    assert draft['skills'] == []


def test_wordy_generated_bullet_is_rejected():
    answer = {'experience':[{'index':0,'bullets':['Improved '+ 'word '*30]}]}
    with patch.object(service, 'ask_json', return_value=answer):
        with pytest.raises(service.GenerationUnavailable, match='too wordy'):
            service.generate(CV, JOB, REQUIREMENTS, {'sections':['experience']})


def test_empty_editor_bullet_does_not_break_generation():
    cv = service.normalize_cv({**deepcopy(CV), 'experience':[{
        **CV['experience'][0], 'bullets':['Built reports using SQL', '  ']}]})
    assert cv['experience'][0]['bullets'] == ['Built reports using SQL']
    with patch.object(service, 'ask_json', return_value={'experience':[{'index':0,'bullets':['Delivered SQL reports for planning']}]}):
        draft, _ = service.generate(cv, JOB, REQUIREMENTS, {'sections':['experience']})
    assert len(draft['experience'][0]['bullets']) == 1


def test_imported_project_link_is_preserved_when_model_returns_only_prose():
    cv = {**deepcopy(CV), 'projects':[{'title':'Reporting', 'company':'', 'period':'2024',
        'bullets':['Built SQL reporting', 'https://example.com/report', 'Created operational dashboards']}]}
    with patch.object(service, 'ask_json', return_value={'projects':[{'index':0,'bullets':['Delivered SQL reports','Built dashboards for operations']}]}):
        draft, _ = service.generate(cv, JOB, REQUIREMENTS, {'sections':['projects']})
    assert draft['projects'][0]['bullets'] == ['Delivered SQL reports','https://example.com/report','Built dashboards for operations']


def test_target_title_cannot_replace_the_candidates_professional_identity():
    cv = {**deepcopy(CV), 'headline':'Business Analyst'}
    with patch.object(service, 'ask_json', return_value={'summary':'Product Manager delivering reporting insights.'}):
        with pytest.raises(service.GenerationUnavailable, match='professional identity'):
            service.generate(cv, JOB, REQUIREMENTS, {'sections':['summary']})
    with patch.object(service, 'ask_json', side_effect=[{'summary':'Product Manager delivering reporting insights.','skills':['SQL']},
            {'summary':'Business Analyst delivering SQL reporting insights.'}]):
        draft, _ = service.generate(cv, JOB, REQUIREMENTS, {'sections':['summary','skills']})
    assert draft['summary'].startswith('Business Analyst')


def test_incomplete_output_is_still_rejected():
    cv = {**deepcopy(CV), 'experience':[deepcopy(CV['experience'][0]) for _ in range(2)]}
    answers = [
        {'summary':CV['summary'], 'skills':['SQL'], 'experience':[]},
        {'summary':CV['summary'], 'skills':['SQL'], 'experience':[{'index':0,'bullets':['Delivered SQL reports']}]},
    ]
    for answer in answers:
        with patch.object(service, 'ask_json', return_value=answer), pytest.raises(service.GenerationUnavailable):
            service.generate(cv, JOB, REQUIREMENTS, {'sections':['summary','skills','experience'], 'scope':'full', 'keywords':['Data analysis']})


def test_unchanged_prose_gets_one_focused_retry_with_validated_result():
    unchanged = {'summary':CV['summary'], 'experience':[{'index':0,'bullets':CV['experience'][0]['bullets']}]}
    revised = {'summary':'SQL analyst delivering planning insights.', 'experience':unchanged['experience']}
    with patch.object(service, 'ask_json', side_effect=[unchanged,revised]) as provider:
        draft, changes = service.generate(CV, JOB, REQUIREMENTS, {'sections':['summary','experience'], 'scope':'full'})
    assert provider.call_count == 2
    assert draft['summary'] == revised['summary']
    assert [c['section'] for c in changes] == ['summary']
    assert provider.call_args.args[1]['target_role'] == JOB['title']
    assert provider.call_args.args[1]['source_sections']['experience'][0]['index'] == 0
    bad = {**revised, 'summary':'SQL analyst improved results by 73%'}
    with patch.object(service, 'ask_json', side_effect=[unchanged,bad]), pytest.raises(service.GenerationUnavailable, match='unsupported figures'):
        service.generate(CV, JOB, REQUIREMENTS, {'sections':['summary','experience'], 'scope':'full'})


@pytest.mark.parametrize('keywords,outcome',[([], 'unchanged'), (['Data analysis'], 'keywords_only')])
def test_valid_noop_or_keywords_only_is_not_a_provider_outage(keywords,outcome):
    answer = {'summary':CV['summary'],'skills':CV['skills'],'experience':[{'index':0,'bullets':CV['experience'][0]['bullets']}]}
    with patch.object(service, 'ask_json', return_value=answer) as provider:
        draft, changes = service.generate(CV, JOB, REQUIREMENTS, {'sections':['summary','skills','experience'], 'scope':'full', 'keywords':keywords})
    assert provider.call_count == 2
    assert draft['summary'] == CV['summary']
    assert all(c['section'] == 'skills' for c in changes)
    ctx = context('generate')
    with patch('backend.api.server._get_candidate_asset_by_id', return_value={'asset_kind':'workspace_cv'}), patch('backend.api.routes.documents._editor_source_text', return_value=''), patch.object(routes,'build_cv_editor_payload',return_value={'revision':0,'profile':CV}), patch.object(routes,'analyze',return_value=REQUIREMENTS), patch.object(routes,'generate',return_value=(draft,changes)):
        routes._handle(ctx)
    assert ctx.errors == []
    assert ctx.responses[0]['outcome'] == outcome and ctx.responses[0]['notice']


def test_provider_failure_on_focused_retry_is_not_hidden_as_a_noop():
    unchanged = {'summary':CV['summary']}
    with patch.object(service,'ask_json',side_effect=[unchanged,service.GenerationUnavailable('Provider failed')]), pytest.raises(service.GenerationUnavailable,match='Provider failed'):
        service.generate(CV, JOB, REQUIREMENTS, {'sections':['summary']})
