from contextlib import contextmanager
import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backend.api.routes.resume_preference import preference
from backend.repositories.document_preferences import set_primary_resume


def test_primary_update_preserves_concurrently_updated_profile_fields():
    connection = sqlite3.connect(':memory:')
    connection.execute('CREATE TABLE users(user_id TEXT PRIMARY KEY,payload_json TEXT,updated_at TEXT)')
    connection.execute('INSERT INTO users VALUES(?,?,?)',('owner',json.dumps({'metadata':{'profile':{'name':'Latest edited name'},'candidate_assets':[{'asset_id':'mine'}]}}),''))
    @contextmanager
    def connect():
        with connection: yield connection
    set_primary_resume(SimpleNamespace(_connect=connect),'owner','mine')
    result=json.loads(connection.execute('SELECT payload_json FROM users').fetchone()[0])
    assert result['metadata']['profile']['name'] == 'Latest edited name'
    assert result['metadata']['candidate_assets'] == [{'asset_id':'mine'}]
    assert result['metadata']['primary_cv_asset_id'] == 'mine'
    connection.close()


def test_another_accounts_resume_cannot_become_primary():
    repository=SimpleNamespace(get_user=Mock())
    context=SimpleNamespace(method='PUT',application=SimpleNamespace(repositories=SimpleNamespace(auth_repository=repository)),require_scope=lambda scope:(SimpleNamespace(user_id='owner'),None),read_json_body=lambda:{'asset_id':'other-account-asset'},send_error=Mock(),send_json=Mock())
    with patch('backend.api.server._get_candidate_asset_by_id',side_effect=ValueError('not owned')),patch('backend.api.routes.resume_preference.set_primary_resume') as write:
        preference(context)
    assert context.send_error.call_args.args[0] == 404
    write.assert_not_called()
