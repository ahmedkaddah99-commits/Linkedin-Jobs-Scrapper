"""Opt-in saved-search email alerts, isolated from incoming application inbox sync."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import parseaddr
import hashlib
import hmac
import json
import os
from pathlib import Path
import smtplib
import sqlite3
import ssl
import time
from urllib.parse import quote


def delivery_available() -> bool:
    return all(os.getenv(key, '').strip() for key in ('RUNR_ALERT_SMTP_HOST', 'RUNR_ALERT_FROM', 'RUNR_ALERT_UNSUBSCRIBE_SECRET'))


def validate_preferences(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError('Choose valid alert preferences.')
    result = {}
    for key in ('instant', 'digest'):
        if not isinstance(payload.get(key, False), bool):
            raise ValueError('Alert switches must be on or off.')
        result[key] = payload.get(key, False)
    result['instant_limit'] = payload.get('instant_limit', 1)
    if isinstance(result['instant_limit'], bool) or result['instant_limit'] not in (1, 2, 5):
        raise ValueError('Choose one, two or five instant alerts per day.')
    result['digest_frequency'] = payload.get('digest_frequency', 'daily')
    if result['digest_frequency'] not in ('daily', 'weekly'):
        raise ValueError('Choose a daily or weekly digest.')
    result['filter_set_id'] = str(payload.get('filter_set_id') or '')[:200]
    return result


class AlertStore:
    def __init__(self, path=None):
        self.path = Path(path or os.getenv('RUNR_JOB_ALERTS_DB') or Path(os.environ['RUNR_DATA_DIR']) / 'customer-job-alerts.sqlite3')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS subscriptions(user_id TEXT PRIMARY KEY, preferences TEXT NOT NULL, enabled_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, last_error TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS deliveries(user_id TEXT NOT NULL, kind TEXT NOT NULL, job_id TEXT NOT NULL, state TEXT NOT NULL, created_at INTEGER NOT NULL, PRIMARY KEY(user_id,kind,job_id));
            CREATE TABLE IF NOT EXISTS attempts(user_id TEXT NOT NULL, kind TEXT NOT NULL, bucket INTEGER NOT NULL, state TEXT NOT NULL, created_at INTEGER NOT NULL, PRIMARY KEY(user_id,kind,bucket));
            ''')

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db: yield db
        finally:
            db.close()

    def get(self, user_id):
        with self.connection() as db:
            row = db.execute('SELECT * FROM subscriptions WHERE user_id=?', (user_id,)).fetchone()
        return ({**dict(row), 'preferences': json.loads(row['preferences'])} if row else
                {'user_id':user_id, 'preferences':validate_preferences({}), 'enabled_at':int(time.time()), 'last_error':''})

    def save(self, user_id, payload, now=None):
        preferences = validate_preferences(payload)
        current = self.get(user_id)
        now = int(time.time() if now is None else now)
        enabled_at = current['enabled_at'] if any(current['preferences'][k] for k in ('instant', 'digest')) else now
        with self.connection() as db:
            db.execute('INSERT INTO subscriptions(user_id,preferences,enabled_at,updated_at) VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET preferences=excluded.preferences,enabled_at=excluded.enabled_at,updated_at=excluded.updated_at', (user_id,json.dumps(preferences),enabled_at,now))
        return self.get(user_id)

    def unsubscribe(self, user_id):
        self.save(user_id, {**self.get(user_id)['preferences'], 'instant':False, 'digest':False})

    def subscribed_users(self):
        with self.connection() as db:
            return [r['user_id'] for r in db.execute('SELECT user_id FROM subscriptions')]

    def claim(self, user_id, kind, bucket, now, jobs=()):
        with self.connection() as db:
            result = db.execute('INSERT OR IGNORE INTO attempts VALUES(?,?,?,?,?)', (user_id,kind,bucket,'sending',now))
            if result.rowcount != 1: return False
            ids = [str(j.get('canonical_job_id') or j.get('posting_id')) for j in jobs]
            if any(db.execute('SELECT 1 FROM deliveries WHERE user_id=? AND kind=? AND job_id=?',(user_id,kind,jid)).fetchone() for jid in ids):
                db.execute('UPDATE attempts SET state=? WHERE user_id=? AND kind=? AND bucket=?',('superseded',user_id,kind,bucket))
                return False
            db.executemany('INSERT INTO deliveries VALUES(?,?,?,?,?)', [(user_id,kind,jid,'sending',now) for jid in ids])
            return True

    def unseen(self, user_id, kind, jobs):
        with self.connection() as db:
            seen = {r[0] for r in db.execute('SELECT job_id FROM deliveries WHERE user_id=? AND kind=?', (user_id,kind))}
        return [j for j in jobs if str(j.get('canonical_job_id') or j.get('posting_id') or '') not in seen]

    def finish(self, user_id, kind, bucket, jobs, state, now):
        with self.connection() as db:
            db.execute('UPDATE attempts SET state=? WHERE user_id=? AND kind=? AND bucket=?', (state,user_id,kind,bucket))
            if state in ('sent','uncertain'):
                db.executemany('UPDATE deliveries SET state=? WHERE user_id=? AND kind=? AND job_id=?', [(state,user_id,kind,str(j.get('canonical_job_id') or j.get('posting_id'))) for j in jobs])
            else:
                db.executemany('DELETE FROM deliveries WHERE user_id=? AND kind=? AND job_id=? AND state=?', [(user_id,kind,str(j.get('canonical_job_id') or j.get('posting_id')),'sending') for j in jobs])
            db.execute('UPDATE subscriptions SET last_error=? WHERE user_id=?', ('' if state == 'sent' else 'The last delivery could not be confirmed. Please check your inbox.' if state == 'uncertain' else 'The last alert could not be sent. Delivery will be retried.', user_id))

    def backup(self, storage, now=None):
        """Keep seven rotating private snapshots and verify complete readback."""
        now = datetime.now(timezone.utc) if now is None else now
        with self.connection() as source:
            target = sqlite3.connect(':memory:')
            try:
                source.backup(target)
                if target.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    raise ValueError('Alert state integrity check failed.')
                data = target.serialize()
            finally: target.close()
        digest = hashlib.sha256(data).hexdigest()
        key = f'private/system/job-alerts/backups/day-{now.weekday()}.sqlite3'
        storage.put(key,data,content_type='application/vnd.sqlite3',metadata={'sha256':digest})
        if hashlib.sha256(storage.get(key)).hexdigest() != digest:
            raise ValueError('Alert state backup readback failed.')
        manifest = {'key':key,'sha256':digest,'bytes':len(data),'verified_at':now.isoformat()}
        storage.put('private/system/job-alerts/backups/latest.json',json.dumps(manifest).encode(),content_type='application/json')
        return manifest


def unsubscribe_token(user_id):
    secret = os.environ['RUNR_ALERT_UNSUBSCRIBE_SECRET'].encode()
    return hmac.new(secret, user_id.encode(), hashlib.sha256).hexdigest()


def valid_unsubscribe(user_id, token):
    return bool(user_id and len(user_id) <= 200 and isinstance(token, str) and len(token) == 64 and os.getenv('RUNR_ALERT_UNSUBSCRIBE_SECRET') and hmac.compare_digest(unsubscribe_token(user_id), token))


def send_alert(user, kind, jobs, bucket):
    sender = os.environ['RUNR_ALERT_FROM']
    recipient = user.email
    if any('\n' in v or '\r' in v or '@' not in parseaddr(v)[1] for v in (sender,recipient)):
        raise ValueError('Invalid alert email address.')
    base = 'https://app.userunr.com'
    link = f'{base}/v1/job-alerts/unsubscribe?user={quote(user.user_id)}&token={unsubscribe_token(user.user_id)}'
    message = EmailMessage()
    message['From'], message['To'] = sender, recipient
    message['Subject'] = f'Runr: {len(jobs)} new matching {"job" if len(jobs) == 1 else "jobs"}'
    identity = hashlib.sha256(f'{user.user_id}:{kind}:{bucket}'.encode()).hexdigest()
    message['Message-ID'] = f'<{identity}@{parseaddr(sender)[1].split("@")[-1]}>'
    message['List-Unsubscribe'] = f'<{link}>'
    message['List-Unsubscribe-Post'] = 'List-Unsubscribe=One-Click'
    lines = ['New jobs matching your saved search:', '']
    for job in jobs:
        job_id = str(job.get('canonical_job_id') or job.get('posting_id'))
        lines += [f'{job.get("title", "Job")} — {job.get("company", "")}', f'{base}/jobs/{quote(job_id)}', '']
    message.set_content('\n'.join(lines + ['Manage alerts: ' + base + '/settings', 'Unsubscribe: ' + link]))
    host, port = os.environ['RUNR_ALERT_SMTP_HOST'], int(os.getenv('RUNR_ALERT_SMTP_PORT', '587'))
    context = ssl.create_default_context()
    smtp = smtplib.SMTP_SSL(host, port, timeout=30, context=context) if port == 465 else smtplib.SMTP(host, port, timeout=30)
    with smtp:
        if port != 465: smtp.starttls(context=context)
        if os.getenv('RUNR_ALERT_SMTP_USER'): smtp.login(os.environ['RUNR_ALERT_SMTP_USER'], os.environ['RUNR_ALERT_SMTP_PASSWORD'])
        smtp.send_message(message)


def deliver_due(application, store, sender=send_alert, now=None):
    now = int(time.time() if now is None else now)
    stats = {'sent':0, 'failed':0, 'uncertain':0}
    for user_id in store.subscribed_users():
        record = store.get(user_id)
        pref = record['preferences']
        if not (pref['instant'] or pref['digest']): continue
        try:
            user = application.get_user(user_id)
            saved = next((f for f in application.list_personalized_filter_sets(user_id) if f.get('filter_set_id') == pref['filter_set_id']), None) if pref['filter_set_id'] else application.get_personalized_saved_search(user_id)
            if not saved: continue
            filters = dict(saved.get('filters') or {})
            if not filters: continue
            jobs = application.get_personalized_jobs(user_id,filters=filters,limit=100,plan_id=application.get_user_plan_id(user_id),card_view=True,require_role_selection=True).get('jobs') or []
            def fresh(job):
                try:
                    posted = datetime.fromisoformat(str(job.get('posted_at') or job.get('first_seen_at') or '').replace('Z','+00:00'))
                    if posted.tzinfo is None: posted = posted.replace(tzinfo=timezone.utc)
                    return posted.timestamp() >= record['enabled_at']
                except ValueError: return False
            jobs = [j for j in jobs if fresh(j) and j.get('user_state') not in ('hidden','applied') and (j.get('availability') or {}).get('state') != 'deleted']
            for kind in ('instant','digest'):
                if not pref[kind]: continue
                interval = 86400 // pref['instant_limit'] if kind == 'instant' else 86400 if pref['digest_frequency'] == 'daily' else 604800
                bucket = now // interval
                batch = store.unseen(user_id,kind,jobs)[:20]
                if not batch or not store.get(user_id)['preferences'][kind] or not store.claim(user_id,kind,bucket,now,batch): continue
                state = 'sent'
                try: sender(user,kind,batch,bucket)
                except (smtplib.SMTPResponseException,ValueError): state = 'failed'
                except (OSError,smtplib.SMTPException): state = 'uncertain'
                store.finish(user_id,kind,bucket,batch,state,now)
                stats[state] += 1
        except (ValueError, KeyError, OSError):
            stats['failed'] += 1
    return stats
