from types import SimpleNamespace
from unittest.mock import Mock

from backend.api.routes.job_collections import saved_jobs


def test_saved_collection_is_account_scoped_and_returns_compact_job_fields():
    store = SimpleNamespace(list_dispositions=Mock(return_value={'job':{'updated_at':'2026-12-01'}}))
    app = SimpleNamespace(repositories=SimpleNamespace(personalized_jobs_store=store),get_user_plan_id=lambda uid:'free',get_personalized_job_detail=Mock(return_value={'canonical_job_id':'job','title':'Analyst','description':'Full private rendering data'}))
    context = SimpleNamespace(application=app,query={},require_identity=lambda:(SimpleNamespace(user_id='owner'),None),send_json=Mock(),send_error=Mock())
    saved_jobs(context)
    store.list_dispositions.assert_called_once_with('owner',states=('saved',))
    app.get_personalized_job_detail.assert_called_once_with('owner','job',plan_id='free')
    result = context.send_json.call_args.args[0]
    assert result['jobs'][0]['user_state'] == 'saved'
    assert 'description' not in result['jobs'][0]
