from __future__ import annotations

import html
from urllib.parse import quote

from backend.api.routes.registry import RouteRegistry
from backend.application.job_alerts import AlertStore, delivery_available, valid_unsubscribe


def register_routes(registry: RouteRegistry):
    registry.exact('GET', ('job-alerts',), preferences, auth_required=True, name='job_alerts.read')
    registry.exact('PUT', ('job-alerts',), preferences, auth_required=True, name='job_alerts.write')
    for method in ('GET','POST'):
        registry.exact(method, ('job-alerts','unsubscribe'), unsubscribe, auth_required=False, name=f'job_alerts.unsubscribe.{method.lower()}')


def preferences(context):
    user, _ = context.require_identity()
    store = AlertStore()
    if context.method == 'PUT':
        try:
            payload = context.read_json_body()
            if not isinstance(payload,dict): raise ValueError('Choose valid alert preferences.')
            filter_id = str(payload.get('filter_set_id') or '')
            if filter_id and not any(f.get('filter_set_id') == filter_id for f in context.application.list_personalized_filter_sets(user.user_id)):
                raise ValueError('Choose one of your saved searches.')
            store.save(user.user_id,payload)
            try:
                store.backup(context.application.object_storage)
            except Exception:
                context.send_error(503,'alert_backup_unavailable','Preferences were saved, but their backup could not be confirmed. Please retry.'); return
        except ValueError as error:
            context.send_error(422,'invalid_alert_preferences',str(error)); return
    result = store.get(user.user_id)
    context.send_json({'preferences':result['preferences'],'delivery_available':delivery_available(), 'last_error':result['last_error'], 'schedule_timezone':'UTC'}, headers={'Cache-Control':'no-store'})


def unsubscribe(context):
    user_id = (context.query.get('user') or [''])[0]
    token = (context.query.get('token') or [''])[0]
    if not valid_unsubscribe(user_id,token):
        context.send_error(400,'invalid_unsubscribe','This unsubscribe link is invalid. Manage alerts in Settings.'); return
    if context.method == 'POST':
        store = AlertStore()
        store.unsubscribe(user_id)
        try: store.backup(context.application.object_storage)
        except Exception:
            context.send_error(503,'unsubscribe_backup_unavailable','Alerts are off, but their backup could not be confirmed. Please retry.'); return
        body = '<h1>You’re unsubscribed</h1><p>Runr job alert emails are now off.</p>'
    else:
        action = html.escape(f'/v1/job-alerts/unsubscribe?user={quote(user_id)}&token={token}',quote=True)
        body = f'<h1>Unsubscribe from job alerts?</h1><p>This turns off instant and digest job alerts.</p><form method="post" action="{action}"><button>Unsubscribe</button></form>'
    context.send_html('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><title>Runr job alerts</title><main style="font:16px/1.6 system-ui;max-width:540px;margin:12vh auto;padding:24px">'+body+'<p><a href="https://app.userunr.com/settings">Manage Settings</a></p></main>', headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"})
