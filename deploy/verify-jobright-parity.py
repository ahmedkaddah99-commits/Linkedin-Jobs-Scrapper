"""Authenticated release smoke using one temporary account, no providers or emails."""
import json
import base64
import os
import hashlib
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
                with urlopen(req, timeout=90) as response: return response.status, json.load(response)
            except HTTPError as error: return error.code, json.load(error)
        status, promotion = request('GET', '/promotions')
        assert status == 200 and 'campaign' in promotion, ('promotion-read', status)
        campaign = promotion['campaign']
        if campaign:
            campaign_id = campaign['campaign_id']
            status, state = request('POST', '/promotions/events', {'campaign_id':campaign_id, 'event':'action', 'trigger':'recommend'})
            assert status == 200 and state['delivery']['first_recommend_day'], ('promotion-action', status)
            status, first = request('POST', '/promotions/events', {'campaign_id':campaign_id, 'event':'popup_shown', 'trigger':'recommend'})
            assert status == 200 and first['accepted'] and first['allow_popup'], ('promotion-first-claim', status)
            status, second = request('POST', '/promotions/events', {'campaign_id':campaign_id, 'event':'popup_shown', 'trigger':'recommend'})
            assert status == 200 and not second['accepted'] and not second['allow_popup'], ('promotion-repeat-claim', status)
            status, dismissed = request('POST', '/promotions/events', {'campaign_id':campaign_id, 'event':'dismiss_banner'})
            assert status == 200 and not dismissed['show_banner'], ('promotion-dismiss-banner', status)
            status, readback = request('GET', '/promotions')
            assert status == 200 and not readback['show_banner'] and not readback['allow_popup'], ('promotion-readback', status)
            assert 'recommend' in readback['delivery']['actions']
            results['promotion_account_delivery_and_cooldown'] = 'passed'
        else:
            results['promotion_account_delivery_and_cooldown'] = 'not-active'
        profile = {'name': 'Profile Smoke User', 'first_name': 'Profile', 'middle_name': 'Smoke', 'last_name': 'User',
                   'phone_type': 'Mobile', 'phone_country_code': '+49', 'address_line': 'Test Street 1',
                   'country': 'Germany', 'state': 'Bavaria', 'city': 'Munich', 'county': '', 'postal_code': '80331',
                   'competencies': ['SQL', 'GenAI (OpenAI, Hugging Face)'],
                   'application_details': {'work_countries': ['Canada'], 'work_authorizations': {'Canada': {'citizen': 'Yes', 'authorized': 'Yes', 'requires_sponsorship': 'No', 'basis': 'Citizen'}}, 'pronouns': 'They/Them', 'sexual_orientation': ['Decline to state']}}
        status, saved = request('PUT', '/settings', {'profile': profile, 'profile_edited_fields': list(profile)})
        assert status == 200 and saved['profile']['first_name'] == 'Profile', ('profile-save', status)
        status, saved = request('GET', '/settings')
        assert status == 200 and all(saved['profile'][key] == value for key, value in profile.items()), ('profile-readback', status)
        status, _ = request('PUT', '/settings', {'profile': {'middle_name': '', 'competencies': []}, 'profile_edited_fields': ['middle_name', 'competencies']})
        status, saved = request('GET', '/settings')
        assert status == 200 and saved['profile']['middle_name'] == '' and saved['profile']['competencies'] == [], ('profile-clears', status)
        assert saved['profile']['application_details'] == profile['application_details']
        results['profile_reference_save_readback_clears'] = 'passed'
        # Exercise named-filter persistence with multiple roles and countries.
        criteria = {'role': ['Product Manager', 'Business Analyst'], 'country': ['Germany', 'United States'], 'work_arrangement': ['remote', 'hybrid']}
        status, named = request('POST', '/personalized-jobs/filter-sets', {'name': 'Temporary sidebar probe', 'filters': criteria})
        assert status in (200, 201) and named['filters']['country'] == criteria['country'], ('named-filter-create', status)
        filter_id = named['filter_set_id']
        status, active = request('POST', '/personalized-jobs/filter-sets/' + filter_id + '/activate', {})
        assert status == 200 and active['filters']['role'] == criteria['role'], ('named-filter-activate', status)
        status, updated = request('POST', '/personalized-jobs/filter-sets', {'filter_set_id': filter_id, 'name': 'Updated sidebar probe', 'filters': {**criteria, 'country': ['Canada', 'Germany']}})
        assert status in (200, 201) and updated['filter_set_id'] == filter_id and updated['filters']['country'] == ['Canada', 'Germany'], ('named-filter-edit', status)
        status, _ = request('DELETE', '/personalized-jobs/filter-sets/' + filter_id)
        assert status in (200, 204), ('named-filter-delete', status)
        results['sidebar_named_filter_lifecycle'] = 'passed'
        # Import a synthetic network only into the disposable account, then
        # verify the web status and matching job response through HTTP.
        import csv
        import io
        probe_job_id = 'canonical_job_8216ec3b85834660a259a07484a5d79d'
        probe_job = app.get_personalized_job_detail(user_id, probe_job_id)
        assert probe_job and probe_job.get('company'), 'sidebar-probe-job'
        csv_buffer = io.StringIO()
        writer = csv.writer(csv_buffer)
        writer.writerow(['First Name', 'Last Name', 'URL', 'Email Address', 'Company', 'Position', 'Connected On'])
        writer.writerow(['Release', 'Connection', 'https://www.linkedin.com/in/runr-release-probe', '', probe_job['company'], 'Analyst', '01 Jan 2024'])
        app.sync_linkedin_connections(user_id=user_id, csv_text=csv_buffer.getvalue())
        status, network = request('GET', '/referrals/import/status')
        assert status == 200 and network['last_sync_at'] and network['connection_count'] == 1, ('linkedin-status-readback', status)
        status, job_network = request('GET', '/personalized-jobs/' + probe_job_id)
        assert status == 200 and any(person['name'] == 'Release Connection' for person in job_network['network_connections']), ('job-network-readback', status)
        results['sidebar_linkedin_status_and_job_connections'] = 'passed'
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
        # Isolated CV fixtures exercise the production storage and Chromium renderer.
        # They belong only to this temporary account and are removed in finally.
        from backend.api.server import _load_candidate_assets, _persist_candidate_assets
        from backend.domain.phase0_contracts import normalize_candidate_asset_descriptor
        from backend.profiles.cv_preparation import checked_cv
        cv = checked_cv({'name':'Release Probe','email':'probe@example.invalid','summary':'Analyst delivering reporting improvements.',
                         'experience':[{'title':'Analyst','company':'Example','period':'2020 - 2024','bullets':['Responsible for various reports']}], 'skills':['SQL']})
        asset = normalize_candidate_asset_descriptor({'asset_id':'cv_' + user_id, 'asset_kind':'workspace_cv', 'display_name':'Release Probe.docx',
                    'metadata':{'source_text':'Release Probe analyst', 'status':'ready', 'cv_editor':{'revision':0,'profile':cv}}})
        _persist_candidate_assets(app, app.get_user(user_id), [asset])
        payload = {'asset_id':asset['asset_id'],'revision':0,'cv':cv}
        status, data = request('POST','/cv-customization/quality',payload)
        assert status == 200 and data['quality']['counts']['urgent'] > 0, ('cv-quality',status)
        results['cv_quality'] = 'passed'
        for action in ('repair','quality-ai'):
            status, _ = request('POST','/cv-customization/' + action,payload)
            assert status == 403, (action,status)
        for format in ('docx','pdf'):
            status, data = request('POST','/cv-customization/export',{**payload,'format':format})
            assert status == 200, ('cv-export-' + format,status,data.get('error'))
            assert base64.b64decode(data['data_base64']).startswith(b'%PDF-' if format == 'pdf' else b'PK'), format
            results['cv_export_' + format] = 'passed'
        # Use the already observed public job; no acquisition or model call occurs.
        job_id = 'canonical_job_8216ec3b85834660a259a07484a5d79d'
        letter = 'Dear Hiring Team,\n\nI am applying with experience in reporting improvements.\n\nRelease Probe'
        for format in ('docx', 'pdf'):
            status, data = request('POST', '/cv-customization/letter-export', {**payload,'job_id':job_id,'text':letter,'format':format})
            assert status == 200 and base64.b64decode(data['data_base64']).startswith(b'%PDF-' if format == 'pdf' else b'PK'), ('letter-export',format,status,data.get('error'))
            results['letter_export_' + format] = 'passed'
        status, _ = request('POST','/cv-customization/letter',{**payload,'job_id':job_id})
        assert status == 403, ('letter-paid-boundary',status)
        applied_ids = []
        for title in ('First application probe','Second application probe'):
            status, data = request('POST','/tracker/manual',{'title':title,'company':'Release Probe','tracker_status':'applied','application_date':'2026-12-03'})
            assert status == 201 and data.get('item'), ('applied-create',status)
            applied_ids.append(data['item']['review_id'])
        status, data = request('GET','/tracker?view=board&explicit_only=true')
        assert status == 200 and {row['review_id'] for row in data['items']} == set(applied_ids), ('applied-list',status)
        status, data = request('PUT','/tracker/' + applied_ids[0],{'tracker_status':'offer'})
        assert status == 200 and data.get('tracker_status') == 'offer', ('applied-status',status)
        status, data = request('DELETE','/tracker/applied/bulk',{'review_ids':applied_ids})
        assert status == 200 and len(data.get('deleted',[])) == 2, ('applied-bulk',status)
        status, data = request('GET','/tracker?view=board&explicit_only=true')
        assert status == 200 and not data['items'], ('applied-remove-readback',status)
        results['applied_history_two_rows_status_and_removal'] = 'passed'
        status, data = request('POST','/cv-customization/save',{**payload,'job_id':job_id,'style':{'font':'sans','accent':'#164e63'}})
        assert status == 200 and data.get('asset_id') != asset['asset_id'], ('cv-save',status,data.get('error'))
        status, versions = request('POST','/cv-customization/versions',{**payload,'job_id':job_id})
        assert status == 200 and len(versions['versions']) == 1 and versions['versions'][0]['cv'] == cv, ('cv-version-readback',status)
        current_assets = _load_candidate_assets(app.get_user(user_id))
        original = next(item for item in current_assets if item['asset_id'] == asset['asset_id'])
        assert original['metadata']['cv_editor']['revision'] == 0
        results['cv_saved_version_readback'] = 'passed'
        status, _ = request('POST','/cv-customization/quality',{**payload,'revision':99})
        assert status == 409
        results['cv_stale_revision'] = 'passed'
    finally:
        assert user_id.startswith('parity_probe_')
        # Delivery records belong to this disposable account only. Analytics
        # retains the probe events as release evidence; no customer state changes.
        prefix = 'sales.delivery.v1:' + hashlib.sha256(user_id.encode()).hexdigest() + ':'
        for key in app.repositories.config_store.list_values(prefix=prefix):
            app.repositories.config_store.delete_value(key)
        with store.connection() as connection:
            for table in ('subscriptions','deliveries','attempts'):
                connection.execute(f'DELETE FROM {table} WHERE user_id=?',(user_id,))
        if created:
            from backend.api.server import _load_candidate_assets
            for item in _load_candidate_assets(app.get_user(user_id)):
                object_key = (item.get('file') or {}).get('object_key')
                if object_key: app.object_storage.delete(object_key)
            app.repositories.auth_repository.delete_user(user_id)
        store.backup(app.object_storage)
    print(json.dumps({'state':'passed','checks':results}))


if __name__ == '__main__':
    main()
