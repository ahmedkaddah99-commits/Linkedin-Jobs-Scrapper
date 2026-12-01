"""Narrow primary-resume metadata writes that preserve unrelated account fields."""
from backend.domain.models import utc_now_iso


def set_primary_resume(repository, user_id, asset_id):
    connect = getattr(repository,'_connect',None)
    if callable(connect):
        with connect() as connection:
            count = connection.execute("UPDATE users SET payload_json=json_set(payload_json, '$.metadata.primary_cv_asset_id', ?), updated_at=? WHERE user_id=?",(asset_id,utc_now_iso(),user_id)).rowcount
            if count == 0: raise KeyError(user_id)
    else:
        user = repository.get_user(user_id)
        user.metadata = {**(user.metadata or {}),'primary_cv_asset_id':asset_id}
        repository.upsert_user(user)
