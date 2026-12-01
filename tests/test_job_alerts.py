from datetime import datetime, timezone
import smtplib
from types import SimpleNamespace

import pytest

from backend.application.job_alerts import AlertStore, deliver_due, validate_preferences, unsubscribe_token, valid_unsubscribe


NOW = 1800000000


def application():
    job = {'canonical_job_id':'job-a','title':'Analyst','company':'Example','posted_at':datetime.fromtimestamp(NOW, timezone.utc).isoformat()}
    return SimpleNamespace(get_user=lambda uid:SimpleNamespace(user_id=uid,email='owner@example.invalid'), list_personalized_filter_sets=lambda uid:[], get_personalized_saved_search=lambda uid:{'filters':{'role':['Analyst']}},get_user_plan_id=lambda uid:'free', get_personalized_jobs=lambda uid,**kwargs:{'jobs':[job]})


def test_preferences_validate_and_remain_isolated(tmp_path):
    store = AlertStore(tmp_path/'alerts.db')
    store.save('one', {'instant':True,'digest':False,'instant_limit':2},now=NOW)
    assert store.get('one')['preferences']['instant'] is True
    assert AlertStore(tmp_path/'alerts.db').get('one')['preferences']['instant_limit'] == 2
    assert store.get('two')['preferences']['instant'] is False
    with pytest.raises(ValueError): validate_preferences({'instant':'yes'})
    with pytest.raises(ValueError): validate_preferences({'instant_limit':True})


def test_sent_jobs_are_not_resent_across_timer_runs_or_frequency_buckets(tmp_path):
    store = AlertStore(tmp_path/'alerts.db')
    store.save('one',{'instant':True},now=NOW)
    messages = []
    sender = lambda *args: messages.append(args)
    assert deliver_due(application(),store,sender,now=NOW)['sent'] == 1
    deliver_due(application(),store,sender,now=NOW+86400)
    assert len(messages) == 1


def test_unsubscribe_stops_both_channels_and_tokens_bind_to_user(tmp_path,monkeypatch):
    monkeypatch.setenv('RUNR_ALERT_UNSUBSCRIBE_SECRET','test-only-secret')
    token = unsubscribe_token('one')
    assert valid_unsubscribe('one',token)
    assert not valid_unsubscribe('two',token)
    store = AlertStore(tmp_path/'alerts.db')
    store.save('one',{'instant':True,'digest':True},now=NOW)
    store.unsubscribe('one')
    assert deliver_due(application(),store,lambda *args: pytest.fail('must not send'),now=NOW)['sent'] == 0


def test_ambiguous_network_failure_does_not_duplicate_delivery(tmp_path):
    store = AlertStore(tmp_path/'alerts.db')
    store.save('one',{'instant':True},now=NOW)
    def timeout(*args): raise TimeoutError('SMTP outcome unknown')
    assert deliver_due(application(),store,timeout,now=NOW)['uncertain'] == 1
    assert deliver_due(application(),store,lambda *args:pytest.fail('must not resend'),now=NOW+86400)['sent'] == 0
    assert store.get('one')['last_error']


def test_worker_interruption_after_claim_retains_delivery_reservation(tmp_path):
    store = AlertStore(tmp_path/'alerts.db')
    jobs = [{'canonical_job_id':'job-a'}]
    assert store.claim('one','instant',1,NOW,jobs)
    assert store.unseen('one','instant',jobs) == []


def test_definitively_rejected_email_can_retry_later(tmp_path):
    store = AlertStore(tmp_path/'alerts.db')
    store.save('one',{'instant':True},now=NOW)
    def rejected(*args): raise smtplib.SMTPResponseException(550,b'rejected')
    assert deliver_due(application(),store,rejected,now=NOW)['failed'] == 1
    assert deliver_due(application(),store,lambda *args:None,now=NOW+86400)['sent'] == 1


def test_snapshot_is_consistent_and_readback_is_required(tmp_path):
    store = AlertStore(tmp_path/'alerts.db')
    store.save('one',{'instant':True},now=NOW)
    objects = {}
    storage = SimpleNamespace(put=lambda key,data,**kwargs:objects.update({key:data}),get=lambda key:objects[key])
    result = store.backup(storage)
    restored = tmp_path/'restored.db'
    restored.write_bytes(objects[result['key']])
    assert AlertStore(restored).get('one')['preferences']['instant'] is True
    storage.get = lambda key:b'corrupted readback'
    with pytest.raises(ValueError,match='readback'):
        store.backup(storage)
