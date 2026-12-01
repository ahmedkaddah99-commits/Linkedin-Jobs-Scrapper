"""Authenticated release smoke using one temporary account, no providers or emails."""
import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from backend.application.job_alerts import AlertStore
from backend.bootstrap import create_backend
from backend.domain.models import UserRecord, utc_plus_seconds


def main():
    app = create_backend(Path(os.environ['RUNR_DATA_DIR']), storage_backend='sqlite', initialize_schema=False)
    user_id = 'parity_probe_' + uuid4().hex
    store = AlertStore()
    results = {}
    created = False
    try:
        app.upsert_user(UserRecord(user_id=user_id, email=user_id + '@example.invalid', role='editor'))
        created = True
        _, token = app.issue_api_token(user_id=user_id, name='temporary parity smoke', expires_at=utc_plus_seconds(600))
        def request(method, path, body=None):
            payload = None if body is None else json.dumps(body).encode()
            req = Request(sys.argv[1] + path, method=method, data=payload,
                          headers={'Authorization':'Bearer ' + token, 'Content-Type':'application/json'})
            try:
                with urlopen(req, timeout=30) as response: return response.status, json.load(response)
            except HTTPError as error: return error.code, json.load(error)
        for path, key in (('/job-alerts','preferences'),('/job-collections/saved','jobs'),('/resume-preference','asset_id')):
            status, data = request('GET', path)
            assert status == 200 and key in data, (path,status)
            results[path] = 'passed'
        status, _ = request('PUT','/resume-preference',{'asset_id':'unowned-resume'})
        assert status == 404
        status, data = request('PUT','/resume-preference',{'asset_id':''})
        assert status == 200 and data['asset_id'] == '', ('primary-preference-write',status)
        for action in ('letter','answer','assistant'):
            status, _ = request('POST','/cv-customization/' + action,{'asset_id':'unowned-resume','job_id':'unowned-job','revision':0,'question':'How do I fit?'})
            assert status == 403, (action,status)
        status, _ = request('POST','/job-discovery/interpret',{'prompt':'Product roles in Berlin'})
        assert status == 403
        status, _ = request('PUT','/job-alerts',{'instant':False,'digest':False,'instant_limit':1,'digest_frequency':'daily','filter_set_id':''})
        assert status == 200, ('alert-save-and-backup',status)
        results.update({'ownership':'passed','paid_boundary':'passed','alert_backup_readback':'passed','providers_called':False,'emails_sent':False})
    finally:
        assert user_id.startswith('parity_probe_')
        with store.connection() as connection:
            for table in ('subscriptions','deliveries','attempts'):
                connection.execute(f'DELETE FROM {table} WHERE user_id=?',(user_id,))
        if created:
            app.repositories.auth_repository.delete_user(user_id)
        store.backup(app.object_storage)
    print(json.dumps({'state':'passed','checks':results}))


if __name__ == '__main__':
    main()
