from backend.api.routes.registry import RouteRegistry
from backend.domain.models import TOKEN_SCOPE_ARTIFACTS_READ, TOKEN_SCOPE_ARTIFACTS_WRITE
from backend.repositories.document_preferences import set_primary_resume


def register_routes(registry: RouteRegistry):
    for method in ('GET','PUT'):
        registry.exact(method,('resume-preference',),preference,auth_required=True,name=f'resume_preference.{method.lower()}')


def preference(context):
    from backend.api.server import _get_candidate_asset_by_id
    user, _ = context.require_scope(TOKEN_SCOPE_ARTIFACTS_WRITE if context.method == 'PUT' else TOKEN_SCOPE_ARTIFACTS_READ)
    repository = context.application.repositories.auth_repository
    if context.method == 'PUT':
        payload = context.read_json_body()
        asset_id = payload.get('asset_id') if isinstance(payload,dict) else None
        if not isinstance(asset_id,str) or len(asset_id) > 200:
            context.send_error(422,'invalid_resume','Choose an uploaded resume.'); return
        if asset_id:
            try: asset = _get_candidate_asset_by_id(user,asset_id)
            except ValueError:
                context.send_error(404,'resume_not_found','This resume is not available in your account.'); return
            if asset.get('asset_kind') != 'workspace_cv':
                context.send_error(422,'invalid_resume','Choose an uploaded resume.'); return
        set_primary_resume(repository,user.user_id,asset_id)
    refreshed = repository.get_user(user.user_id)
    asset_id = str((refreshed.metadata or {}).get('primary_cv_asset_id') or '')
    if asset_id:
        try: _get_candidate_asset_by_id(refreshed,asset_id)
        except ValueError: asset_id = ''
    context.send_json({'asset_id':asset_id},headers={'Cache-Control':'no-store'})
